//! Capacity-safe uniform crossover for the genetic algorithm (backlog X-13).
//!
//! Blind gene-by-gene uniform crossover breached node capacity in 135 to 160 of 300
//! trials on a nearly full cluster (`2026-11-08-ga-moves-within-capacity.md`), wasting
//! half of the offspring budget. Here, genes on which both parents agree are placed
//! directly onto a `Packing`, and differing genes check `Packing::fits` before taking
//! either parent's node.

use rand::Rng;
use rand::rngs::StdRng;

use crate::ga_mutation::place_on_fitting_node;
use crate::gangs::{colocate_group_index, crossover_colocate_group};
use crate::model::{Blueprint, Node, Pod, PodGroup, UNPLACED};
use crate::packing::Packing;

/// Breed one child from `p1` and `p2` while keeping feasible parents within capacity.
///
/// Agreed placements copy directly. Differing genes try a randomly chosen parent first
/// and the other parent second; if neither fits, `free_admission` tries a random fitting
/// node (or leaves the Pod `UNPLACED`), while full-assignment mode uses `first_fit_node`
/// and falls back to the chosen parent only when the cluster itself cannot fit the Pod.
///
/// ```
/// # use kuberina_engine::ga_crossover::crossover_within_capacity;
/// # use kuberina_engine::model::{Blueprint, Node, Pod, ResourceVector};
/// # use rand::SeedableRng;
/// # use rand::rngs::StdRng;
/// # use std::collections::HashMap;
/// let nodes = vec![
///     Node { name: "a".into(), allocatable: ResourceVector::new(4.0, 8.0, 0.0),
///            labels: HashMap::new(), taints: vec![], zone: String::new(), rack: String::new(), gpu_devices: None },
///     Node { name: "b".into(), allocatable: ResourceVector::new(4.0, 8.0, 0.0),
///            labels: HashMap::new(), taints: vec![], zone: String::new(), rack: String::new(), gpu_devices: None },
/// ];
/// let pods = vec![
///     Pod { name: "p1".into(), namespace: "ns".into(), requests: ResourceVector::new(3.0, 1.0, 0.0),
///           tolerations: vec![], node_selector: HashMap::new(), affinity_targets: vec![],
///           anti_affinity_targets: vec![], affinity_indices: vec![],
///           anti_affinity_indices: vec![], targets_resolved: false,
///           group_name: String::new(), topology_spread: None,
///           usage: None, limits_ram: None, gpu_share: None, arrival: None },
///     Pod { name: "p2".into(), namespace: "ns".into(), requests: ResourceVector::new(3.0, 1.0, 0.0),
///           tolerations: vec![], node_selector: HashMap::new(), affinity_targets: vec![],
///           anti_affinity_targets: vec![], affinity_indices: vec![],
///           anti_affinity_indices: vec![], targets_resolved: false,
///           group_name: String::new(), topology_spread: None,
///           usage: None, limits_ram: None, gpu_share: None, arrival: None },
/// ];
/// let p1 = Blueprint { assignment: vec![0, 1], fitness: 0.0, node_load: vec![], scorecard: Default::default() };
/// let p2 = Blueprint { assignment: vec![1, 0], fitness: 0.0, node_load: vec![], scorecard: Default::default() };
/// let mut rng = StdRng::seed_from_u64(42);
/// let child = crossover_within_capacity(false, &p1, &p2, &pods, &nodes, &mut rng);
/// assert_ne!(child.assignment[0], child.assignment[1]);
/// ```
pub fn crossover_within_capacity(
    free_admission: bool,
    p1: &Blueprint,
    p2: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    rng: &mut StdRng,
) -> Blueprint {
    crossover_within_capacity_with_groups(free_admission, p1, p2, pods, nodes, &[], rng)
}

/// Breed one child from `p1` and `p2`, keeping feasible parents within capacity and
/// crossing over `colocate: true` groups atomically.
///
/// ```ignore
/// let child = crossover_within_capacity_with_groups(false, &p1, &p2, &pods, &nodes, &groups, &mut rng);
/// ```
pub fn crossover_within_capacity_with_groups(
    free_admission: bool,
    p1: &Blueprint,
    p2: &Blueprint,
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    rng: &mut StdRng,
) -> Blueprint {
    let mut packing = Packing::new(pods, nodes);
    let colocate_of = colocate_group_index(pods.len(), groups);
    crossover_colocate_groups(&mut packing, free_admission, groups, p1, p2, rng);
    let differing = place_agreed_genes(&mut packing, &p1.assignment, &p2.assignment, &colocate_of);
    resolve_differing_genes(&mut packing, free_admission, &differing, p1, p2, rng);
    blueprint_of(packing.into_assignment())
}

fn blueprint_of(assignment: Vec<usize>) -> Blueprint {
    Blueprint {
        assignment,
        fitness: 0.0,
        node_load: Vec::new(),
        scorecard: Default::default(),
    }
}

fn crossover_colocate_groups(
    packing: &mut Packing,
    free_admission: bool,
    groups: &[PodGroup],
    p1: &Blueprint,
    p2: &Blueprint,
    rng: &mut StdRng,
) {
    for group in groups.iter().filter(|g| g.colocate) {
        crossover_colocate_group(
            packing,
            free_admission,
            group,
            &p1.assignment,
            &p2.assignment,
            rng,
        );
    }
}

fn resolve_differing_genes(
    packing: &mut Packing,
    free_admission: bool,
    differing: &[usize],
    p1: &Blueprint,
    p2: &Blueprint,
    rng: &mut StdRng,
) {
    for &pod_idx in differing {
        resolve_differing_gene(
            packing,
            free_admission,
            pod_idx,
            p1.assignment[pod_idx],
            p2.assignment[pod_idx],
            rng,
        );
    }
}

/// Place genes where `a == b` (when feasible) and return indices where `a != b`.
fn place_agreed_genes(
    packing: &mut Packing,
    a: &[usize],
    b: &[usize],
    colocate_of: &[Option<usize>],
) -> Vec<usize> {
    let mut differing = Vec::new();
    for (pod_idx, (&na, &nb)) in a.iter().zip(b.iter()).enumerate() {
        if colocate_of[pod_idx].is_some() {
            continue;
        }
        if na != nb {
            differing.push(pod_idx);
        } else if na != UNPLACED && packing.fits(pod_idx, na) {
            packing.place(pod_idx, na);
        } else if na != UNPLACED {
            differing.push(pod_idx);
        }
    }
    differing
}

fn resolve_differing_gene(
    packing: &mut Packing,
    free_admission: bool,
    pod_idx: usize,
    node_a: usize,
    node_b: usize,
    rng: &mut StdRng,
) {
    let (first, second) = if rng.random_bool(0.5) {
        (node_a, node_b)
    } else {
        (node_b, node_a)
    };
    if try_parent_choice(packing, free_admission, pod_idx, first) {
        return;
    }
    if try_parent_choice(packing, free_admission, pod_idx, second) {
        return;
    }
    fallback_gene(packing, free_admission, pod_idx, first, second, rng);
}

fn try_parent_choice(
    packing: &mut Packing,
    free_admission: bool,
    pod_idx: usize,
    choice: usize,
) -> bool {
    if choice == UNPLACED {
        return free_admission;
    }
    if !packing.fits(pod_idx, choice) {
        return false;
    }
    packing.place(pod_idx, choice);
    true
}

fn fallback_gene(
    packing: &mut Packing,
    free_admission: bool,
    pod_idx: usize,
    first: usize,
    second: usize,
    rng: &mut StdRng,
) {
    if free_admission {
        place_on_fitting_node(packing, pod_idx, rng);
        return;
    }
    if let Some(node_idx) = packing.first_fit_node(pod_idx) {
        packing.place(pod_idx, node_idx);
        return;
    }
    let inherited = if first != UNPLACED { first } else { second };
    packing.place(
        pod_idx,
        inherited.min(packing.nodes().len().saturating_sub(1)),
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ga_mutation::mutate_within_capacity;
    use crate::test_fixtures::{breaches_a_node, nearly_full_cluster};
    use rand::SeedableRng;

    #[test]
    fn crossover_never_breaches_capacity_across_three_hundred_trials() {
        let (pods, nodes, base) = nearly_full_cluster();
        let mut rng = StdRng::seed_from_u64(42);
        for _ in 0..300 {
            let mut p1 = Blueprint {
                assignment: base.clone(),
                fitness: 0.0,
                node_load: vec![],
                scorecard: Default::default(),
            };
            let mut p2 = p1.clone();
            mutate_within_capacity(true, &mut p1, &pods, &nodes, 0.5, &mut rng);
            mutate_within_capacity(true, &mut p2, &pods, &nodes, 0.5, &mut rng);
            let child = crossover_within_capacity(true, &p1, &p2, &pods, &nodes, &mut rng);
            assert!(!breaches_a_node(&child.assignment, &pods, &nodes));
        }
    }
}
