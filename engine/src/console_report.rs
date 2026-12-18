//! Terraform-style console reporting, verdicts, and blueprint writing for `kuberina-engine`.

use kuberina_engine::admission::gpu_allocation;
use kuberina_engine::blueprint_yaml::{BlueprintVerdict, render_blueprint_yaml};
use kuberina_engine::csp::{compute_overflow_by_dimension, compute_selector_violations};
use kuberina_engine::model::{Blueprint, Node, Pod, ResourceVector, UNPLACED, placements};

const DIVIDER: &str =
    "─────────────────────────────────────────────────────────────────────────────";

/// Context needed to print the final report and write the Blueprint file.
pub struct ReportContext<'a> {
    pub best: &'a Blueprint,
    pub pods: &'a [Pod],
    pub nodes: &'a [Node],
    pub daemonset_count: usize,
    pub headroom: Option<f64>,
    pub written: BlueprintVerdict,
    pub verdict: &'a Verdict,
    pub out_path: &'a str,
}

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

/// Write the Blueprint YAML document and print the Terraform-style console report.
pub fn write_and_report_blueprint(ctx: &ReportContext<'_>, elapsed: f64) {
    eprintln!("Fitness: {:.4} ({elapsed:.2}s)", ctx.best.fitness);
    let yaml_out = render_blueprint_yaml(ctx.best, ctx.pods, ctx.nodes, ctx.written);
    if let Err(err) = std::fs::write(ctx.out_path, yaml_out) {
        eprintln!("Error writing blueprint to {}: {err}", ctx.out_path);
        std::process::exit(1);
    }
    print_lead_in(ctx.daemonset_count, ctx.written.feasible);
    print_node_placements(ctx.best, ctx.pods, ctx.nodes);
    print_summary_and_footer(ctx);
}

fn print_lead_in(daemonset_count: usize, feasible: bool) {
    let action = if feasible {
        "calculated the following placement"
    } else {
        "attempted the following placement"
    };
    match daemonset_count {
        0 => println!("\nKuberina {action}:"),
        1 => println!("\nKuberina {action} (1 DaemonSet subtracted from node capacity):"),
        n => println!("\nKuberina {action} ({n} DaemonSets subtracted from node capacity):"),
    }
}

fn print_node_placements(best: &Blueprint, pods: &[Pod], nodes: &[Node]) {
    let mut node_pods: Vec<Vec<String>> = vec![vec![]; nodes.len()];
    for (pod_idx, node_idx) in placements(&best.assignment) {
        node_pods[node_idx].push(pods[pod_idx].identity());
    }
    for list in &mut node_pods {
        list.sort();
    }
    if nodes.len() <= 10 && pods.len() <= 50 {
        print_small_cluster(nodes, best, &node_pods);
        return;
    }
    print_large_cluster(nodes, best, &node_pods);
}

fn print_small_cluster(nodes: &[Node], blueprint: &Blueprint, node_pods: &[Vec<String>]) {
    println!();
    for (idx, node) in nodes.iter().enumerate() {
        if node_pods[idx].is_empty() {
            println!("  - {}  (empty)", node.name);
            continue;
        }
        println!(
            "  + {}  ({})",
            node.name,
            format_node_usage(node, &blueprint.node_load[idx])
        );
        for pod_id in &node_pods[idx] {
            println!("      + {pod_id}");
        }
        println!();
    }
}

fn format_node_usage(node: &Node, load: &ResourceVector) -> String {
    let cap = &node.allocatable;
    let cpu_pct = ratio_pct(load.cpu, cap.cpu);
    let ram_pct = ratio_pct(load.ram, cap.ram);
    let base = format!(
        "CPU {:.2}/{:.2} [{cpu_pct:.0}%], RAM {:.2}/{:.2} GiB [{ram_pct:.0}%]",
        load.cpu, cap.cpu, load.ram, cap.ram
    );
    if cap.gpu > 0.0 && cap.gpu < f64::MAX {
        return format!(
            "{base}, GPU {}/{}",
            format_gpu(load.gpu),
            format_gpu(cap.gpu)
        );
    }
    base
}

fn format_gpu(val: f64) -> String {
    if (val - val.round()).abs() < 1e-6 {
        return format!("{val:.0}");
    }
    format!("{val:.2}")
}

fn ratio_pct(used: f64, capacity: f64) -> f64 {
    if capacity > 0.0 && capacity < f64::MAX {
        return used / capacity * 100.0;
    }
    0.0
}

struct NodeStat<'a> {
    name: &'a str,
    cpu_pct: f64,
    ram_pct: f64,
    pod_count: usize,
    load_cpu: f64,
    cap_cpu: f64,
}

fn print_large_cluster(nodes: &[Node], blueprint: &Blueprint, node_pods: &[Vec<String>]) {
    let stats: Vec<NodeStat<'_>> = nodes
        .iter()
        .enumerate()
        .map(|(j, node)| NodeStat {
            name: &node.name,
            cpu_pct: ratio_pct(blueprint.node_load[j].cpu, node.allocatable.cpu),
            ram_pct: ratio_pct(blueprint.node_load[j].ram, node.allocatable.ram),
            pod_count: node_pods[j].len(),
            load_cpu: blueprint.node_load[j].cpu,
            cap_cpu: node.allocatable.cpu,
        })
        .collect();
    let active: Vec<&NodeStat<'_>> = stats.iter().filter(|s| s.pod_count > 0).collect();
    let avg_cpu = if active.is_empty() {
        0.0
    } else {
        active.iter().map(|s| s.cpu_pct).sum::<f64>() / active.len() as f64
    };
    print_top_and_lightest(&active, avg_cpu);
}

fn print_top_and_lightest(active: &[&NodeStat<'_>], avg_cpu: f64) {
    if active.is_empty() {
        return;
    }
    let mut busiest = active.to_vec();
    busiest.sort_by(|a, b| b.cpu_pct.total_cmp(&a.cpu_pct));
    println!("\n  Top 5 busiest active nodes (mean active CPU {avg_cpu:.1}%):");
    for s in busiest.iter().take(5) {
        println!(
            "    + {:<16} CPU {:>5.1}/{:<5.1} [{:>3.0}%], RAM {:>3.0}%, {} {}",
            s.name,
            s.load_cpu,
            s.cap_cpu,
            s.cpu_pct,
            s.ram_pct,
            s.pod_count,
            noun(s.pod_count, "Pod", "Pods")
        );
    }
    let mut lightest = active.to_vec();
    lightest.sort_by(|a, b| a.cpu_pct.total_cmp(&b.cpu_pct));
    println!("\n  Lightest 5 active nodes:");
    for s in lightest.iter().take(5) {
        println!(
            "    + {:<16} CPU {:>5.1}/{:<5.1} [{:>3.0}%], RAM {:>3.0}%, {} {}",
            s.name,
            s.load_cpu,
            s.cap_cpu,
            s.cpu_pct,
            s.ram_pct,
            s.pod_count,
            noun(s.pod_count, "Pod", "Pods")
        );
    }
}

fn print_summary_and_footer(ctx: &ReportContext<'_>) {
    println!();
    match ctx.verdict {
        Verdict::Feasible => print_feasible_outcome(ctx),
        Verdict::ReserveNotMet { headroom, over } => print_reserve_outcome(ctx, *headroom, over),
        Verdict::Infeasible {
            over,
            selector_violations,
            gang_penalty,
        } => print_infeasible_outcome(ctx, over, *selector_violations, *gang_penalty),
    }
}

fn counts(ctx: &ReportContext<'_>) -> (usize, usize, usize, usize) {
    let unplaced = ctx
        .best
        .assignment
        .iter()
        .filter(|&&n| n == UNPLACED)
        .count();
    let placed = ctx.pods.len() - unplaced;
    let active = ctx.best.scorecard.active_nodes as usize;
    let empty = ctx.nodes.len().saturating_sub(active);
    (placed, unplaced, active, empty)
}

fn print_feasible_outcome(ctx: &ReportContext<'_>) {
    let (placed, unplaced, active, empty) = counts(ctx);
    let total_nodes = ctx.nodes.len();
    if let Some(adm) = ctx.written.admission {
        println!(
            "Blueprint: {placed} {} placed, {unplaced} unplaced (admission: {}), {active} of {total_nodes} {} used.",
            noun(placed, "Pod", "Pods"),
            adm.label(),
            noun(total_nodes, "node", "nodes")
        );
        print_gpu_allocation_line(ctx);
    } else {
        println!(
            "Blueprint: {placed} {} placed, {active} of {total_nodes} {} used, {empty} empty.",
            noun(placed, "Pod", "Pods"),
            noun(total_nodes, "node", "nodes")
        );
    }
    print_optional_notes(ctx);
    print_feasible_footer(ctx.out_path, unplaced);
}

fn print_gpu_allocation_line(ctx: &ReportContext<'_>) {
    let (placed_gpu, cap_gpu) = gpu_allocation(&ctx.best.assignment, ctx.pods, ctx.nodes);
    if cap_gpu > 0.0 {
        println!(
            "GPU Allocation: {placed_gpu:.2} of {cap_gpu:.0} GPUs ({:.2}%)",
            100.0 * placed_gpu / cap_gpu
        );
    }
}

fn print_optional_notes(ctx: &ReportContext<'_>) {
    if let Some(pct) = ctx.headroom {
        println!("Headroom:  >= {pct:.1}% capacity kept free on every node.");
    }
    let aff = ctx.best.scorecard.affinity_violations as usize;
    let spread = ctx.best.scorecard.topology_spread_penalty;
    if aff > 0 && spread > 1e-9 {
        println!(
            "Warnings:  {aff} soft affinity {} unmet; topology spread penalty {spread:.2} (preferences only).",
            noun(aff, "rule", "rules")
        );
    } else if aff > 0 {
        println!(
            "Warnings:  {aff} soft affinity {} unmet (preferences only).",
            noun(aff, "rule", "rules")
        );
    } else if spread > 1e-9 {
        println!("Warnings:  topology spread penalty {spread:.2} (preference only).");
    }
}

fn print_feasible_footer(out_path: &str, unplaced: usize) {
    println!("\n{DIVIDER}\n");
    if unplaced > 0 {
        println!("Saved the partial blueprint to: {out_path}\n");
        println!(
            "Note: {unplaced} {} listed under \"unplaced:\". \"kuberina render\" rejects partial blueprints.",
            noun(unplaced, "Pod is", "Pods are")
        );
        return;
    }
    println!("Saved the blueprint to: {out_path}\n");
    println!("To write manifests pinned to these nodes, run:");
    println!("    kuberina render --blueprint \"{out_path}\" --out <dir> <manifests>");
}

fn print_reserve_outcome(ctx: &ReportContext<'_>, headroom: f64, over: &ResourceVector) {
    let (placed, _, active, _) = counts(ctx);
    let total_nodes = ctx.nodes.len();
    println!(
        "Blueprint: {placed} {} placed, {active} of {total_nodes} {} used (fits node capacity, exceeds {headroom:.1}% headroom).",
        noun(placed, "Pod", "Pods"),
        noun(total_nodes, "node", "nodes")
    );
    for (dim, unit, amount) in overflowing_dimensions(over) {
        println!("  ~ {dim}: uses {amount:.2} {unit} of the reserved headroom");
    }
    println!("\n{DIVIDER}\n");
    println!(
        "Saved the blueprint to: {out_path}\n",
        out_path = ctx.out_path
    );
    println!(
        "Lower --headroom or add nodes to keep the full {headroom:.1}% reserve. \"kuberina render\" still accepts this file."
    );
}

fn print_infeasible_outcome(
    ctx: &ReportContext<'_>,
    over: &ResourceVector,
    selector_violations: usize,
    gang_penalty: f64,
) {
    println!(
        "Error: Cannot place all {} {} on the given {} {}.",
        ctx.pods.len(),
        noun(ctx.pods.len(), "Pod", "Pods"),
        ctx.nodes.len(),
        noun(ctx.nodes.len(), "node", "nodes")
    );
    for (dim, unit, amount) in overflowing_dimensions(over) {
        println!("  ! {dim}: needs {amount:.2} more {unit} than available");
    }
    if selector_violations > 0 {
        println!(
            "  ! nodeSelector: {selector_violations} {} matched no eligible node",
            noun(selector_violations, "Pod", "Pods")
        );
    }
    if gang_penalty > 1e-9 {
        println!("  ! groups: one or more Pod groups could not meet min_members");
    }
    println!("\n{DIVIDER}\n");
    println!(
        "Wrote failed assignment for inspection to: {}\n",
        ctx.out_path
    );
    println!(
        "Do not deploy this file (\"kuberina render\" will reject it). Add nodes or lower Pod requests."
    );
}

fn noun<'a>(count: usize, singular: &'a str, plural: &'a str) -> &'a str {
    if count == 1 {
        return singular;
    }
    plural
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
