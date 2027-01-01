//! Phase 2: Genetic Algorithm optimizer with CSP-integrated operators.
//!
//! Ported from `research/src/kuberina/phases/phase2_ga.py`.
//! From PAPER.md §4.3 and DESIGN.md §GA Operators.
//! Tournament selection k=3, uniform crossover + gang repair,
//! mutation rate=5% + CSP rollback, early stopping.
//!
//! Uses `rayon` for parallel fitness evaluation (preplan.md §3).

use rand::Rng;
use rand::SeedableRng;
use rand::rngs::StdRng;
use rayon::prelude::*;

use crate::fitness_index::FitnessIndex;
use crate::ga_crossover::crossover_within_capacity_with_groups;
use crate::ga_mutation::mutate_within_capacity_with_groups;
use crate::gangs::is_gang_feasible;
use crate::model::{Blueprint, FitnessWeights, GaConfig, Node, Pod, PodGroup};
use crate::phase1_ffd::compute_node_loads;

/// What a GA run did, beyond the plan it produced.
///
/// WHY it exists: wall-clock and generation figures are reported in the paper, and
/// a run that stops at generation 200 is a different measurement from one that ran
/// its budget out. Returning only the blueprint made that indistinguishable.
#[derive(Debug, Clone)]
pub struct GaOutcome {
    pub best: Blueprint,
    /// Generations actually bred, whether the loop ended early or on budget.
    pub generations_run: usize,
    /// True when the improvement criterion ended the run before `max_generations`.
    pub stopped_early: bool,
}

/// Execute the GA optimization loop starting from FFD seed.
///
/// Returns the best blueprint found after convergence or max generations, together
/// with how the run ended. From ga_estimation.md §5: with FFD warm-start, converges
/// 3-5x faster.
///
/// ```ignore
/// let outcome = run_ga(&seed, &pods, &nodes, &groups, &config, &weights);
/// assert!(outcome.best.fitness <= seed.fitness);
/// ```
pub fn run_ga(
    seed: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    config: &GaConfig,
    fitness_weights: &FitnessWeights,
) -> GaOutcome {
    let index = FitnessIndex::new(pods, nodes, groups);
    let mut rng = StdRng::seed_from_u64(config.random_seed);
    let mut population = init_population(seed, pods, nodes, groups, config, &mut rng);
    evaluate_all(
        &mut population,
        &index,
        pods,
        nodes,
        groups,
        fitness_weights,
    );

    let mut best = find_best(&population).clone();
    // WHY two variables (#20): `best` must track every improvement so the run never
    // returns a worse plan than it found, but the stale counter measures progress
    // against the last gain that *mattered*. Comparing staleness to `best` is what
    // let 0.0003 reset the counter forever.
    let mut anchor_fitness = best.fitness;
    let mut stale_count = 0_usize;
    let mut generations_run = 0_usize;
    let mut stopped_early = false;

    for generation in 0..config.max_generations {
        generations_run = generation + 1;
        let mut offspring = breed_generation(
            &population,
            pods,
            nodes,
            groups,
            config,
            fitness_weights,
            &mut rng,
        );
        // WHY: evaluate BEFORE select — offspring start with fitness=0.0,
        // which would always beat parents in sorting without real scores.
        evaluate_all(&mut offspring, &index, pods, nodes, groups, fitness_weights);
        let next = select_survivors(population, offspring, config);

        let current_best = find_best(&next);
        if current_best.fitness < best.fitness {
            best = current_best.clone();
        }

        if exceeds_improvement_threshold(
            anchor_fitness,
            best.fitness,
            config.min_relative_improvement,
        ) {
            anchor_fitness = best.fitness;
            stale_count = 0;
        } else {
            stale_count += 1;
        }

        if stale_count >= config.early_stop_generations {
            eprintln!(
                "Early stop at generation {} (gain under {:.4}% for {} gens)",
                generation,
                config.min_relative_improvement * 100.0,
                config.early_stop_generations,
            );
            stopped_early = true;
            break;
        }

        if generation % 10 == 0 {
            let pct = (generation + 1) as f64 / config.max_generations as f64 * 100.0;
            let filled = (pct / 5.0) as usize;
            let bar: String = "█".repeat(filled) + &"░".repeat(20 - filled);

            if generation > 0 {
                eprint!("\x1B[4A"); // Move cursor up 4 lines
            }

            eprintln!(
                "\x1B[2KGen {:>4}/{} | best={:.4} | stale={:<3} | {} {:.0}%",
                generation, config.max_generations, best.fitness, stale_count, bar, pct,
            );
            eprintln!(
                "\x1B[2K  [Scorecard] Cap: {:.0} | Sel: {:.0} | Gang: {:.0}",
                best.scorecard.capacity_penalty,
                best.scorecard.selector_penalty,
                best.scorecard.gang_penalty
            );
            eprintln!(
                "\x1B[2K              Frag: {:.2} | Aff: {:.0} | Var: {:.4}",
                best.scorecard.fragmentation,
                best.scorecard.affinity_violations,
                best.scorecard.utilization_variance
            );
            eprintln!(
                "\x1B[2K  [Nodes] Active: {:.0} / {}",
                best.scorecard.active_nodes,
                nodes.len()
            );
        }

        population = next;
    }

    GaOutcome {
        best,
        generations_run,
        stopped_early,
    }
}

/// Is the gain from `anchor` to `candidate` worth resetting the stale counter for?
///
/// Fitness is minimized, so a gain is a decrease. The test is relative to the anchor
/// because absolute gains are meaningless across instance sizes: 0.0003 is progress
/// on a fitness of 1.0 and rounding error on a fitness of 1.58 million (#20).
///
/// ```ignore
/// assert!(exceeds_improvement_threshold(1_000_000.0, 999_000.0, 1e-4));  // 0.1%
/// assert!(!exceeds_improvement_threshold(1_000_000.0, 999_999.0, 1e-4)); // 0.0001%
/// ```
fn exceeds_improvement_threshold(anchor: f64, candidate: f64, min_relative: f64) -> bool {
    let gain = anchor - candidate;
    if gain <= 0.0 {
        return false;
    }
    // An anchor of zero has no scale to measure against, so any gain counts.
    let scale = anchor.abs();
    if scale <= f64::EPSILON {
        return true;
    }
    gain / scale > min_relative
}

/// Create initial population from FFD seed + random perturbations.
/// Convert an expected number of relocations into a per-gene probability.
///
/// The GA's knobs are expressed as counts so that the operator stays a local move
/// as the pod count grows; `mutate` needs the probability. See `GaConfig`.
///
/// ```ignore
/// per_gene_rate(4.0, 2714)  // ≈ 0.00147 — four relocations per child
/// ```
fn per_gene_rate(expected_relocations: f64, num_pods: usize) -> f64 {
    if num_pods == 0 {
        return 0.0;
    }
    (expected_relocations / num_pods as f64).clamp(0.0, 1.0)
}

fn init_population(
    seed: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    config: &GaConfig,
    rng: &mut StdRng,
) -> Vec<Blueprint> {
    let mut population = Vec::with_capacity(config.population_size);
    population.push(seed.clone());

    // WHY: perturb the FFD seed to give crossover material to work with. Pure
    // clones would make it useless, but perturbing a fixed *fraction* makes every
    // individual worthless at datacenter scale — 20% of 2,714 pods is 543 random
    // relocations, and no such individual ever beats the seed it came from.
    let rate = per_gene_rate(config.init_mutations, pods.len());
    let variants = (1..config.population_size).map(|_| seed.clone()).collect();
    population.extend(mutate_in_parallel(
        variants, pods, nodes, groups, config, rate, rng,
    ));
    population
}

/// Mutate every blueprint on its own random stream, in parallel (X-8).
///
/// WHY: a mutation that checks fits rebuilds a `Packing` per child, which doubled the
/// time of a generation on the Alibaba seed-42 instance when it ran serially. Each
/// stream is seeded from `rng`, so a run stays reproducible from `GaConfig::seed`.
fn mutate_in_parallel(
    mut blueprints: Vec<Blueprint>,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    config: &GaConfig,
    rate: f64,
    rng: &mut StdRng,
) -> Vec<Blueprint> {
    let streams: Vec<u64> = blueprints.iter().map(|_| rng.random()).collect();
    blueprints
        .par_iter_mut()
        .zip(streams)
        .for_each(|(blueprint, stream)| {
            let mut child_rng = StdRng::seed_from_u64(stream);
            let free = config.free_admission;
            mutate_within_capacity_with_groups(
                free,
                blueprint,
                pods,
                nodes,
                groups,
                rate,
                &mut child_rng,
            );
        });
    blueprints
}

/// Evaluate fitness for every individual in the population.
///
/// ponytail: this is the rayon hot path — .par_iter_mut() vắt kiệt CPU
/// (preplan.md §3). Switching to .iter_mut() reverts to single-threaded.
fn evaluate_all(
    population: &mut [Blueprint],
    index: &FitnessIndex,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    weights: &FitnessWeights,
) {
    population.par_iter_mut().for_each(|bp| {
        bp.node_load = compute_node_loads(&bp.assignment, pods, nodes.len());
        let (fitness, sc) = index.evaluate(bp, pods, nodes, groups, weights);
        bp.fitness = fitness;
        bp.scorecard = sc;
    });
}

struct ChildPlan {
    p1: usize,
    p2: usize,
    cross: bool,
    stream: u64,
}

/// Produce offspring via tournament selection, capacity-safe crossover, and mutation.
fn breed_generation(
    population: &[Blueprint],
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    config: &GaConfig,
    _weights: &FitnessWeights,
    rng: &mut StdRng,
) -> Vec<Blueprint> {
    let knobs = (
        per_gene_rate(config.mutations_per_child, pods.len()),
        config.free_admission,
    );
    let plans: Vec<ChildPlan> = (0..config.population_size)
        .map(|_| ChildPlan {
            p1: tournament_index(population, config.tournament_size, rng),
            p2: tournament_index(population, config.tournament_size, rng),
            cross: rng.random::<f64>() < config.crossover_rate,
            stream: rng.random(),
        })
        .collect();
    plans
        .into_par_iter()
        .map(|plan| breed_one(&plan, population, pods, nodes, groups, knobs))
        .collect()
}

fn breed_one(
    plan: &ChildPlan,
    population: &[Blueprint],
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    knobs: (f64, bool),
) -> Blueprint {
    let (rate, free_admission) = knobs;
    let (p1, p2) = (&population[plan.p1], &population[plan.p2]);
    let mut child_rng = StdRng::seed_from_u64(plan.stream);
    let mut child = if plan.cross {
        let bred = crossover_within_capacity_with_groups(
            free_admission,
            p1,
            p2,
            pods,
            nodes,
            groups,
            &mut child_rng,
        );
        repair_gangs_on(bred, p1, p2, groups, pods, nodes, free_admission)
    } else if p1.fitness < p2.fitness {
        p1.clone()
    } else {
        p2.clone()
    };
    mutate_within_capacity_with_groups(
        free_admission,
        &mut child,
        pods,
        nodes,
        groups,
        rate,
        &mut child_rng,
    );
    child
}

/// Elitism: keep best from parents + offspring combined.
fn select_survivors(
    parents: Vec<Blueprint>,
    offspring: Vec<Blueprint>,
    config: &GaConfig,
) -> Vec<Blueprint> {
    let mut combined: Vec<Blueprint> = parents.into_iter().chain(offspring).collect();
    combined.sort_by(|a, b| {
        a.fitness
            .partial_cmp(&b.fitness)
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    combined.truncate(config.population_size);
    combined
}

/// Return the individual with the lowest (best) fitness.
fn find_best(population: &[Blueprint]) -> &Blueprint {
    population
        .iter()
        .min_by(|a, b| {
            a.fitness
                .partial_cmp(&b.fitness)
                .unwrap_or(std::cmp::Ordering::Equal)
        })
        .expect("population must not be empty")
}

/// Pick k random individuals, return the index of the one with best (lowest) fitness.
fn tournament_index(population: &[Blueprint], k: usize, rng: &mut StdRng) -> usize {
    let k = k.min(population.len());
    (0..k)
        .map(|_| rng.random_range(0..population.len()))
        .min_by(|&a, &b| {
            population[a]
                .fitness
                .partial_cmp(&population[b].fitness)
                .unwrap_or(std::cmp::Ordering::Equal)
        })
        .expect("population must not be empty")
}

/// Fix gang assignments broken by crossover.
///
/// If crossover split a gang and broke capacity, rollback the entire
/// gang assignment to the better parent.
fn repair_gangs_on(
    mut child: Blueprint,
    p1: &Blueprint,
    p2: &Blueprint,
    groups: &[PodGroup],
    pods: &[Pod],
    nodes: &[Node],
    free_admission: bool,
) -> Blueprint {
    for group in groups {
        child.node_load = compute_node_loads(&child.assignment, pods, nodes.len());
        if gang_is_feasible(&child, group, pods, nodes, free_admission) {
            continue;
        }

        let p1_feasible = gang_is_feasible(p1, group, pods, nodes, free_admission);
        let p2_feasible = gang_is_feasible(p2, group, pods, nodes, free_admission);

        if !p1_feasible && !p2_feasible {
            // WHY: If both parents were infeasible (e.g. trapped on fallback node 0),
            // don't rollback. Rollback would just trap the child too. Let it explore!
            continue;
        }

        // Rollback to the parent that had this gang feasible
        let source = match (p1_feasible, p2_feasible) {
            (true, true) => {
                if p1.fitness <= p2.fitness {
                    p1
                } else {
                    p2
                }
            }
            (true, false) => p1,
            (false, true) => p2,
            (false, false) => unreachable!(),
        };

        for &pod_idx in &group.pod_indices {
            child.assignment[pod_idx] = source.assignment[pod_idx];
        }
    }
    child
}

/// Check if a gang satisfies capacity, `min_members`, and `colocate` constraints.
fn gang_is_feasible(
    blueprint: &Blueprint,
    group: &PodGroup,
    pods: &[Pod],
    nodes: &[Node],
    free_admission: bool,
) -> bool {
    is_gang_feasible(
        &blueprint.assignment,
        &blueprint.node_load,
        group,
        pods,
        nodes,
        free_admission,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fitness::compute_fitness;
    use crate::model::ResourceVector;
    use std::collections::HashMap;

    fn pod(name: &str, cpu: f64, ram: f64) -> Pod {
        Pod {
            name: name.into(),
            namespace: "ns".into(),
            requests: ResourceVector::new(cpu, ram, 0.0),
            tolerations: vec![],
            node_selector: HashMap::new(),
            affinity_targets: vec![],
            anti_affinity_targets: vec![],
            affinity_indices: vec![],
            anti_affinity_indices: vec![],
            targets_resolved: false,
            group_name: String::new(),
            topology_spread: None,
            usage: None,
            limits_ram: None,
            gpu_share: None,
            arrival: None,
        }
    }

    fn node(name: &str, cpu: f64, ram: f64) -> Node {
        Node {
            name: name.into(),
            allocatable: ResourceVector::new(cpu, ram, 0.0),
            labels: HashMap::new(),
            taints: vec![],
            zone: String::new(),
            rack: String::new(),
            gpu_devices: None,
        }
    }

    use crate::ga_crossover::crossover_within_capacity;

    #[test]
    fn capacity_safe_crossover_produces_valid_length() {
        let pods = vec![pod("a", 1.0, 2.0), pod("b", 1.0, 2.0), pod("c", 1.0, 2.0)];
        let nodes = vec![
            node("n0", 4.0, 16.0),
            node("n1", 4.0, 16.0),
            node("n2", 4.0, 16.0),
        ];
        let p1 = Blueprint {
            assignment: vec![0, 1, 2],
            fitness: 1.0,
            node_load: vec![],
            scorecard: Default::default(),
        };
        let p2 = Blueprint {
            assignment: vec![2, 1, 0],
            fitness: 2.0,
            node_load: vec![],
            scorecard: Default::default(),
        };
        let mut rng = StdRng::seed_from_u64(42);
        let child = crossover_within_capacity(false, &p1, &p2, &pods, &nodes, &mut rng);
        assert_eq!(child.assignment.len(), 3);
    }

    #[test]
    fn ga_improves_or_maintains_seed_fitness() {
        let pods = vec![pod("a", 1.0, 2.0), pod("b", 1.0, 2.0)];
        let nodes = vec![node("n0", 4.0, 16.0), node("n1", 4.0, 16.0)];
        let seed = Blueprint {
            assignment: vec![0, 0],
            fitness: 0.0,
            node_load: compute_node_loads(&[0, 0], &pods, 2),
            scorecard: Default::default(),
        };
        let config = GaConfig {
            population_size: 16,
            max_generations: 20,
            early_stop_generations: 10,
            ..GaConfig::default()
        };
        let weights = FitnessWeights::default();
        let (seed_fitness, _) = compute_fitness(&seed, &pods, &nodes, &[], &weights);

        let outcome = run_ga(&seed, &pods, &nodes, &[], &config, &weights);
        assert!(outcome.best.fitness <= seed_fitness + 1e-9);
    }

    #[test]
    fn improvement_threshold_ignores_gains_below_the_bound() {
        // 0.0003 on 1.58 million is the gain that kept resetting stale_count (#20).
        assert!(!exceeds_improvement_threshold(
            1582568.126,
            1582568.1257,
            1e-4
        ));
        // One node emptied: 6.2e-3 relative, comfortably over the bound.
        assert!(exceeds_improvement_threshold(
            1582553.117,
            1572736.618,
            1e-4
        ));
    }

    #[test]
    fn improvement_threshold_rejects_non_gains_and_scales_to_the_anchor() {
        assert!(!exceeds_improvement_threshold(100.0, 100.0, 1e-4));
        assert!(!exceeds_improvement_threshold(100.0, 101.0, 1e-4));
        // Exactly at the bound is not "exceeding" it. Values chosen to be exact in
        // binary so the assertion tests the comparison, not float representation.
        assert!(!exceeds_improvement_threshold(128.0, 64.0, 0.5));
        assert!(exceeds_improvement_threshold(128.0, 63.0, 0.5));
        // A zero anchor has no scale to measure against, so any gain counts.
        assert!(exceeds_improvement_threshold(0.0, -1e-9, 1e-4));
    }

    /// Regression for #20: a run whose gains stay under the threshold must stop.
    ///
    /// The threshold is set to 50% so that no realistic generation qualifies as
    /// progress, which is the situation the MSC Irina benchmark was in at 1e-4.
    #[test]
    fn run_stops_early_when_gains_stay_under_the_threshold() {
        let pods = vec![pod("a", 1.0, 2.0), pod("b", 1.0, 2.0), pod("c", 1.0, 2.0)];
        let nodes = vec![node("n0", 4.0, 16.0), node("n1", 4.0, 16.0)];
        let seed = Blueprint {
            assignment: vec![0, 0, 1],
            fitness: 0.0,
            node_load: compute_node_loads(&[0, 0, 1], &pods, 2),
            scorecard: Default::default(),
        };
        let config = GaConfig {
            population_size: 16,
            max_generations: 200,
            early_stop_generations: 5,
            min_relative_improvement: 0.5,
            ..GaConfig::default()
        };
        let weights = FitnessWeights::default();

        let outcome = run_ga(&seed, &pods, &nodes, &[], &config, &weights);

        assert!(outcome.stopped_early, "run burned its whole budget");
        assert!(
            outcome.generations_run <= config.early_stop_generations + 1,
            "stopped at generation {}, expected at most {}",
            outcome.generations_run,
            config.early_stop_generations + 1,
        );
    }

    // ─── Per-device GPU (IR v1 §3.4, X-3) ───────────────────────────────

    use crate::test_fixtures::{eight_gpu_node, sixty_percent_then_half};

    /// All nine done-when pods on one eight-device node, as one gang of nine.
    fn device_bound_gang() -> (Blueprint, Vec<Pod>, Vec<Node>, PodGroup) {
        let pods = sixty_percent_then_half();
        let nodes = vec![eight_gpu_node("a")];
        let assignment = vec![0; pods.len()];
        let node_load = crate::phase1_ffd::compute_node_loads(&assignment, &pods, 1);
        let blueprint = Blueprint {
            assignment,
            fitness: 0.0,
            node_load,
            scorecard: Default::default(),
        };
        let group = PodGroup {
            name: "g".into(),
            pod_indices: (0..pods.len()).collect(),
            min_members: pods.len(),
            node_selector: HashMap::new(),
            colocate: false,
        };
        (blueprint, pods, nodes, group)
    }

    #[test]
    fn gang_on_a_node_whose_devices_cannot_hold_it_is_not_feasible() {
        let (blueprint, pods, nodes, group) = device_bound_gang();
        assert!(!gang_is_feasible(&blueprint, &group, &pods, &nodes, false));
    }

    // ─── Operators within capacity (X-8) ────────────────────────────────

    use crate::test_fixtures::{breaches_a_node, nearly_full_cluster};

    #[test]
    fn initial_population_starts_within_capacity() {
        let (pods, nodes, assignment) = nearly_full_cluster();
        let seed = Blueprint {
            node_load: compute_node_loads(&assignment, &pods, nodes.len()),
            assignment,
            fitness: 0.0,
            scorecard: Default::default(),
        };
        let config = GaConfig {
            population_size: 64,
            init_mutations: 6.0,
            free_admission: true,
            ..GaConfig::default()
        };
        let mut rng = StdRng::seed_from_u64(42);
        let population = init_population(&seed, &pods, &nodes, &[], &config, &mut rng);
        let breached = population
            .iter()
            .filter(|bp| breaches_a_node(&bp.assignment, &pods, &nodes))
            .count();
        assert_eq!(
            breached,
            0,
            "{breached} of {} individuals breach",
            population.len()
        );
    }
}
