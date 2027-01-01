//! Integration tests for memory packing modes, `limits.ram`, `usage`, and
//! `blueprint.yaml` memory-limit reporting (backlog M-2).

use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

use kuberina_engine::parser::load_workloads;

static TEST_COUNTER: AtomicUsize = AtomicUsize::new(0);

struct TempRunDir {
    path: PathBuf,
}

impl TempRunDir {
    fn new(tag: &str) -> Self {
        let id = TEST_COUNTER.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "kuberina-mempack-{tag}-{}-{id}",
            std::process::id()
        ));
        std::fs::create_dir_all(&path).unwrap();
        Self { path }
    }

    fn write(&self, name: &str, content: &str) -> PathBuf {
        let file = self.path.join(name);
        std::fs::write(&file, content).unwrap();
        file
    }
}

impl Drop for TempRunDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.path);
    }
}

struct CliOutput {
    code: Option<i32>,
    stdout: String,
    stderr: String,
    blueprint: Option<String>,
}

fn run_engine(tag: &str, infra_yaml: &str, workloads_yaml: &str, flags: &[&str]) -> CliOutput {
    let dir = TempRunDir::new(tag);
    let infra = dir.write("infra.yaml", infra_yaml);
    let workloads = dir.write("workloads.yaml", workloads_yaml);
    let out = dir.path.join("blueprint.yaml");
    let output = std::process::Command::new(env!("CARGO_BIN_EXE_kuberina-engine"))
        .args([
            "--infra",
            infra.to_str().unwrap(),
            "--workloads",
            workloads.to_str().unwrap(),
            "--out",
            out.to_str().unwrap(),
            "--no-color",
        ])
        .args(flags)
        .output()
        .unwrap();
    CliOutput {
        code: output.status.code(),
        stdout: String::from_utf8_lossy(&output.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&output.stderr).into_owned(),
        blueprint: std::fs::read_to_string(&out).ok(),
    }
}

const SIXTEEN_PODS_INFRA: &str = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: node-a
    allocatable:
      cpu: 32
      ram: 64Gi
"#;

const SIXTEEN_PODS_WORKLOADS: &str = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  apps:
    - name: worker
      replicas: 16
      requests:
        cpu: 1
        ram: 4Gi
      limits:
        ram: 8Gi
"#;

#[test]
fn request_mode_places_all_sixteen_pods_and_reports_overcommit() {
    let res = run_engine(
        "req-16",
        SIXTEEN_PODS_INFRA,
        SIXTEEN_PODS_WORKLOADS,
        &["--no-ga"],
    );
    assert_eq!(res.code, Some(0), "{}", res.stderr);
    assert!(
        res.stdout.contains("overcommitted on memory limits"),
        "{}",
        res.stdout
    );
    let bp = res.blueprint.expect("blueprint written");
    assert!(bp.contains("feasible: true\n"), "{bp}");
    assert!(bp.contains("pods: 16\n"), "{bp}");
    assert!(!bp.contains("packMemoryBy:"), "{bp}");
    assert!(
        bp.contains("memoryLimits:\n  node-a:\n    limits: 128\n    allocatable: 64\n    overcommitted: true\n"),
        "{bp}"
    );
}

#[test]
fn limit_mode_fails_without_admission_and_places_eight_with_free_admission() {
    let fail = run_engine(
        "lim-infeasible",
        SIXTEEN_PODS_INFRA,
        SIXTEEN_PODS_WORKLOADS,
        &["--pack-memory-by", "limit", "--no-ga"],
    );
    assert_eq!(fail.code, Some(1), "{}", fail.stderr);
    let fail_bp = fail.blueprint.expect("infeasible blueprint written");
    assert!(fail_bp.contains("feasible: false\n"), "{fail_bp}");
    assert!(fail_bp.contains("packMemoryBy: limit\n"), "{fail_bp}");

    let adm = run_engine(
        "lim-free",
        SIXTEEN_PODS_INFRA,
        SIXTEEN_PODS_WORKLOADS,
        &[
            "--pack-memory-by",
            "limit",
            "--admission",
            "free",
            "--no-ga",
        ],
    );
    assert_eq!(adm.code, Some(0), "{}", adm.stderr);
    let bp = adm.blueprint.expect("blueprint written");
    assert!(bp.contains("feasible: true\n"), "{bp}");
    assert!(bp.contains("pods: 8\n"), "{bp}");
    assert!(bp.contains("unplaced: 8\n"), "{bp}");
    assert!(bp.contains("packMemoryBy: limit\n"), "{bp}");
    assert!(
        bp.contains("memoryLimits:\n  node-a:\n    limits: 64\n    allocatable: 64\n    overcommitted: false\n"),
        "{bp}"
    );
}

#[test]
fn usage_p99_and_peak_pack_by_max_and_fall_back_to_request() {
    let infra = r#"
nodes:
  - name: n1
    allocatable: { cpu: 8, ram: 10Gi }
"#;
    let workloads = r#"
namespaces:
  apps:
    - name: spiky
      requests: { cpu: 1, ram: 4Gi }
      usage:
        p99: { cpu: 1, ram: 6Gi }
        peak: { cpu: 1, ram: 8Gi }
    - name: quiet
      requests: { cpu: 1, ram: 4Gi }
"#;
    // request: 4 + 4 = 8 GiB <= 10 GiB (feasible)
    let req = run_engine("usage-req", infra, workloads, &["--no-ga"]);
    assert_eq!(req.code, Some(0), "{}", req.stderr);
    assert!(!req.blueprint.unwrap().contains("memoryLimits:"));

    // usage-p99: max(4, 6) + fallback(4) = 10 GiB <= 10 GiB (feasible)
    let p99 = run_engine(
        "usage-p99",
        infra,
        workloads,
        &["--pack-memory-by", "usage-p99", "--no-ga"],
    );
    assert_eq!(p99.code, Some(0), "{}", p99.stderr);
    let p99_bp = p99.blueprint.unwrap();
    assert!(p99_bp.contains("packMemoryBy: usage-p99\n"), "{p99_bp}");

    // usage-peak: max(4, 8) + fallback(4) = 12 GiB > 10 GiB (infeasible without admission)
    let peak = run_engine(
        "usage-peak",
        infra,
        workloads,
        &["--pack-memory-by", "usage-peak", "--no-ga"],
    );
    assert_eq!(peak.code, Some(1), "{}", peak.stderr);
    let peak_bp = peak.blueprint.unwrap();
    assert!(peak_bp.contains("packMemoryBy: usage-peak\n"), "{peak_bp}");
}

#[test]
fn limit_mode_emits_stderr_warning_when_pod_has_no_limits_ram() {
    let infra = r#"
nodes:
  - name: n1
    allocatable: { cpu: 8, ram: 16Gi }
"#;
    let workloads = r#"
namespaces:
  apps:
    - name: bounded
      requests: { cpu: 1, ram: 2Gi }
      limits: { ram: 4Gi }
    - name: unbounded
      requests: { cpu: 1, ram: 2Gi }
"#;
    let res = run_engine(
        "missing-limit",
        infra,
        workloads,
        &["--pack-memory-by", "limit", "--no-ga"],
    );
    assert_eq!(res.code, Some(0), "{}", res.stderr);
    assert!(
        res.stderr
            .contains("Warning: Pod apps/unbounded-0 has no limits.ram; using requests.ram"),
        "{}",
        res.stderr
    );
}

#[test]
fn observed_yaml_is_rejected_and_error_names_observed() {
    let dir = TempRunDir::new("reject-observed");
    let bad = dir.write(
        "bad_workloads.yaml",
        "namespaces:\n  apps:\n    - name: web\n      observed:\n        window: 24h\n",
    );
    let err = load_workloads(&bad).unwrap_err();
    assert!(err.contains("observed"), "{err}");

    let cli = run_engine(
        "cli-reject-observed",
        SIXTEEN_PODS_INFRA,
        "namespaces:\n  apps:\n    - name: web\n      observed:\n        window: 24h\n",
        &[],
    );
    assert_eq!(cli.code, Some(1));
    assert!(cli.stderr.contains("observed"), "{}", cli.stderr);
}

#[test]
fn help_text_for_headroom_mentions_growth_and_oom_kills() {
    let output = std::process::Command::new(env!("CARGO_BIN_EXE_kuberina-engine"))
        .arg("--help")
        .output()
        .unwrap();
    assert!(output.status.success());
    let help = String::from_utf8_lossy(&output.stdout);
    assert!(help.contains("--headroom"), "{help}");
    assert!(help.contains("growth"), "{help}");
    assert!(
        help.contains("OOM") || help.contains("out-of-memory"),
        "{help}"
    );
    assert!(help.contains("--pack-memory-by"), "{help}");
}

#[test]
fn omitted_node_ram_is_unconstrained_and_reports_zero_allocatable_limit() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: node-a
    allocatable:
      cpu: 16
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  apps:
    - name: worker
      requests:
        cpu: 1
        ram: 8Gi
      limits:
        ram: 4Gi
"#;
    let res = run_engine("omitted-ram", infra, workloads, &["--no-ga"]);
    assert_eq!(res.code, Some(0), "{}", res.stderr);
    assert!(
        !res.stdout.contains("179769"),
        "stdout printed f64::MAX:\n{}",
        res.stdout
    );
    assert!(
        !res.stdout.contains("overcommitted on memory limits"),
        "{}",
        res.stdout
    );
    let bp = res.blueprint.expect("blueprint written");
    assert!(bp.contains("feasible: true\n"), "{bp}");
    assert!(
        bp.contains("memoryLimits:\n  node-a:\n    limits: 4\n    allocatable: 0\n    overcommitted: false\n"),
        "{bp}"
    );
}
