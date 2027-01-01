//! Regression tests for Kubernetes `topologyKey` support (backlog K-2).

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

use kuberina_engine::fitness::{compute_fitness, compute_topology_spread_penalty};
use kuberina_engine::fitness_index::{DeltaEvaluator, FitnessIndex};
use kuberina_engine::model::{
    Blueprint, FitnessWeights, GaConfig, Node, Pod, ResourceVector, Scorecard, TopologySpread,
    UNPLACED,
};
use kuberina_engine::parser::{load_infra, load_workloads};
use kuberina_engine::phase0::pre_deduct_daemonsets;
use kuberina_engine::phase1_ffd::compute_node_loads;
use kuberina_engine::phase2_ga::run_ga;

const MANIFESTS_INFRA_YAML: &str = r#"apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: gpu-a
    zone: az-1
    labels:
      accelerator: h100
      topology.kubernetes.io/zone: az-1
    taints:
      - key: dedicated
        value: ml
        effect: NoSchedule
    allocatable: { cpu: 64, ram: 256Gi, gpu: 8, storage: 2Ti }
  - name: gpu-b
    zone: az-2
    labels:
      accelerator: h100
      topology.kubernetes.io/zone: az-2
    allocatable: { cpu: 64, ram: 256Gi, gpu: 8, storage: 2Ti }
  - name: std-a
    zone: az-1
    labels:
      topology.kubernetes.io/zone: az-1
    allocatable: { cpu: 16, ram: 64Gi }
daemonsets:
  - name: node-exporter
    resources: { cpu: 100m, ram: 128Mi }
    tolerations: [dedicated]
"#;

const MANIFESTS_WORKLOADS_YAML: &str = r#"apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: parameter-server
      replicas: 1
      requests: { cpu: 4, ram: 16Gi }
      affinity: ["ai/trainer"]
    - name: trainer
      replicas: 2
      requests: { cpu: 8.25, ram: 32.5Gi, gpu: 1 }
      nodeSelector: { accelerator: h100 }
      tolerations:
        - key: dedicated
          operator: Equal
          value: ml
          effect: NoSchedule
      topologySpread:
        maxSkew: 1
        topologyKey: topology.kubernetes.io/zone
"#;

struct TempFixture {
    dir: PathBuf,
}

static NEXT_FIXTURE_ID: AtomicUsize = AtomicUsize::new(0);

impl TempFixture {
    fn new(tag: &str) -> Self {
        let seq = NEXT_FIXTURE_ID.fetch_add(1, Ordering::Relaxed);
        let dir =
            std::env::temp_dir().join(format!("kuberina-k2-{tag}-{}-{seq}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        Self { dir }
    }

    fn write(&self, name: &str, content: &str) -> PathBuf {
        let path = self.dir.join(name);
        std::fs::write(&path, content).unwrap();
        path
    }
}

impl Drop for TempFixture {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

fn load_manifest_ir() -> (Vec<Node>, Vec<Pod>) {
    let tmp = TempFixture::new("manifests");
    let infra_path = tmp.write("infra.yaml", MANIFESTS_INFRA_YAML);
    let workloads_path = tmp.write("workloads.yaml", MANIFESTS_WORKLOADS_YAML);
    let (raw_nodes, ds) = load_infra(&infra_path).unwrap();
    let (pods, _) = load_workloads(&workloads_path).unwrap();
    (pre_deduct_daemonsets(&raw_nodes, &ds), pods)
}

fn bp_for(assignment: Vec<usize>, pods: &[Pod], num_nodes: usize) -> Blueprint {
    let node_load = compute_node_loads(&assignment, pods, num_nodes);
    Blueprint {
        assignment,
        fitness: 0.0,
        node_load,
        scorecard: Scorecard::default(),
    }
}

fn make_node(name: &str, cpu: f64, labels: Vec<(&str, &str)>) -> Node {
    Node {
        name: name.into(),
        allocatable: ResourceVector::new(cpu, 64.0, 0.0),
        labels: labels
            .into_iter()
            .map(|(k, v)| (k.into(), v.into()))
            .collect(),
        taints: vec![],
        zone: String::new(),
        rack: String::new(),
        gpu_devices: None,
    }
}

fn make_spread_pod(name: &str, cpu: f64, key: &str, max_skew: usize) -> Pod {
    Pod {
        name: name.into(),
        namespace: "ai".into(),
        requests: ResourceVector::new(cpu, 4.0, 0.0),
        tolerations: vec![],
        node_selector: HashMap::new(),
        affinity_targets: vec![],
        anti_affinity_targets: vec![],
        affinity_indices: vec![],
        anti_affinity_indices: vec![],
        targets_resolved: false,
        group_name: String::new(),
        topology_spread: Some(TopologySpread {
            max_skew,
            topology_key: key.into(),
        }),
        usage: None,
        limits_ram: None,
        gpu_share: None,
        arrival: None,
    }
}

fn assert_index_and_delta_match_full(
    pods: &[Pod],
    nodes: &[Node],
    initial: Vec<usize>,
    moves: &[(usize, usize)],
) {
    let weights = FitnessWeights::default();
    let index = FitnessIndex::new(pods, nodes, &[]);
    let seed = bp_for(initial.clone(), pods, nodes.len());
    let (idx_fit, idx_sc) = index.evaluate(&seed, pods, nodes, &[], &weights);
    let (full_fit, full_sc) = compute_fitness(&seed, pods, nodes, &[], &weights);
    assert!((idx_fit - full_fit).abs() < 1e-9);
    assert!((idx_sc.topology_spread_penalty - full_sc.topology_spread_penalty).abs() < 1e-9);

    let mut delta = DeltaEvaluator::new(&index, &seed, pods, nodes, &[], &weights);
    for &(pod_idx, node_idx) in moves {
        delta.move_pod(pod_idx, node_idx);
        let (d_fit, d_sc) = delta.fitness();
        let cur = bp_for(delta.assignment().to_vec(), pods, nodes.len());
        let (f_fit, f_sc) = compute_fitness(&cur, pods, nodes, &[], &weights);
        assert!((d_fit - f_fit).abs() < 1e-9);
        assert!((d_sc.topology_spread_penalty - f_sc.topology_spread_penalty).abs() < 1e-9);
    }
}

#[test]
fn manifests_ir_scores_zone_skew_one_colocated_and_zero_split() {
    let (nodes, pods) = load_manifest_ir();
    assert_eq!(pods.len(), 3);
    // Pods sorted by name order: parameter-server-0 (0), trainer-0000 (1), trainer-0001 (2).
    // Nodes: gpu-a (0, az-1), gpu-b (1, az-2), std-a (2, az-1).
    let both_gpu_a = compute_topology_spread_penalty(&[2, 0, 0], &pods, &nodes);
    let both_gpu_b = compute_topology_spread_penalty(&[2, 1, 1], &pods, &nodes);
    let split = compute_topology_spread_penalty(&[2, 0, 1], &pods, &nodes);
    assert!((both_gpu_a - 1.0).abs() < 1e-9);
    assert!((both_gpu_b - 1.0).abs() < 1e-9);
    assert!(split.abs() < 1e-9);
}

#[test]
fn index_and_delta_match_compute_fitness_for_k8s_zone_and_hostname() {
    let (nodes, pods) = load_manifest_ir();
    assert_index_and_delta_match_full(&pods, &nodes, vec![2, 0, 0], &[(2, 1), (1, UNPLACED)]);

    let host_nodes = vec![
        make_node("n0", 8.0, vec![("kubernetes.io/hostname", "host-a")]),
        make_node("n1", 8.0, vec![]),
    ];
    let host_pods = vec![
        make_spread_pod("w-0000", 1.0, "kubernetes.io/hostname", 1),
        make_spread_pod("w-0001", 1.0, "kubernetes.io/hostname", 1),
    ];
    assert_index_and_delta_match_full(&host_pods, &host_nodes, vec![0, 0], &[(1, 1), (0, 1)]);
}

#[test]
fn ga_spreads_manifest_trainers_across_zones() {
    let (nodes, pods) = load_manifest_ir();
    let seed = bp_for(vec![2, 0, 0], &pods, nodes.len());
    let weights = FitnessWeights {
        topology_spread: 5000.0,
        ..FitnessWeights::default()
    };
    let config = GaConfig {
        population_size: 32,
        max_generations: 60,
        early_stop_generations: 25,
        ..GaConfig::default()
    };
    let best = run_ga(&seed, &pods, &nodes, &[], &config, &weights).best;
    assert_ne!(best.assignment[1], best.assignment[2]);
    assert!(best.scorecard.topology_spread_penalty.abs() < 1e-9);
}

#[test]
fn ga_spreads_across_hostname_via_label_and_name_fallback() {
    let nodes = vec![
        make_node("node-alpha", 8.0, vec![("kubernetes.io/hostname", "h-0")]),
        make_node("node-beta", 8.0, vec![]),
    ];
    let pods = vec![
        make_spread_pod("api-0000", 1.0, "kubernetes.io/hostname", 1),
        make_spread_pod("api-0001", 1.0, "kubernetes.io/hostname", 1),
    ];
    let seed = bp_for(vec![0, 0], &pods, nodes.len());
    let weights = FitnessWeights {
        topology_spread: 100.0,
        ..FitnessWeights::default()
    };
    let config = GaConfig {
        population_size: 32,
        max_generations: 60,
        early_stop_generations: 25,
        ..GaConfig::default()
    };
    let best = run_ga(&seed, &pods, &nodes, &[], &config, &weights).best;
    assert_ne!(best.assignment[0], best.assignment[1]);
    assert!(best.scorecard.topology_spread_penalty.abs() < 1e-9);
}

#[test]
fn custom_region_label_and_zone_label_fallback_score_skew() {
    let nodes = vec![
        make_node(
            "n0",
            8.0,
            vec![
                ("topology.kubernetes.io/zone", "az-1"),
                ("topology.kubernetes.io/region", "us-east"),
            ],
        ),
        make_node(
            "n1",
            8.0,
            vec![
                ("topology.kubernetes.io/zone", "az-2"),
                ("topology.kubernetes.io/region", "eu-west"),
            ],
        ),
    ];
    let zone_pods = vec![
        make_spread_pod("z-0000", 1.0, "topology.kubernetes.io/zone", 1),
        make_spread_pod("z-0001", 1.0, "topology.kubernetes.io/zone", 1),
    ];
    let region_pods = vec![
        make_spread_pod("r-0000", 1.0, "topology.kubernetes.io/region", 0),
        make_spread_pod("r-0001", 1.0, "topology.kubernetes.io/region", 0),
    ];
    assert!((compute_topology_spread_penalty(&[0, 0], &zone_pods, &nodes) - 1.0).abs() < 1e-9);
    assert!(compute_topology_spread_penalty(&[0, 1], &zone_pods, &nodes).abs() < 1e-9);
    assert!((compute_topology_spread_penalty(&[0, 0], &region_pods, &nodes) - 2.0).abs() < 1e-9);
    assert!(compute_topology_spread_penalty(&[0, 1], &region_pods, &nodes).abs() < 1e-9);
}

#[test]
fn parser_rejects_empty_topology_key() {
    let tmp = TempFixture::new("empty-key");
    let path = tmp.write(
        "workloads.yaml",
        "apiVersion: kuberina.io/v1\nkind: Workloads\nnamespaces:\n  ai:\n    - name: trainer\n      topologySpread:\n        maxSkew: 1\n        topologyKey: \"\"\n",
    );
    let err = load_workloads(&path).unwrap_err();
    assert!(err.contains("ai/trainer"), "{err}");
    assert!(err.contains("topologyKey"), "{err}");
}
