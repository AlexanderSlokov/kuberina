//! Phase 2 GA mutation and crossover operators for Pod groups (`colocate` and `min_members`).

use rand::Rng;
use rand::rngs::StdRng;
use rand::seq::IndexedRandom;

use crate::gang_packing::{
    fallback_group_node, first_fit_group_packing, fits_group_packing, fitting_group_nodes,
    place_group_packing, remove_group_packing,
};
use crate::gangs::pod_group_index;
use crate::model::{PodGroup, UNPLACED, placements};
use crate::packing::Packing;

/// Place all unplaced Pods of `members` together onto a random fitting node.
///
/// ```ignore
/// let ok = place_group_on_fitting_node(&mut packing, &group.pod_indices, &mut rng);
/// ```
pub fn place_group_on_fitting_node(
    packing: &mut Packing,
    members: &[usize],
    rng: &mut StdRng,
) -> bool {
    let unplaced: Vec<usize> = members
        .iter()
        .copied()
        .filter(|&p| packing.node_of(p) == UNPLACED)
        .collect();
    if unplaced.is_empty() {
        return false;
    }
    let Some(&target) = fitting_group_nodes(packing, &unplaced).choose(rng) else {
        return false;
    };
    place_group_packing(packing, &unplaced, target);
    true
}

/// Move all placed Pods of `members` together onto another fitting node.
///
/// If no other node fits all placed members together, restores their original positions.
///
/// ```ignore
/// let moved = move_group_to_fitting_node(&mut packing, &group.pod_indices, &mut rng);
/// ```
pub fn move_group_to_fitting_node(
    packing: &mut Packing,
    members: &[usize],
    rng: &mut StdRng,
) -> bool {
    let placed = placed_members(packing, members);
    if placed.is_empty() {
        return false;
    }
    let moved_pods: Vec<usize> = placed.iter().map(|&(p, _)| p).collect();
    let exclude = same_node_if_full(&placed, members.len());
    remove_group_packing(packing, &moved_pods);
    relocate_or_restore(packing, &moved_pods, &placed, exclude, rng)
}

fn placed_members(packing: &Packing, members: &[usize]) -> Vec<(usize, usize)> {
    members
        .iter()
        .map(|&p| (p, packing.node_of(p)))
        .filter(|&(_, n)| n != UNPLACED)
        .collect()
}

fn same_node_if_full(placed: &[(usize, usize)], total: usize) -> Option<usize> {
    let all_same = placed.len() == total && placed.iter().all(|&(_, n)| n == placed[0].1);
    all_same.then_some(placed[0].1)
}

fn relocate_or_restore(
    packing: &mut Packing,
    moved_pods: &[usize],
    placed: &[(usize, usize)],
    exclude: Option<usize>,
    rng: &mut StdRng,
) -> bool {
    let candidates: Vec<usize> = fitting_group_nodes(packing, moved_pods)
        .into_iter()
        .filter(|&n| Some(n) != exclude)
        .collect();
    if let Some(&target) = candidates.choose(rng) {
        place_group_packing(packing, moved_pods, target);
        return true;
    }
    placed.iter().for_each(|&(p, n)| packing.place(p, n));
    false
}

/// Apply free-admission place or unplace mutation while respecting `colocate` and `min_members`.
///
/// ```ignore
/// mutate_group_admission(&mut packing, pod_idx, &group, unplace_share, &mut rng);
/// ```
pub fn mutate_group_admission(
    packing: &mut Packing,
    pod_idx: usize,
    group: &PodGroup,
    unplace_share: f64,
    rng: &mut StdRng,
) {
    if group.colocate {
        mutate_colocate_admission(packing, pod_idx, group, unplace_share, rng);
        return;
    }
    if packing.node_of(pod_idx) == UNPLACED {
        place_non_colocate_member(packing, pod_idx, group, rng);
        return;
    }
    if rng.random_bool(unplace_share) {
        unplace_non_colocate_member(packing, pod_idx, group);
    }
}

fn unplace_non_colocate_member(packing: &mut Packing, pod_idx: usize, group: &PodGroup) {
    packing.remove(pod_idx);
    let remaining = count_placed(packing, &group.pod_indices);
    if remaining > 0 && remaining < group.min_members {
        remove_group_packing(packing, &group.pod_indices);
    }
}

fn mutate_colocate_admission(
    packing: &mut Packing,
    pod_idx: usize,
    group: &PodGroup,
    unplace_share: f64,
    rng: &mut StdRng,
) {
    if packing.node_of(pod_idx) == UNPLACED {
        place_colocate_member(packing, pod_idx, group, rng);
        return;
    }
    if rng.random_bool(unplace_share) {
        remove_group_packing(packing, &group.pod_indices);
    }
}

fn place_colocate_member(
    packing: &mut Packing,
    pod_idx: usize,
    group: &PodGroup,
    rng: &mut StdRng,
) {
    let placed_node = group
        .pod_indices
        .iter()
        .map(|&p| packing.node_of(p))
        .find(|&n| n != UNPLACED);
    match placed_node {
        None => {
            place_group_on_fitting_node(packing, &group.pod_indices, rng);
        }
        Some(n) if packing.fits(pod_idx, n) => packing.place(pod_idx, n),
        Some(_) => {}
    }
}

fn place_non_colocate_member(
    packing: &mut Packing,
    pod_idx: usize,
    group: &PodGroup,
    rng: &mut StdRng,
) {
    let mut newly_placed = Vec::new();
    if let Some(&n) = packing.fitting_nodes(pod_idx).choose(rng) {
        packing.place(pod_idx, n);
        newly_placed.push(pod_idx);
    }
    fill_min_members(packing, group, &mut newly_placed, rng);
    if count_placed(packing, &group.pod_indices) < group.min_members {
        newly_placed.into_iter().for_each(|p| packing.remove(p));
    }
}

fn fill_min_members(
    packing: &mut Packing,
    group: &PodGroup,
    newly_placed: &mut Vec<usize>,
    rng: &mut StdRng,
) {
    for &m in &group.pod_indices {
        if count_placed(packing, &group.pod_indices) >= group.min_members {
            return;
        }
        if packing.node_of(m) == UNPLACED
            && let Some(&n) = packing.fitting_nodes(m).choose(rng)
        {
            packing.place(m, n);
            newly_placed.push(m);
        }
    }
}

fn count_placed(packing: &Packing, members: &[usize]) -> usize {
    members
        .iter()
        .filter(|&&p| packing.node_of(p) != UNPLACED)
        .count()
}

/// Trade one placed non-group Pod for unplaced non-group Pods on its node.
///
/// ```ignore
/// trade_non_group_pod(&mut packing, &groups, &mut rng);
/// ```
pub fn trade_non_group_pod(packing: &mut Packing, groups: &[PodGroup], rng: &mut StdRng) {
    let group_of = pod_group_index(packing.pods().len(), groups);
    let candidates: Vec<usize> = placements(packing.assignment())
        .map(|(p, _)| p)
        .filter(|&p| group_of[p].is_none())
        .collect();
    let Some(&declined) = candidates.choose(rng) else {
        return;
    };
    let node_idx = packing.node_of(declined);
    packing.remove(declined);
    for pod_idx in sorted_unplaced_non_group(packing, declined, &group_of) {
        if packing.fits(pod_idx, node_idx) {
            packing.place(pod_idx, node_idx);
        }
    }
}

fn sorted_unplaced_non_group(
    packing: &Packing,
    declined: usize,
    group_of: &[Option<usize>],
) -> Vec<usize> {
    let mut unplaced: Vec<usize> = (0..packing.pods().len())
        .filter(|&p| p != declined && packing.node_of(p) == UNPLACED && group_of[p].is_none())
        .collect();
    let pods = packing.pods();
    unplaced.sort_by(|&a, &b| {
        pods[b]
            .requests
            .gpu
            .total_cmp(&pods[a].requests.gpu)
            .then_with(|| pods[a].requests.cpu.total_cmp(&pods[b].requests.cpu))
            .then_with(|| a.cmp(&b))
    });
    unplaced
}

/// Cross over one `colocate: true` group atomically onto `packing`.
///
/// ```ignore
/// crossover_colocate_group(&mut packing, free_admission, &group, &p1.assignment, &p2.assignment, &mut rng);
/// ```
pub fn crossover_colocate_group(
    packing: &mut Packing,
    free_admission: bool,
    group: &PodGroup,
    a1: &[usize],
    a2: &[usize],
    rng: &mut StdRng,
) {
    let (first, second) = ordered_parent_choices(a1, a2, group, free_admission, rng);
    if try_colocate_choice(packing, free_admission, first.as_ref())
        || try_colocate_choice(packing, free_admission, second.as_ref())
    {
        return;
    }
    let hint = first.or(second).map(|c| c.0).filter(|&n| n != UNPLACED);
    fallback_colocate_crossover(packing, free_admission, &group.pod_indices, hint, rng);
}

type ColocateChoice = Option<(usize, Vec<usize>)>;

fn ordered_parent_choices(
    a1: &[usize],
    a2: &[usize],
    group: &PodGroup,
    free_admission: bool,
    rng: &mut StdRng,
) -> (ColocateChoice, ColocateChoice) {
    let c1 = parent_colocate_choice(a1, group, free_admission);
    let c2 = parent_colocate_choice(a2, group, free_admission);
    if rng.random_bool(0.5) {
        (c1, c2)
    } else {
        (c2, c1)
    }
}

fn fallback_colocate_crossover(
    packing: &mut Packing,
    free_admission: bool,
    members: &[usize],
    hint: Option<usize>,
    rng: &mut StdRng,
) {
    if free_admission {
        place_group_on_fitting_node(packing, members, rng);
        return;
    }
    if let Some(n) = first_fit_group_packing(packing, members) {
        place_group_packing(packing, members, n);
        return;
    }
    let fallback =
        hint.unwrap_or_else(|| fallback_group_node(packing.pods(), members, packing.nodes()));
    place_group_packing(packing, members, fallback);
}

fn parent_colocate_choice(
    assignment: &[usize],
    group: &PodGroup,
    free_admission: bool,
) -> Option<(usize, Vec<usize>)> {
    let placed: Vec<usize> = group
        .pod_indices
        .iter()
        .copied()
        .filter(|&p| assignment[p] != UNPLACED)
        .collect();
    if placed.is_empty() {
        return free_admission.then_some((UNPLACED, Vec::new()));
    }
    let node_idx = assignment[placed[0]];
    let same_node = placed.iter().all(|&p| assignment[p] == node_idx);
    let enough = placed.len() >= group.min_members
        && (free_admission || placed.len() == group.pod_indices.len());
    (same_node && enough).then_some((node_idx, placed))
}

fn try_colocate_choice(
    packing: &mut Packing,
    free_admission: bool,
    choice: Option<&(usize, Vec<usize>)>,
) -> bool {
    let Some((node_idx, members)) = choice else {
        return false;
    };
    if *node_idx == UNPLACED {
        return free_admission;
    }
    if !fits_group_packing(packing, members, *node_idx) {
        return false;
    }
    place_group_packing(packing, members, *node_idx);
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_fixtures::{cpu_node, cpu_pod};
    use rand::SeedableRng;
    use std::collections::HashMap;

    fn colocate_group(indices: Vec<usize>, min_members: usize) -> PodGroup {
        PodGroup {
            name: "g".into(),
            pod_indices: indices,
            min_members,
            node_selector: HashMap::new(),
            colocate: true,
        }
    }

    #[test]
    fn place_and_move_group_keep_members_together() {
        let pods = vec![cpu_pod("a", 2.0), cpu_pod("b", 2.0)];
        let nodes = vec![cpu_node("n0", 4.0), cpu_node("n1", 4.0)];
        let mut packing = Packing::new(&pods, &nodes);
        let mut rng = StdRng::seed_from_u64(1);
        assert!(place_group_on_fitting_node(&mut packing, &[0, 1], &mut rng));
        let first = packing.node_of(0);
        assert_eq!(packing.node_of(1), first);
        assert!(move_group_to_fitting_node(&mut packing, &[0, 1], &mut rng));
        assert_eq!(packing.node_of(0), packing.node_of(1));
        assert_ne!(packing.node_of(0), first);
    }

    #[test]
    fn mutate_admission_and_crossover_preserve_colocate() {
        let pods = vec![cpu_pod("a", 2.0), cpu_pod("b", 2.0), cpu_pod("free", 1.0)];
        let nodes = vec![cpu_node("n0", 4.0), cpu_node("n1", 4.0)];
        let g = colocate_group(vec![0, 1], 2);
        let mut packing = Packing::from_assignment(&pods, &nodes, &[0, 0, UNPLACED]);
        let mut rng = StdRng::seed_from_u64(7);
        mutate_group_admission(&mut packing, 0, &g, 1.0, &mut rng);
        assert_eq!(packing.assignment(), &[UNPLACED, UNPLACED, UNPLACED]);
        mutate_group_admission(&mut packing, 0, &g, 0.0, &mut rng);
        assert_ne!(packing.node_of(0), UNPLACED);
        assert_eq!(packing.node_of(0), packing.node_of(1));

        let mut crossed = Packing::new(&pods, &nodes);
        crossover_colocate_group(&mut crossed, false, &g, &[0, 0, 1], &[1, 1, 0], &mut rng);
        assert_eq!(crossed.node_of(0), crossed.node_of(1));
    }

    #[test]
    fn trade_non_group_pod_never_declines_gang_members() {
        let pods = vec![cpu_pod("g0", 2.0), cpu_pod("g1", 2.0), cpu_pod("solo", 4.0)];
        let nodes = vec![cpu_node("n0", 4.0), cpu_node("n1", 4.0)];
        let g = colocate_group(vec![0, 1], 2);
        let mut packing = Packing::from_assignment(&pods, &nodes, &[0, 0, 1]);
        let mut rng = StdRng::seed_from_u64(3);
        trade_non_group_pod(&mut packing, &[g], &mut rng);
        assert_eq!(packing.node_of(0), 0);
        assert_eq!(packing.node_of(1), 0);
    }
}
