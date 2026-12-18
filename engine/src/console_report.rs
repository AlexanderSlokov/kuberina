//! Console summaries, feasibility verdicts, and blueprint file writing for `kuberina-engine`.

use kuberina_engine::admission::gpu_allocation;
use kuberina_engine::blueprint_yaml::{BlueprintVerdict, render_blueprint_yaml};
use kuberina_engine::csp::{compute_overflow_by_dimension, compute_selector_violations};
use kuberina_engine::model::{Blueprint, Node, Pod, ResourceVector, UNPLACED, placements};

/// Feasibility outcome of a generated placement.
///
/// WHY: a non-zero hard penalty must not exit with code 0. Previously an assignment
/// that violated seven capacity constraints exited 0 under "Final Blueprint" (#17).
pub enum Verdict {
    /// Every hard constraint holds, including the `--headroom` reserve when set.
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
    /// Return the process exit code for this verdict (`0`, `1`, or `2`).
    pub fn exit_code(&self) -> i32 {
        match self {
            Verdict::Feasible => 0,
            Verdict::ReserveNotMet { .. } => 2,
            Verdict::Infeasible { .. } => 1,
        }
    }
}

/// Classify `best` against real post-DaemonSet capacities and `--headroom` capacities.
pub fn classify(
    best: &Blueprint,
    pods: &[Pod],
    net_nodes: &[Node],
    planning_nodes: &[Node],
    headroom: Option<f64>,
) -> Verdict {
    let real_over = compute_overflow_by_dimension(&best.assignment, pods, net_nodes);
    let selector_violations = compute_selector_violations(&best.assignment, pods, net_nodes);
    if total_of(&real_over) > 1e-9 || selector_violations > 0 || best.scorecard.gang_penalty > 1e-9
    {
        return Verdict::Infeasible {
            over: real_over,
            selector_violations,
            gang_penalty: best.scorecard.gang_penalty,
        };
    }
    let Some(pct) = headroom else {
        return Verdict::Feasible;
    };
    let reserved_over = compute_overflow_by_dimension(&best.assignment, pods, planning_nodes);
    if total_of(&reserved_over) > 1e-9 {
        return Verdict::ReserveNotMet {
            headroom: pct,
            over: reserved_over,
        };
    }
    Verdict::Feasible
}

fn total_of(v: &ResourceVector) -> f64 {
    v.cpu + v.ram + v.gpu + v.storage + v.disk_read + v.disk_write + v.net_in + v.net_out
}

/// List dimensions with positive overflow, ordered from largest to smallest.
pub fn overflowing_dimensions(over: &ResourceVector) -> Vec<(&'static str, f64)> {
    let mut dims = vec![
        ("cpu", over.cpu),
        ("ram", over.ram),
        ("gpu", over.gpu),
        ("storage", over.storage),
        ("disk_read", over.disk_read),
        ("disk_write", over.disk_write),
        ("net_in", over.net_in),
        ("net_out", over.net_out),
    ];
    dims.retain(|&(_, amount)| amount > 1e-9);
    dims.sort_by(|a, b| b.1.total_cmp(&a.1));
    dims
}

/// Print the final feasibility verdict to stdout.
pub fn report_verdict(verdict: &Verdict, out_path: &str) {
    match verdict {
        Verdict::Feasible => {
            println!("  FEASIBLE — every hard constraint holds.");
        }
        Verdict::ReserveNotMet { headroom, over } => {
            print_reserve_not_met(*headroom, over);
        }
        Verdict::Infeasible {
            over,
            selector_violations,
            gang_penalty,
        } => {
            print_infeasible(over, *selector_violations, *gang_penalty, out_path);
        }
    }
}

fn print_reserve_not_met(headroom: f64, over: &ResourceVector) {
    println!("\n=== RESERVE NOT MET ===");
    println!("  The blueprint fits node capacity, but uses capacity reserved by --headroom.");
    println!("  Requested reserve: {headroom:.1}%. Overflow above the reserve:");
    for (dim, amount) in overflowing_dimensions(over) {
        println!("    {dim:<10} {amount:>14.2}");
    }
    println!("\n  Reduce --headroom or add nodes. The blueprint obeys real node capacity.");
}

fn print_infeasible(
    over: &ResourceVector,
    selector_violations: usize,
    gang_penalty: f64,
    out_path: &str,
) {
    println!("\n=== INFEASIBLE — DO NOT APPLY ===");
    println!("  This placement exceeds cluster constraints. Do not deploy it.");
    let dims = overflowing_dimensions(over);
    if !dims.is_empty() {
        println!("\n  Capacity overflow by dimension:");
        for (dim, amount) in dims {
            println!("    {dim:<10} {amount:>14.2}");
        }
    }
    if selector_violations > 0 {
        println!("\n  NodeSelector violations: {selector_violations}");
    }
    if gang_penalty > 1e-9 {
        println!("  Gang penalty: {gang_penalty:.0}");
    }
    println!(
        "\n  {out_path} was written for inspection and is marked infeasible.\n  Deploying it would place Pods onto nodes that cannot hold them."
    );
}

/// Print per-node DaemonSet CPU and RAM deductions from Phase 0.
pub fn print_phase0_summary(raw_nodes: &[Node], deducted_nodes: &[Node]) {
    println!("\n=== Phase 0: DaemonSet Capacity Subtraction ===");
    for (raw, ded) in raw_nodes.iter().zip(deducted_nodes.iter()) {
        let oh_cpu = raw.allocatable.cpu - ded.allocatable.cpu;
        let oh_ram = raw.allocatable.ram - ded.allocatable.ram;
        println!(
            "  {}: {:.1} -> {:.2} CPU, {:.1} -> {:.3} GiB RAM (-{:.2} CPU, -{:.3} GiB overhead)",
            ded.name,
            raw.allocatable.cpu,
            ded.allocatable.cpu,
            raw.allocatable.ram,
            ded.allocatable.ram,
            oh_cpu,
            oh_ram,
        );
    }
}

/// Print the scorecard, node utilization summary, and write the Blueprint YAML to `out_path`.
pub fn write_and_report_blueprint(
    best: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    elapsed: f64,
    written: BlueprintVerdict,
    out_path: &str,
) {
    print_scorecard(best, pods, nodes, elapsed, written);
    print_node_placements(best, pods, nodes);
    let yaml_out = render_blueprint_yaml(best, pods, nodes, written);
    if let Err(err) = std::fs::write(out_path, yaml_out) {
        eprintln!("Error writing blueprint to {out_path}: {err}");
        std::process::exit(1);
    }
    println!("  (Blueprint written to {out_path})");
}

fn print_scorecard(
    best: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    elapsed: f64,
    written: BlueprintVerdict,
) {
    let heading = if written.feasible {
        "Final Blueprint"
    } else {
        "Rejected Placement (Infeasible)"
    };
    println!("\n=== {heading} ===");
    println!("  Fitness: {:.4}", best.fitness);
    println!("  Time: {:.2}s", elapsed);
    println!("  Scorecard:");
    println!(
        "    Capacity Penalty: {:.0}",
        best.scorecard.capacity_penalty
    );
    println!(
        "    Selector Penalty: {:.0}",
        best.scorecard.selector_penalty
    );
    println!("    Gang Penalty: {:.0}", best.scorecard.gang_penalty);
    println!("    Active Nodes: {:.0}", best.scorecard.active_nodes);
    println!("    Fragmentation: {:.2}", best.scorecard.fragmentation);
    println!(
        "    Affinity Violations: {:.0}",
        best.scorecard.affinity_violations
    );
    println!(
        "    Utilization Variance: {:.4}",
        best.scorecard.utilization_variance
    );
    println!(
        "    Topology Spread Penalty: {:.2}",
        best.scorecard.topology_spread_penalty
    );
    if written.admission.is_some() {
        print_admission_summary(best, pods, nodes);
    }
    println!();
}

fn print_admission_summary(best: &Blueprint, pods: &[Pod], nodes: &[Node]) {
    let declined = best.assignment.iter().filter(|&&n| n == UNPLACED).count();
    let (placed_gpu, capacity_gpu) = gpu_allocation(&best.assignment, pods, nodes);
    println!(
        "    Unplaced Penalty: {:.0}",
        best.scorecard.unplaced_penalty
    );
    println!("    Unplaced Pods: {declined} of {}", pods.len());
    if capacity_gpu > 0.0 {
        println!(
            "    GPU Allocation: {placed_gpu:.2} of {capacity_gpu:.0} GPUs ({:.2}%)",
            100.0 * placed_gpu / capacity_gpu
        );
    }
}

fn print_node_placements(best: &Blueprint, pods: &[Pod], nodes: &[Node]) {
    let mut node_pods: Vec<Vec<&str>> = vec![vec![]; nodes.len()];
    for (pod_idx, node_idx) in placements(&best.assignment) {
        node_pods[node_idx].push(&pods[pod_idx].name);
    }
    if nodes.len() <= 10 && pods.len() <= 50 {
        print_all_nodes(nodes, best, &node_pods);
        return;
    }
    print_summary_mode(nodes, best, &node_pods);
}

fn print_all_nodes(nodes: &[Node], blueprint: &Blueprint, node_pods: &[Vec<&str>]) {
    for (node_idx, node) in nodes.iter().enumerate() {
        let load = &blueprint.node_load[node_idx];
        let cpu_pct = ratio_pct(load.cpu, node.allocatable.cpu);
        let ram_pct = ratio_pct(load.ram, node.allocatable.ram);
        println!("  {}:", node.name);
        for name in &node_pods[node_idx] {
            println!("    - {name}");
        }
        println!(
            "    CPU: {:.2}/{:.2} ({cpu_pct:.0}%)",
            load.cpu, node.allocatable.cpu
        );
        println!(
            "    RAM: {:.3}/{:.3} GiB ({ram_pct:.0}%)\n",
            load.ram, node.allocatable.ram
        );
    }
}

fn ratio_pct(used: f64, capacity: f64) -> f64 {
    if capacity > 0.0 {
        return used / capacity * 100.0;
    }
    0.0
}

struct NodeStat<'a> {
    name: &'a str,
    cpu_pct: f64,
    pod_count: usize,
    load_cpu: f64,
    cap_cpu: f64,
}

fn collect_node_stats<'a>(
    nodes: &'a [Node],
    blueprint: &Blueprint,
    node_pods: &[Vec<&str>],
) -> Vec<NodeStat<'a>> {
    nodes
        .iter()
        .enumerate()
        .map(|(j, node)| {
            let load = &blueprint.node_load[j];
            NodeStat {
                name: &node.name,
                cpu_pct: ratio_pct(load.cpu, node.allocatable.cpu),
                pod_count: node_pods[j].len(),
                load_cpu: load.cpu,
                cap_cpu: node.allocatable.cpu,
            }
        })
        .collect()
}

fn print_summary_mode(nodes: &[Node], blueprint: &Blueprint, node_pods: &[Vec<&str>]) {
    // WHY: printing hundreds of nodes individually produces thousands of lines.
    let stats = collect_node_stats(nodes, blueprint, node_pods);
    let active: Vec<&NodeStat<'_>> = stats.iter().filter(|s| s.pod_count > 0).collect();
    let empty_count = stats.len() - active.len();
    let total_pods: usize = stats.iter().map(|s| s.pod_count).sum();
    let avg_cpu = if active.is_empty() {
        0.0
    } else {
        active.iter().map(|s| s.cpu_pct).sum::<f64>() / active.len() as f64
    };

    println!("  --- Cluster Summary ({} nodes) ---", nodes.len());
    println!("  Active nodes: {} / {}", active.len(), nodes.len());
    println!("  Empty nodes:  {empty_count}");
    println!("  Pods placed:  {total_pods}");
    println!("  Avg CPU util: {avg_cpu:.1}%\n");
    print_ranked_nodes(&stats, &active);
    print_empty_nodes(&stats, empty_count);
    println!();
}

fn print_ranked_nodes(stats: &[NodeStat<'_>], active: &[&NodeStat<'_>]) {
    let mut by_cpu: Vec<&NodeStat<'_>> = stats.iter().collect();
    by_cpu.sort_by(|a, b| b.cpu_pct.total_cmp(&a.cpu_pct));
    println!("  --- Top 5 Busiest Nodes ---");
    for s in by_cpu.iter().take(5) {
        println!(
            "  {}: {:.1}/{:.1} CPU ({:.0}%), {} Pods",
            s.name, s.load_cpu, s.cap_cpu, s.cpu_pct, s.pod_count
        );
    }
    let mut lightest = active.to_vec();
    lightest.sort_by(|a, b| a.cpu_pct.total_cmp(&b.cpu_pct));
    println!("\n  --- Top 5 Lightest Active Nodes ---");
    for s in lightest.iter().take(5) {
        println!(
            "  {}: {:.1}/{:.1} CPU ({:.0}%), {} Pods",
            s.name, s.load_cpu, s.cap_cpu, s.cpu_pct, s.pod_count
        );
    }
}

fn print_empty_nodes(stats: &[NodeStat<'_>], empty_count: usize) {
    if empty_count == 0 {
        return;
    }
    if empty_count > 10 {
        println!("\n  --- {empty_count} empty nodes ---");
        return;
    }
    println!("\n  --- Empty Nodes ({empty_count}) ---");
    for s in stats.iter().filter(|s| s.pod_count == 0) {
        println!("  {}: 0 Pods", s.name);
    }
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
            group_name: String::new(),
            topology_spread: None,
            observed: None,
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
