//! Feasibility verdict classification and dimension overflow ranking (#17).

use kuberina_engine::csp::{compute_overflow_by_dimension, compute_selector_violations};
use kuberina_engine::gangs::evaluate_gang_penalty;
use kuberina_engine::model::{Blueprint, Node, Pod, PodGroup, ResourceVector};
use kuberina_engine::phase1_ffd::compute_node_loads;

/// Feasibility outcome of a generated placement (#17).
pub enum Verdict {
    /// Every hard constraint holds, including `--headroom` when set.
    Feasible,
    /// Fits real node capacity, but uses capacity reserved by `--headroom`.
    ReserveNotMet { headroom: f64, over: ResourceVector },
    /// Violates real node capacity, node selectors, or Pod group minimums.
    Infeasible {
        over: ResourceVector,
        selector_violations: usize,
        gang_penalty: f64,
    },
}

impl Verdict {
    /// Return the process exit code (`0`, `1`, or `2`).
    pub fn exit_code(&self) -> i32 {
        match self {
            Verdict::Feasible => 0,
            Verdict::ReserveNotMet { .. } => 2,
            Verdict::Infeasible { .. } => 1,
        }
    }
}

/// Classify `best` against real post-DaemonSet capacities and `--headroom` capacities.
#[allow(dead_code)]
pub fn classify(
    best: &Blueprint,
    pods: &[Pod],
    net_nodes: &[Node],
    planning_nodes: &[Node],
    headroom: Option<f64>,
) -> Verdict {
    classify_with_groups(best, pods, net_nodes, planning_nodes, &[], false, headroom)
}

/// Classify `best` against real capacities, selectors, Pod group rules, and `--headroom`.
pub fn classify_with_groups(
    best: &Blueprint,
    pods: &[Pod],
    net_nodes: &[Node],
    planning_nodes: &[Node],
    groups: &[PodGroup],
    free_admission: bool,
    headroom: Option<f64>,
) -> Verdict {
    if let Some(verdict) = check_infeasible(best, pods, net_nodes, groups, free_admission) {
        return verdict;
    }
    check_reserve(best, pods, planning_nodes, headroom)
}

fn check_infeasible(
    best: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    free: bool,
) -> Option<Verdict> {
    let over = compute_overflow_by_dimension(&best.assignment, pods, nodes);
    let selector_violations = compute_selector_violations(&best.assignment, pods, nodes);
    let gang_penalty = effective_gang_penalty(best, pods, nodes, groups, free);
    if total_of(&over) > 1e-9 || selector_violations > 0 || gang_penalty > 1e-9 {
        return Some(Verdict::Infeasible {
            over,
            selector_violations,
            gang_penalty,
        });
    }
    None
}

fn effective_gang_penalty(
    best: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    free: bool,
) -> f64 {
    let loads = compute_node_loads(&best.assignment, pods, nodes.len());
    let computed = evaluate_gang_penalty(&best.assignment, &loads, pods, nodes, groups, free);
    if groups.is_empty() {
        return computed.max(best.scorecard.gang_penalty);
    }
    computed
}

fn check_reserve(
    best: &Blueprint,
    pods: &[Pod],
    planning_nodes: &[Node],
    headroom: Option<f64>,
) -> Verdict {
    let Some(pct) = headroom else {
        return Verdict::Feasible;
    };
    let over = compute_overflow_by_dimension(&best.assignment, pods, planning_nodes);
    if total_of(&over) > 1e-9 {
        return Verdict::ReserveNotMet {
            headroom: pct,
            over,
        };
    }
    Verdict::Feasible
}

fn total_of(v: &ResourceVector) -> f64 {
    v.cpu + v.ram + v.gpu + v.storage + v.disk_read + v.disk_write + v.net_in + v.net_out
}

/// List dimensions with positive overflow, ordered from largest to smallest.
pub fn overflowing_dimensions(over: &ResourceVector) -> Vec<(&'static str, &'static str, f64)> {
    let mut dims = vec![
        ("cpu", "cores", over.cpu),
        ("ram", "GiB", over.ram),
        ("gpu", "GPUs", over.gpu),
        ("storage", "GiB", over.storage),
        ("disk_read", "MB/s", over.disk_read),
        ("disk_write", "MB/s", over.disk_write),
        ("net_in", "MB/s", over.net_in),
        ("net_out", "MB/s", over.net_out),
    ];
    dims.retain(|&(_, _, amount)| amount > 1e-9);
    dims.sort_by(|a, b| b.2.total_cmp(&a.2));
    dims
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn sample_node(name: &str, cpu: f64) -> Node {
        Node {
            name: name.into(),
            allocatable: ResourceVector::new(cpu, 1000.0, 0.0),
            labels: HashMap::new(),
            taints: Vec::new(),
            zone: String::new(),
            rack: String::new(),
            gpu_devices: None,
        }
    }

    fn sample_pod(name: &str, cpu: f64) -> Pod {
        Pod {
            name: name.into(),
            namespace: "ns".into(),
            requests: ResourceVector::new(cpu, 1.0, 0.0),
            tolerations: Vec::new(),
            node_selector: HashMap::new(),
            affinity_targets: Vec::new(),
            anti_affinity_targets: Vec::new(),
            affinity_indices: Vec::new(),
            anti_affinity_indices: Vec::new(),
            targets_resolved: false,
            group_name: String::new(),
            topology_spread: None,
            usage: None,
            limits_ram: None,
            gpu_share: None,
            arrival: None,
        }
    }

    fn sample_blueprint(assignment: Vec<usize>, pods: &[Pod], num_nodes: usize) -> Blueprint {
        Blueprint {
            node_load: kuberina_engine::phase1_ffd::compute_node_loads(
                &assignment,
                pods,
                num_nodes,
            ),
            assignment,
            fitness: 0.0,
            scorecard: Default::default(),
        }
    }

    #[test]
    fn fitting_assignment_is_feasible() {
        let nodes = vec![sample_node("n", 10.0)];
        let pods = vec![sample_pod("p", 4.0)];
        let bp = sample_blueprint(vec![0], &pods, 1);
        assert_eq!(classify(&bp, &pods, &nodes, &nodes, None).exit_code(), 0);
    }

    #[test]
    fn exceeding_real_capacity_is_infeasible() {
        let nodes = vec![sample_node("n", 5.0)];
        let pods = vec![sample_pod("a", 4.0), sample_pod("b", 4.0)];
        let bp = sample_blueprint(vec![0, 0], &pods, 1);
        let verdict = classify(&bp, &pods, &nodes, &nodes, None);
        assert_eq!(verdict.exit_code(), 1);
        match verdict {
            Verdict::Infeasible { over, .. } => assert!((over.cpu - 3.0).abs() < 1e-9),
            _ => panic!("expected Infeasible"),
        }
    }

    #[test]
    fn fitting_the_cluster_but_not_the_reserve_returns_exit_two() {
        let nodes = vec![sample_node("n", 10.0)];
        let reserved = vec![sample_node("n", 8.0)];
        let pods = vec![sample_pod("p", 9.0)];
        let bp = sample_blueprint(vec![0], &pods, 1);
        let verdict = classify(&bp, &pods, &nodes, &reserved, Some(20.0));
        assert_eq!(verdict.exit_code(), 2);
        match verdict {
            Verdict::ReserveNotMet { over, .. } => assert!((over.cpu - 1.0).abs() < 1e-9),
            _ => panic!("expected ReserveNotMet"),
        }
    }

    #[test]
    fn overflowing_dimensions_are_ranked_largest_first() {
        let mut over = ResourceVector::zero();
        over.cpu = 5.0;
        over.disk_write = 100.0;
        over.net_in = 40.0;
        let dims = overflowing_dimensions(&over);
        assert_eq!(dims.len(), 3);
        assert_eq!(dims[0].0, "disk_write");
        assert_eq!(dims[2].0, "cpu");
    }
}
