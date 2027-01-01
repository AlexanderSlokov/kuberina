//! Integration tests for IR v1 Pod groups (`groups:` and `gang:`, B-2).

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

use kuberina_engine::admission::ffd_with_admission_with_groups;
use kuberina_engine::device_bfd::{
    consolidating_device_seed_with_groups, overload_device_seed_with_groups,
};
use kuberina_engine::fitness::compute_fitness;
use kuberina_engine::gangs::evaluate_gang_penalty;
use kuberina_engine::model::{
    Blueprint, FfdWeights, FitnessWeights, GaConfig, Node, Pod, PodGroup, ResourceVector, UNPLACED,
};
use kuberina_engine::parser::{load_infra, load_workloads};
use kuberina_engine::phase0::pre_deduct_daemonsets;
use kuberina_engine::phase1_ffd::{compute_node_loads, ffd_warmstart_with_groups};
use kuberina_engine::phase2_ga::run_ga;
use kuberina_engine::unplaced_term::derive_unplaced_weights;

static TEMP_SEQ: AtomicUsize = AtomicUsize::new(0);

struct TempWorkspace {
    dir: PathBuf,
}

impl TempWorkspace {
    fn new(tag: &str) -> Self {
        let id = TEMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir =
            std::env::temp_dir().join(format!("kuberina-gangs-{tag}-{}-{id}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        Self { dir }
    }

    fn write(&self, name: &str, contents: &str) -> PathBuf {
        let path = self.dir.join(name);
        std::fs::write(&path, contents).unwrap();
        path
    }
}

impl Drop for TempWorkspace {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

struct EngineRun {
    exit_code: i32,
    stdout: String,
    stderr: String,
    blueprint: String,
}

fn run_engine_cli(tag: &str, infra_yaml: &str, workloads_yaml: &str, extra: &[&str]) -> EngineRun {
    let ws = TempWorkspace::new(tag);
    let infra = ws.write("infra.yaml", infra_yaml);
    let workloads = ws.write("workloads.yaml", workloads_yaml);
    let out = ws.dir.join("blueprint.yaml");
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
        .args(extra)
        .output()
        .unwrap();
    EngineRun {
        exit_code: output.status.code().unwrap_or(-1),
        stdout: String::from_utf8_lossy(&output.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&output.stderr).into_owned(),
        blueprint: std::fs::read_to_string(&out).unwrap_or_default(),
    }
}

fn cpu_pod(name: &str, cpu: f64) -> Pod {
    Pod {
        name: name.into(),
        namespace: "ai".into(),
        requests: ResourceVector::new(cpu, 1.0, 0.0),
        tolerations: vec![],
        node_selector: HashMap::new(),
        affinity_targets: vec![],
        anti_affinity_targets: vec![],
        affinity_indices: vec![],
        anti_affinity_indices: vec![],
        targets_resolved: false,
        group_name: "g".into(),
        topology_spread: None,
        usage: None,
        limits_ram: None,
        gpu_share: None,
        arrival: None,
    }
}

fn cpu_node(name: &str, cpu: f64, gpu_devices: Option<u32>) -> Node {
    Node {
        name: name.into(),
        allocatable: ResourceVector::new(cpu, 64.0, gpu_devices.map_or(0.0, f64::from)),
        labels: HashMap::new(),
        taints: vec![],
        zone: String::new(),
        rack: String::new(),
        gpu_devices,
    }
}

#[test]
fn group_node_selector_constrains_placement_and_rejects_conflict() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: std-0
    allocatable: { cpu: 16, ram: 64Gi }
  - name: gpu-0
    labels: { tier: h100 }
    allocatable: { cpu: 16, ram: 64Gi }
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 2
      requests: { cpu: 2, ram: 4Gi }
groups:
  - name: train
    members: ["ai/trainer"]
    nodeSelector: { tier: h100 }
"#;
    let run = run_engine_cli("nodesel", infra, workloads, &[]);
    assert_eq!(run.exit_code, 0, "stderr: {}", run.stderr);
    assert!(
        run.blueprint.contains("ai/trainer-0000: gpu-0"),
        "{}",
        run.blueprint
    );
    assert!(
        run.blueprint.contains("ai/trainer-0001: gpu-0"),
        "{}",
        run.blueprint
    );

    let ws = TempWorkspace::new("conflict");
    let conflict = ws.write(
        "workloads.yaml",
        r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 2
      nodeSelector: { tier: a100 }
groups:
  - name: train
    members: ["ai/trainer"]
    nodeSelector: { tier: h100 }
"#,
    );
    let err = load_workloads(&conflict).unwrap_err();
    assert!(err.contains("ai/trainer-0000"), "{err}");
    assert!(err.contains("train"), "{err}");
    assert!(err.contains("tier"), "{err}");
    assert!(err.contains("a100") && err.contains("h100"), "{err}");
}

#[test]
fn group_node_selector_accepts_identical_pod_selector() {
    let ws = TempWorkspace::new("same-sel");
    let path = ws.write(
        "workloads.yaml",
        r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 2
      nodeSelector: { tier: h100 }
groups:
  - name: train
    members: ["ai/trainer"]
    nodeSelector: { tier: h100 }
"#,
    );
    let (pods, groups) = load_workloads(&path).unwrap();
    assert_eq!(groups.len(), 1);
    assert!(
        pods.iter()
            .all(|p| p.node_selector.get("tier").map(String::as_str) == Some("h100"))
    );
}

#[test]
fn colocate_places_all_members_on_one_node_and_preserves_through_ga() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n0
    allocatable: { cpu: 6, ram: 32Gi }
  - name: n1
    allocatable: { cpu: 8, ram: 32Gi }
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  core:
    - name: blocker
      requests: { cpu: 4, ram: 4Gi }
  ai:
    - name: worker
      replicas: 3
      requests: { cpu: 2, ram: 4Gi }
groups:
  - name: tight-gang
    members: ["ai/worker"]
    colocate: true
"#;
    let run = run_engine_cli("coloc-ok", infra, workloads, &[]);
    assert_eq!(run.exit_code, 0, "stderr: {}", run.stderr);
    assert!(
        run.blueprint.contains("feasible: true"),
        "{}",
        run.blueprint
    );
    for idx in 0..3 {
        assert!(
            run.blueprint.contains(&format!("ai/worker-{idx:04}: n1")),
            "{}",
            run.blueprint
        );
    }
}

#[test]
fn colocate_exceeding_single_node_capacity_exits_infeasible() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n0
    allocatable: { cpu: 4, ram: 16Gi }
  - name: n1
    allocatable: { cpu: 4, ram: 16Gi }
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: worker
      replicas: 2
      requests: { cpu: 3, ram: 4Gi }
groups:
  - name: split-impossible
    members: ["ai/worker"]
    colocate: true
"#;
    let run = run_engine_cli("coloc-fail", infra, workloads, &[]);
    assert_eq!(
        run.exit_code, 1,
        "stdout: {}\nstderr: {}",
        run.stdout, run.stderr
    );
    assert!(
        run.blueprint.contains("feasible: false"),
        "{}",
        run.blueprint
    );
    assert!(
        run.stdout.contains("colocate") || run.stdout.contains("groups"),
        "{}",
        run.stdout
    );

    // Explicitly verify splitting a colocate group across two nodes incurs gang penalty.
    let pods = vec![cpu_pod("w-0", 3.0), cpu_pod("w-1", 3.0)];
    let nodes = vec![cpu_node("n0", 4.0, None), cpu_node("n1", 4.0, None)];
    let groups = vec![PodGroup {
        name: "g".into(),
        pod_indices: vec![0, 1],
        min_members: 2,
        node_selector: HashMap::new(),
        colocate: true,
    }];
    let loads = compute_node_loads(&[0, 1], &pods, 2);
    let penalty = evaluate_gang_penalty(&[0, 1], &loads, &pods, &nodes, &groups, false);
    assert!(
        penalty >= 510_000.0,
        "expected colocate penalty, got {penalty}"
    );
}

#[test]
fn unplaceable_gang_fails_mandatory_and_cleanly_declines_under_free_admission() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n0
    allocatable: { cpu: 4, ram: 16Gi }
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  core:
    - name: small
      requests: { cpu: 2, ram: 2Gi }
  ai:
    - name: trainer
      replicas: 2
      requests: { cpu: 3, ram: 4Gi }
groups:
  - name: train
    members: ["ai/trainer"]
    min_members: 2
"#;
    let mandatory = run_engine_cli("unplaceable-req", infra, workloads, &[]);
    assert_eq!(mandatory.exit_code, 1, "{}", mandatory.stderr);
    assert!(mandatory.blueprint.contains("feasible: false"));

    let admitted = run_engine_cli(
        "unplaceable-free",
        infra,
        workloads,
        &["--admission", "free"],
    );
    assert_eq!(admitted.exit_code, 0, "stderr: {}", admitted.stderr);
    for expected in [
        "feasible: true",
        "core/small-0: n0",
        "  - ai/trainer-0000",
        "  - ai/trainer-0001",
    ] {
        assert!(
            admitted.blueprint.contains(expected),
            "{expected} missing:\n{}",
            admitted.blueprint
        );
    }
    assert!(
        !admitted.blueprint.contains("ai/trainer-0000: n0"),
        "{}",
        admitted.blueprint
    );
}

#[test]
fn partial_min_members_admits_subset_under_free_admission() {
    let pods = vec![
        cpu_pod("w-0", 2.0),
        cpu_pod("w-1", 2.0),
        cpu_pod("w-2", 2.0),
    ];
    let nodes = vec![cpu_node("n0", 4.0, None)];
    let groups = vec![PodGroup {
        name: "g".into(),
        pod_indices: vec![0, 1, 2],
        min_members: 2,
        node_selector: HashMap::new(),
        colocate: false,
    }];
    let seed = ffd_with_admission_with_groups(&pods, &nodes, &groups, &FfdWeights::default());
    let placed = seed.assignment.iter().filter(|&&n| n != UNPLACED).count();
    assert_eq!(placed, 2);
    let base = FitnessWeights::default();
    let weights = FitnessWeights {
        unplaced: derive_unplaced_weights(&pods, &nodes, &base),
        ..base
    };
    let (_, sc) = compute_fitness(&seed, &pods, &nodes, &groups, &weights);
    assert_eq!(sc.gang_penalty, 0.0);
}

#[test]
fn device_bfd_respects_colocate_and_rollback() {
    let mut pods = vec![cpu_pod("w-0", 2.0), cpu_pod("w-1", 2.0)];
    pods[0].requests.gpu = 1.0;
    pods[1].requests.gpu = 1.0;
    let nodes = vec![cpu_node("g0", 8.0, Some(1)), cpu_node("g1", 8.0, Some(2))];
    let groups = vec![PodGroup {
        name: "g".into(),
        pod_indices: vec![0, 1],
        min_members: 2,
        node_selector: HashMap::new(),
        colocate: true,
    }];
    let cons = consolidating_device_seed_with_groups(&pods, &nodes, &groups);
    assert_eq!(cons.assignment, vec![1, 1]);

    let tiny = vec![cpu_node("g0", 8.0, Some(1))];
    let over = overload_device_seed_with_groups(&pods, &tiny, &groups);
    assert_eq!(over.assignment, vec![UNPLACED, UNPLACED]);
}

#[test]
fn headroom_exceeded_by_colocate_gang_reports_reserve_not_met_not_infeasible() {
    let infra = r#"
apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n0
    allocatable: { cpu: 10, ram: 32Gi }
"#;
    let workloads = r#"
apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: worker
      replicas: 2
      requests: { cpu: 4.5, ram: 4Gi }
groups:
  - name: train
    members: ["ai/worker"]
    colocate: true
"#;
    let run = run_engine_cli(
        "headroom-gang",
        infra,
        workloads,
        &["--headroom", "20", "--no-ga"],
    );
    assert_eq!(
        run.exit_code, 2,
        "stdout: {}\nstderr: {}",
        run.stdout, run.stderr
    );
    assert!(
        run.blueprint.contains("feasible: true"),
        "{}",
        run.blueprint
    );
}

#[test]
fn ga_preserves_colocate_and_non_colocate_without_groups_matches_baseline() {
    let (raw_nodes, ds) = load_infra("testdata/homelab_infra.yaml").unwrap();
    let (pods, groups) = load_workloads("testdata/homelab_workloads.yaml").unwrap();
    let nodes = pre_deduct_daemonsets(&raw_nodes, &ds);
    let base = ffd_warmstart_with_groups(&pods, &nodes, &groups, &FfdWeights::default());
    assert_eq!(
        base.assignment,
        kuberina_engine::phase1_ffd::ffd_warmstart(&pods, &nodes, &FfdWeights::default())
            .assignment
    );

    let g_pods = vec![
        cpu_pod("w-0", 2.0),
        cpu_pod("w-1", 2.0),
        cpu_pod("other", 1.0),
    ];
    let g_nodes = vec![cpu_node("n0", 8.0, None), cpu_node("n1", 8.0, None)];
    let g_groups = vec![PodGroup {
        name: "g".into(),
        pod_indices: vec![0, 1],
        min_members: 2,
        node_selector: HashMap::new(),
        colocate: true,
    }];
    let seed = ffd_warmstart_with_groups(&g_pods, &g_nodes, &g_groups, &FfdWeights::default());
    let cfg = GaConfig {
        population_size: 16,
        max_generations: 15,
        early_stop_generations: 10,
        ..GaConfig::default()
    };
    let best = run_ga(
        &seed,
        &g_pods,
        &g_nodes,
        &g_groups,
        &cfg,
        &FitnessWeights::default(),
    )
    .best;
    assert_eq!(best.assignment[0], best.assignment[1]);
    let bp = Blueprint { ..best };
    assert_eq!(bp.scorecard.gang_penalty, 0.0);
}
