//! `kuberina-engine` — Kuberina IR v1 placement optimization engine.
//!
//! Usage:
//!     kuberina-engine --infra <file> --workloads <file> [--out blueprint.yaml]
//!
//! Pipeline: Phase 0 (DaemonSet subtraction) -> Phase 1 (FFD/BFD) -> Phase 2 (GA+CSP).

mod console_report;
mod terminal_style;

use std::time::Instant;

use clap::Parser;

use console_report::{ReportContext, Verdict, classify, write_and_report_blueprint};
use kuberina_engine::admission::{
    Admission, admit_in_order, admit_in_order_without_repair, enforce_in_order_rule,
    ffd_with_admission,
};
use kuberina_engine::admission_ir::arrival_order;
use kuberina_engine::blueprint_yaml::BlueprintVerdict;
use kuberina_engine::device_bfd::consolidating_device_seed;
use kuberina_engine::fitness::compute_fitness;
use kuberina_engine::gpu_ir::check_device_inputs;
use kuberina_engine::model::{
    Blueprint, FfdWeights, FitnessWeights, GaConfig, Node, Pod, PodGroup, ResourceVector,
};
use kuberina_engine::parser::{load_infra, load_workloads};
use kuberina_engine::phase0::pre_deduct_daemonsets;
use kuberina_engine::phase1_ffd::ffd_warmstart;
use kuberina_engine::phase2_ga::{GaOutcome, run_ga};
use kuberina_engine::unplaced_term::derive_unplaced_weights;
use terminal_style::Palette;

#[derive(Parser)]
#[command(
    name = "kuberina-engine",
    about = "Calculate a Pod placement blueprint from Kuberina IR v1 files."
)]
struct Cli {
    /// Path to the Kuberina IR v1 Infrastructure YAML file.
    #[arg(long)]
    infra: String,
    /// Path to the Kuberina IR v1 Workloads YAML file.
    #[arg(long)]
    workloads: String,
    /// Output path for the generated Blueprint YAML file.
    #[arg(long, default_value = "blueprint.yaml")]
    out: String,
    /// Keep this percentage of each node capacity free in [0, 100).
    #[arg(long)]
    headroom: Option<f64>,
    /// Allow Pods to stay unplaced: `in-order` (by `arrival`) or `free` (IR v1 §4.1).
    #[arg(long)]
    admission: Option<Admission>,
    /// Stop after Phase 1 and skip the Phase 2 genetic algorithm (ADR-0003).
    #[arg(long)]
    no_ga: bool,
    /// Run the in-order admission walk by best fit only, moving no placed Pod.
    #[arg(long)]
    no_repair: bool,
    /// Disable ANSI color escape codes in terminal output.
    #[arg(long)]
    no_color: bool,
}

/// Switches that alter Phase 1 initialization, Phase 2 execution, and console styling.
#[derive(Debug, Clone, Copy)]
struct PhaseSwitches {
    no_ga: bool,
    no_repair: bool,
    no_color: bool,
}

fn main() {
    let cli = Cli::parse();
    run_engine(
        &cli.infra,
        &cli.workloads,
        &cli.out,
        validate_headroom(cli.headroom),
        cli.admission,
        PhaseSwitches {
            no_ga: cli.no_ga,
            no_repair: cli.no_repair,
            no_color: cli.no_color,
        },
    );
}

/// Reject a headroom percentage outside `[0, 100)`.
fn validate_headroom(headroom: Option<f64>) -> Option<f64> {
    let pct = headroom?;
    if !(0.0..100.0).contains(&pct) {
        eprintln!("Error: --headroom must be a percentage in [0, 100), got {pct}");
        std::process::exit(1);
    }
    Some(pct)
}

/// Scale one capacity dimension when constrained (`< f64::MAX`).
fn scale_if_constrained(dimension: &mut f64, factor: f64) {
    if *dimension < f64::MAX {
        *dimension *= factor;
    }
}

/// Scale all eight capacity dimensions of one node by `factor`.
fn scale_allocatable(allocatable: &mut ResourceVector, factor: f64) {
    scale_if_constrained(&mut allocatable.cpu, factor);
    scale_if_constrained(&mut allocatable.ram, factor);
    scale_if_constrained(&mut allocatable.gpu, factor);
    scale_if_constrained(&mut allocatable.storage, factor);
    scale_if_constrained(&mut allocatable.disk_read, factor);
    scale_if_constrained(&mut allocatable.disk_write, factor);
    scale_if_constrained(&mut allocatable.net_in, factor);
    scale_if_constrained(&mut allocatable.net_out, factor);
}

/// Return a copy of `nodes` with `headroom_pct` withheld from every constrained dimension.
fn reserve_headroom(nodes: &[Node], headroom_pct: f64) -> Vec<Node> {
    let factor = 1.0 - headroom_pct / 100.0;
    let mut reserved = nodes.to_vec();
    for node in &mut reserved {
        scale_allocatable(&mut node.allocatable, factor);
    }
    reserved
}

fn load_inputs(
    infra_path: &str,
    workloads_path: &str,
) -> (
    Vec<Node>,
    Vec<kuberina_engine::model::DaemonSet>,
    Vec<Pod>,
    Vec<PodGroup>,
) {
    let (raw_nodes, daemon_sets) = load_infra(infra_path).unwrap_or_else(|e| {
        eprintln!("Error reading infrastructure file {infra_path}: {e}");
        std::process::exit(1);
    });
    let (pods, groups) = load_workloads(workloads_path).unwrap_or_else(|e| {
        eprintln!("Error reading workloads file {workloads_path}: {e}");
        std::process::exit(1);
    });
    check_device_inputs(&raw_nodes, &pods).unwrap_or_else(|e| {
        eprintln!("Error in GPU device inputs: {e}");
        std::process::exit(1);
    });
    (raw_nodes, daemon_sets, pods, groups)
}

fn build_planning_nodes(net_nodes: &[Node], headroom: Option<f64>) -> Vec<Node> {
    let Some(pct) = headroom else {
        return net_nodes.to_vec();
    };
    eprintln!(
        "\n[Headroom] Keeping {:.1}% of each node free. The optimizer sees {:.1}% of real capacity.",
        pct,
        100.0 - pct,
    );
    reserve_headroom(net_nodes, pct)
}

fn build_fitness_weights(
    admission: Option<Admission>,
    pods: &[Pod],
    planning_nodes: &[Node],
) -> FitnessWeights {
    let mut weights = FitnessWeights::default();
    if admission.is_some() {
        weights.unplaced = derive_unplaced_weights(pods, planning_nodes, &weights);
        eprintln!(
            "Unplaced-Pod weights: {:.4} per Pod, {:.4} per GPU",
            weights.unplaced.per_pod, weights.unplaced.per_gpu,
        );
    }
    weights
}

#[allow(clippy::too_many_arguments)]
fn run_engine(
    infra_path: &str,
    workloads_path: &str,
    out_path: &str,
    headroom: Option<f64>,
    admission: Option<Admission>,
    switches: PhaseSwitches,
) {
    let start = Instant::now();
    let (raw_nodes, daemon_sets, pods, groups) = load_inputs(infra_path, workloads_path);
    let order = walk_order(admission, &pods);
    check_no_repair(switches.no_repair, order.is_some());
    eprintln!(
        "Loaded {} nodes, {} DaemonSets, {} Pods, {} groups",
        raw_nodes.len(),
        daemon_sets.len(),
        pods.len(),
        groups.len(),
    );
    report_duration("load", start);

    let net_nodes = pre_deduct_daemonsets(&raw_nodes, &daemon_sets);
    let planning_nodes = build_planning_nodes(&net_nodes, headroom);
    let fitness_weights = build_fitness_weights(admission, &pods, &planning_nodes);

    let phase1 = Instant::now();
    let mut seed = seed_blueprint(
        admission,
        order.as_deref(),
        switches.no_repair,
        &pods,
        &planning_nodes,
    );
    score(&mut seed, &pods, &planning_nodes, &groups, &fitness_weights);
    eprintln!("Phase 1 (FFD): seed fitness = {:.4}", seed.fitness);
    report_duration("Phase 1", phase1);

    let best = run_phase2_and_admission_rules(
        seed,
        &pods,
        &planning_nodes,
        &groups,
        &fitness_weights,
        admission,
        order.as_deref(),
        switches.no_ga,
    );
    finish_and_exit(
        &best,
        &pods,
        &net_nodes,
        &planning_nodes,
        daemon_sets.len(),
        headroom,
        admission,
        out_path,
        Palette::for_stdout(switches.no_color),
        start,
    );
}

#[allow(clippy::too_many_arguments)]
fn run_phase2_and_admission_rules(
    seed: Blueprint,
    pods: &[Pod],
    planning_nodes: &[Node],
    groups: &[PodGroup],
    fitness_weights: &FitnessWeights,
    admission: Option<Admission>,
    order: Option<&[usize]>,
    no_ga: bool,
) -> Blueprint {
    let mut best = if no_ga {
        eprintln!("Phase 2 (GA): skipped (--no-ga)");
        seed
    } else {
        optimize(
            &seed,
            pods,
            planning_nodes,
            groups,
            fitness_weights,
            admission == Some(Admission::Free),
        )
    };
    if let (Some(Admission::InOrder), Some(ord)) = (admission, order) {
        // WHY: the GA moves Pods without enforcing the in-order arrival rule (IR v1 §4.1).
        let rule = Instant::now();
        best = enforce_in_order_rule(&best.assignment, pods, planning_nodes, ord);
        score(&mut best, pods, planning_nodes, groups, fitness_weights);
        report_duration("in-order rule", rule);
    }
    best
}

#[allow(clippy::too_many_arguments)]
fn finish_and_exit(
    best: &Blueprint,
    pods: &[Pod],
    net_nodes: &[Node],
    planning_nodes: &[Node],
    daemonset_count: usize,
    headroom: Option<f64>,
    admission: Option<Admission>,
    out_path: &str,
    style: Palette,
    start: Instant,
) {
    let elapsed = start.elapsed().as_secs_f64();
    let verdict = classify(best, pods, net_nodes, planning_nodes, headroom);
    let written = BlueprintVerdict {
        feasible: !matches!(verdict, Verdict::Infeasible { .. }),
        admission,
    };
    let ctx = ReportContext {
        best,
        pods,
        nodes: net_nodes,
        daemonset_count,
        headroom,
        written,
        verdict: &verdict,
        out_path,
        style,
    };
    write_and_report_blueprint(&ctx, elapsed);
    if verdict.exit_code() != 0 {
        std::process::exit(verdict.exit_code());
    }
}

fn optimize(
    seed: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    weights: &FitnessWeights,
    free_admission: bool,
) -> Blueprint {
    let mut ga_config = select_ga_config(pods.len());
    ga_config.free_admission = free_admission;
    let ga = Instant::now();
    let outcome = run_ga(seed, pods, nodes, groups, &ga_config, weights);
    report_ga_termination(&outcome, &ga_config);
    report_duration("Phase 2 (GA)", ga);
    outcome.best
}

fn report_duration(part: &str, since: Instant) {
    eprintln!("Timing: {part} {:.2} s", since.elapsed().as_secs_f64());
}

fn walk_order(admission: Option<Admission>, pods: &[Pod]) -> Option<Vec<usize>> {
    if admission != Some(Admission::InOrder) {
        return None;
    }
    Some(arrival_order(pods).unwrap_or_else(|e| {
        eprintln!("Error in arrival order: {e}");
        std::process::exit(1);
    }))
}

fn check_no_repair(no_repair: bool, walks: bool) {
    if no_repair && !walks {
        eprintln!(
            "Error: --no-repair changes the in-order walk, which requires --admission in-order"
        );
        std::process::exit(1);
    }
}

fn seed_blueprint(
    admission: Option<Admission>,
    order: Option<&[usize]>,
    no_repair: bool,
    pods: &[Pod],
    nodes: &[Node],
) -> Blueprint {
    let ffd_weights = FfdWeights::default();
    match (admission, order) {
        (Some(Admission::InOrder), Some(ord)) => walk_seed(ord, no_repair, pods, nodes),
        (Some(Admission::Free), _) => ffd_with_admission(pods, nodes, &ffd_weights),
        _ if nodes.iter().any(|n| n.gpu_devices.is_some()) => {
            consolidating_device_seed(pods, nodes)
        }
        _ => ffd_warmstart(pods, nodes, &ffd_weights),
    }
}

fn walk_seed(order: &[usize], no_repair: bool, pods: &[Pod], nodes: &[Node]) -> Blueprint {
    if no_repair {
        eprintln!("Phase 1 seed: in-order walk without repair (--no-repair)");
        return admit_in_order_without_repair(pods, nodes, order);
    }
    eprintln!("Phase 1 seed: in-order walk with depth-1 repair");
    admit_in_order(pods, nodes, order)
}

fn score(
    blueprint: &mut Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    weights: &FitnessWeights,
) {
    let (fitness, scorecard) = compute_fitness(blueprint, pods, nodes, groups, weights);
    blueprint.fitness = fitness;
    blueprint.scorecard = scorecard;
}

fn select_ga_config(num_pods: usize) -> GaConfig {
    if num_pods > 500 {
        eprintln!(
            "Large workload ({num_pods} Pods): using GA population 1024 and max 1000 generations"
        );
        return GaConfig {
            population_size: 1024,
            tournament_size: 5,
            mutations_per_child: 4.0,
            init_mutations: 16.0,
            crossover_rate: 0.85,
            max_generations: 1000,
            early_stop_generations: 200,
            min_relative_improvement: 1e-4,
            random_seed: 42,
            free_admission: false,
        };
    }
    if num_pods > 100 {
        return GaConfig {
            population_size: 256,
            max_generations: 500,
            early_stop_generations: 100,
            ..GaConfig::default()
        };
    }
    GaConfig::default()
}

fn report_ga_termination(outcome: &GaOutcome, config: &GaConfig) {
    if outcome.stopped_early {
        eprintln!(
            "Phase 2 (GA): converged at generation {} of {} (relative gain below {:.4}% for {} generations)",
            outcome.generations_run,
            config.max_generations,
            config.min_relative_improvement * 100.0,
            config.early_stop_generations,
        );
        return;
    }
    eprintln!(
        "Phase 2 (GA): completed {} generations without early convergence",
        config.max_generations,
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn node_with(allocatable: ResourceVector) -> Node {
        Node {
            name: "n-000".to_string(),
            allocatable,
            labels: HashMap::new(),
            taints: Vec::new(),
            zone: "us-east-1a".to_string(),
            rack: "rack-0".to_string(),
            gpu_devices: None,
        }
    }

    #[test]
    fn validate_headroom_passes_in_range_values() {
        assert_eq!(validate_headroom(None), None);
        assert_eq!(validate_headroom(Some(0.0)), Some(0.0));
        assert_eq!(validate_headroom(Some(20.0)), Some(20.0));
        assert_eq!(validate_headroom(Some(99.9)), Some(99.9));
    }

    #[test]
    fn scale_if_constrained_leaves_unconstrained_dimension_at_max() {
        let mut unconstrained = f64::MAX;
        scale_if_constrained(&mut unconstrained, 0.8);
        assert_eq!(unconstrained, f64::MAX);

        let mut cpu = 64.0;
        scale_if_constrained(&mut cpu, 0.8);
        assert!((cpu - 51.2).abs() < 1e-9);
    }

    #[test]
    fn scale_allocatable_touches_every_dimension() {
        let mut v = ResourceVector::new_8d(64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0);
        scale_allocatable(&mut v, 0.5);
        assert!((v.cpu - 32.0).abs() < 1e-9);
        assert!((v.ram - 128.0).abs() < 1e-9);
        assert!((v.gpu - 4.0).abs() < 1e-9);
        assert!((v.storage - 500.0).abs() < 1e-9);
        assert!((v.disk_read - 250.0).abs() < 1e-9);
        assert!((v.disk_write - 100.0).abs() < 1e-9);
        assert!((v.net_in - 500.0).abs() < 1e-9);
        assert!((v.net_out - 500.0).abs() < 1e-9);
    }

    #[test]
    fn reserve_headroom_withholds_the_requested_fraction() {
        let nodes = vec![node_with(ResourceVector::new_8d(
            64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0,
        ))];
        let reserved = reserve_headroom(&nodes, 20.0);
        assert!((reserved[0].allocatable.cpu - 51.2).abs() < 1e-9);
        assert!((reserved[0].allocatable.ram - 204.8).abs() < 1e-9);
        assert!((nodes[0].allocatable.cpu - 64.0).abs() < 1e-9);
    }

    #[test]
    fn reserve_headroom_of_zero_is_the_identity() {
        let nodes = vec![node_with(ResourceVector::new_8d(
            64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0,
        ))];
        let reserved = reserve_headroom(&nodes, 0.0);
        assert!((reserved[0].allocatable.cpu - 64.0).abs() < 1e-9);
        assert!((reserved[0].allocatable.net_out - 1000.0).abs() < 1e-9);
    }
}
