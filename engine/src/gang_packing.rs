//! Phase 1 atomic packing helpers for Pod groups (`colocate` and `min_members`).

use crate::csp::can_place_pod_on_node;
use crate::device_bfd::{alignment_score, pick_tightest_devices};
use crate::gangs::{distinct_placed_nodes, pod_group_index};
use crate::gpu_devices::{DeviceLedger, device_demand, unplaced_device_milli};
use crate::model::{Node, Pod, PodGroup, ResourceVector, UNPLACED};
use crate::packing::Packing;

/// Sum resource requests of all Pods in `members`.
///
/// ```ignore
/// let total = combined_demand(&pods, &group.pod_indices);
/// ```
pub fn combined_demand(pods: &[Pod], members: &[usize]) -> ResourceVector {
    members
        .iter()
        .fold(ResourceVector::zero(), |acc, &p| acc + pods[p].requests)
}

/// Return true if every Pod in `members` satisfies selectors and taints on `node`.
///
/// ```ignore
/// let ok = all_selectors_match(&pods, &group.pod_indices, &nodes[0]);
/// ```
pub fn all_selectors_match(pods: &[Pod], members: &[usize], node: &Node) -> bool {
    members
        .iter()
        .all(|&p| can_place_pod_on_node(&pods[p], node))
}

/// Return true if `node` has GPU device room for all `members` added to `devices`.
///
/// ```ignore
/// let ok = devices_fit_group(&nodes[0], 0, &ledger, &pods, &group.pod_indices);
/// ```
pub fn devices_fit_group(
    node: &Node,
    node_idx: usize,
    devices: &DeviceLedger,
    pods: &[Pod],
    members: &[usize],
) -> bool {
    let Some(device_count) = node.gpu_devices else {
        return true;
    };
    if members.iter().all(|&p| device_demand(&pods[p]).is_none()) {
        return true;
    }
    let mut trial = devices.demands_on(node_idx).to_vec();
    trial.extend(members.iter().filter_map(|&p| device_demand(&pods[p])));
    unplaced_device_milli(device_count, &trial) == 0
}

/// Return true if `members` fit together onto `node_idx` given `residual` and `devices`.
///
/// ```ignore
/// let ok = fits_group_raw(&pods, &members, &nodes[0], 0, residual[0], &ledger);
/// ```
pub fn fits_group_raw(
    pods: &[Pod],
    members: &[usize],
    node: &Node,
    node_idx: usize,
    residual: ResourceVector,
    devices: &DeviceLedger,
) -> bool {
    all_selectors_match(pods, members, node)
        && residual.fits(combined_demand(pods, members))
        && devices_fit_group(node, node_idx, devices, pods, members)
}

/// Return true if all `members` fit together on `node_idx` in `packing`.
///
/// ```ignore
/// let ok = fits_group_packing(&packing, &group.pod_indices, 0);
/// ```
pub fn fits_group_packing(packing: &Packing, members: &[usize], node_idx: usize) -> bool {
    fits_group_raw(
        packing.pods(),
        members,
        &packing.nodes()[node_idx],
        node_idx,
        packing.residual_on(node_idx),
        packing.device_ledger(),
    )
}

/// Place every unplaced Pod in `members` onto `node_idx` in `packing`.
///
/// ```ignore
/// place_group_packing(&mut packing, &group.pod_indices, 0);
/// ```
pub fn place_group_packing(packing: &mut Packing, members: &[usize], node_idx: usize) {
    for &pod_idx in members {
        if packing.node_of(pod_idx) == UNPLACED {
            packing.place(pod_idx, node_idx);
        }
    }
}

/// Remove every placed Pod in `members` from `packing`.
///
/// ```ignore
/// remove_group_packing(&mut packing, &group.pod_indices);
/// ```
pub fn remove_group_packing(packing: &mut Packing, members: &[usize]) {
    for &pod_idx in members {
        if packing.node_of(pod_idx) != UNPLACED {
            packing.remove(pod_idx);
        }
    }
}

/// Return the lowest-index node that fits all `members` together in `packing`.
///
/// ```ignore
/// let node_idx = first_fit_group_packing(&packing, &group.pod_indices);
/// ```
pub fn first_fit_group_packing(packing: &Packing, members: &[usize]) -> Option<usize> {
    (0..packing.nodes().len()).find(|&n| fits_group_packing(packing, members, n))
}

/// Return all nodes that fit all `members` together in `packing`.
///
/// ```ignore
/// let candidates = fitting_group_nodes(&packing, &group.pod_indices);
/// ```
pub fn fitting_group_nodes(packing: &Packing, members: &[usize]) -> Vec<usize> {
    (0..packing.nodes().len())
        .filter(|&n| fits_group_packing(packing, members, n))
        .collect()
}

/// Return the first node matching all `members` selectors and taints, or `0`.
///
/// ```ignore
/// let fallback = fallback_group_node(&pods, &group.pod_indices, &nodes);
/// ```
pub fn fallback_group_node(pods: &[Pod], members: &[usize], nodes: &[Node]) -> usize {
    (0..nodes.len())
        .find(|&n| all_selectors_match(pods, members, &nodes[n]))
        .unwrap_or(0)
}

/// Unplace any group in `packing` that has `0 < placed < min_members` or violates `colocate`.
///
/// Returns `true` if any group was rolled back.
///
/// ```ignore
/// rollback_infeasible_groups(&mut packing, &groups);
/// ```
pub fn rollback_infeasible_groups(packing: &mut Packing, groups: &[PodGroup]) -> bool {
    let mut rolled_back = false;
    for group in groups {
        let placed = group
            .pod_indices
            .iter()
            .filter(|&&p| packing.node_of(p) != UNPLACED)
            .count();
        let split =
            group.colocate && distinct_placed_nodes(packing.assignment(), &group.pod_indices) > 1;
        if (placed > 0 && placed < group.min_members) || split {
            remove_group_packing(packing, &group.pod_indices);
            rolled_back = true;
        }
    }
    rolled_back
}

/// Mutable state tracked while packing node prefixes in `device_bfd`.
pub struct PrefixState {
    pub assignment: Vec<usize>,
    pub residual: Vec<ResourceVector>,
    pub ledger: DeviceLedger,
    pub used: Vec<bool>,
}

impl PrefixState {
    /// Initialize prefix-packing state with all Pods `UNPLACED`.
    ///
    /// ```ignore
    /// let mut state = PrefixState::new(pods.len(), &nodes);
    /// ```
    pub fn new(num_pods: usize, nodes: &[Node]) -> Self {
        Self {
            assignment: vec![UNPLACED; num_pods],
            residual: nodes.iter().map(|n| n.allocatable).collect(),
            ledger: DeviceLedger::new(nodes.len()),
            used: vec![false; nodes.len()],
        }
    }
}

/// Mutable state tracked during overload BFD in `device_bfd`.
pub struct OverloadState {
    pub assignment: Vec<usize>,
    pub residual: Vec<ResourceVector>,
    pub free_devs: Vec<Vec<u32>>,
}

impl OverloadState {
    /// Initialize overload-packing state with all Pods `UNPLACED`.
    ///
    /// ```ignore
    /// let mut state = OverloadState::new(pods.len(), &nodes);
    /// ```
    pub fn new(num_pods: usize, nodes: &[Node]) -> Self {
        Self {
            assignment: vec![UNPLACED; num_pods],
            residual: nodes.iter().map(|n| n.allocatable).collect(),
            free_devs: nodes
                .iter()
                .map(|n| vec![1000; n.gpu_devices.unwrap_or(0) as usize])
                .collect(),
        }
    }
}

/// Place a `colocate: true` group onto the highest-alignment allowed node during device BFD.
///
/// ```ignore
/// place_colocate_prefix(&members, &mut handled[g], &pods, &nodes, allowed, scale, &mut state);
/// ```
pub fn place_colocate_prefix(
    members: &[usize],
    handled: &mut bool,
    pods: &[Pod],
    nodes: &[Node],
    allowed: &[usize],
    scale: ResourceVector,
    state: &mut PrefixState,
) {
    if *handled {
        return;
    }
    *handled = true;
    if let Some(node_idx) = best_prefix_group_node(members, pods, nodes, allowed, scale, state) {
        commit_prefix_group(members, node_idx, pods, state);
    }
}

fn best_prefix_group_node(
    members: &[usize],
    pods: &[Pod],
    nodes: &[Node],
    allowed: &[usize],
    scale: ResourceVector,
    state: &PrefixState,
) -> Option<usize> {
    let total = combined_demand(pods, members);
    allowed
        .iter()
        .copied()
        .filter(|&n| prefix_group_fits(members, pods, nodes, n, state))
        .max_by(|&a, &b| compare_prefix_nodes(a, b, total, scale, state))
}

fn prefix_group_fits(
    members: &[usize],
    pods: &[Pod],
    nodes: &[Node],
    n: usize,
    state: &PrefixState,
) -> bool {
    fits_group_raw(
        pods,
        members,
        &nodes[n],
        n,
        state.residual[n],
        &state.ledger,
    )
}

fn compare_prefix_nodes(
    a: usize,
    b: usize,
    total: ResourceVector,
    scale: ResourceVector,
    state: &PrefixState,
) -> std::cmp::Ordering {
    let sa = alignment_score(total, state.residual[a], state.used[a], scale);
    let sb = alignment_score(total, state.residual[b], state.used[b], scale);
    sa.total_cmp(&sb).then_with(|| b.cmp(&a))
}

fn commit_prefix_group(members: &[usize], node_idx: usize, pods: &[Pod], state: &mut PrefixState) {
    for &pod_idx in members {
        state.assignment[pod_idx] = node_idx;
        state.residual[node_idx] = state.residual[node_idx].subtract(pods[pod_idx].requests);
        state.ledger.record(node_idx, &pods[pod_idx]);
    }
    state.used[node_idx] = true;
}

/// Place a `colocate: true` group onto the tightest node during overload device BFD.
///
/// ```ignore
/// place_colocate_overload(&members, &mut handled, &pods, &nodes, &mut state);
/// ```
pub fn place_colocate_overload(
    members: &[usize],
    handled: &mut bool,
    pods: &[Pod],
    nodes: &[Node],
    state: &mut OverloadState,
) {
    if *handled {
        return;
    }
    *handled = true;
    let total = combined_demand(pods, members);
    if let Some((node_idx, devs)) = best_overload_group_node(members, pods, nodes, total, state) {
        commit_overload_group(members, node_idx, total, devs, state);
    }
}

fn commit_overload_group(
    members: &[usize],
    node_idx: usize,
    total: ResourceVector,
    chosen_devs: Vec<u32>,
    state: &mut OverloadState,
) {
    for &pod_idx in members {
        state.assignment[pod_idx] = node_idx;
    }
    state.residual[node_idx] = state.residual[node_idx].subtract(total);
    state.free_devs[node_idx] = chosen_devs;
}

fn best_overload_group_node(
    members: &[usize],
    pods: &[Pod],
    nodes: &[Node],
    total: ResourceVector,
    state: &OverloadState,
) -> Option<(usize, Vec<u32>)> {
    nodes
        .iter()
        .enumerate()
        .filter_map(|(idx, node)| eval_overload_group_node(members, pods, node, idx, total, state))
        .min_by(|a, b| {
            a.0.cmp(&b.0)
                .then_with(|| a.1.total_cmp(&b.1))
                .then_with(|| a.2.cmp(&b.2))
        })
        .map(|(_, _, idx, devs)| (idx, devs))
}

fn eval_overload_group_node(
    members: &[usize],
    pods: &[Pod],
    node: &Node,
    node_idx: usize,
    total: ResourceVector,
    state: &OverloadState,
) -> Option<(u32, f64, usize, Vec<u32>)> {
    if !all_selectors_match(pods, members, node) || !state.residual[node_idx].fits(total) {
        return None;
    }
    let (dev_rem, trial) = try_group_devices(members, pods, &state.free_devs[node_idx])?;
    let cpu_rem = state.residual[node_idx].cpu - total.cpu;
    Some((dev_rem, cpu_rem, node_idx, trial))
}

fn try_group_devices(
    members: &[usize],
    pods: &[Pod],
    free_on_node: &[u32],
) -> Option<(u32, Vec<u32>)> {
    let mut trial = free_on_node.to_vec();
    let mut min_rem = u32::MAX;
    for &pod_idx in members {
        let (rem, chosen) = pick_tightest_devices(&pods[pod_idx], &trial)?;
        let milli = device_demand(&pods[pod_idx]).map_or(0, |s| s.milli);
        for d in chosen {
            trial[d] -= milli;
        }
        min_rem = min_rem.min(rem);
    }
    Some((if min_rem == u32::MAX { 0 } else { min_rem }, trial))
}

/// Roll back infeasible groups after overload device BFD and refill non-group Pods.
///
/// ```ignore
/// rollback_overload_if_needed(&pods, &nodes, &groups, &order, &mut assignment);
/// ```
pub fn rollback_overload_if_needed(
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    order: &[usize],
    assignment: &mut [usize],
) {
    if groups.is_empty() {
        return;
    }
    let mut packing = Packing::from_assignment(pods, nodes, assignment);
    if !rollback_infeasible_groups(&mut packing, groups) {
        return;
    }
    refill_non_group_overload(&mut packing, pods.len(), groups, order);
    assignment.copy_from_slice(&packing.into_assignment());
}

fn refill_non_group_overload(
    packing: &mut Packing,
    num_pods: usize,
    groups: &[PodGroup],
    order: &[usize],
) {
    let group_of = pod_group_index(num_pods, groups);
    for &pod_idx in order {
        if group_of[pod_idx].is_some() || packing.node_of(pod_idx) != UNPLACED {
            continue;
        }
        if let Some(node_idx) = packing.best_fit_node(pod_idx) {
            packing.place(pod_idx, node_idx);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_fixtures::{cpu_node, cpu_pod, eight_gpu_node, shared_gpu_pod};
    use std::collections::HashMap;

    #[test]
    fn group_fit_and_place_helpers_work_atomically() {
        let pods = vec![cpu_pod("a", 2.0), cpu_pod("b", 2.0)];
        let nodes = vec![cpu_node("n0", 3.0), cpu_node("n1", 4.0)];
        let mut packing = Packing::new(&pods, &nodes);
        assert_eq!(combined_demand(&pods, &[0, 1]).cpu, 4.0);
        assert!(!fits_group_packing(&packing, &[0, 1], 0));
        assert_eq!(first_fit_group_packing(&packing, &[0, 1]), Some(1));
        assert_eq!(fitting_group_nodes(&packing, &[0, 1]), vec![1]);
        place_group_packing(&mut packing, &[0, 1], 1);
        assert_eq!(packing.assignment(), &[1, 1]);
        remove_group_packing(&mut packing, &[0, 1]);
        assert_eq!(packing.assignment(), &[UNPLACED, UNPLACED]);
    }

    #[test]
    fn device_group_fit_and_fallback_respect_devices_and_selectors() {
        let pods = vec![shared_gpu_pod("a", 600), shared_gpu_pod("b", 600)];
        let mut n0 = eight_gpu_node("n0");
        n0.gpu_devices = Some(1);
        n0.allocatable.gpu = 1.0;
        let ledger = DeviceLedger::new(1);
        assert!(!devices_fit_group(&n0, 0, &ledger, &pods, &[0, 1]));

        let mut p = cpu_pod("s", 1.0);
        p.node_selector = HashMap::from([("tier".into(), "fast".into())]);
        let mut n1 = cpu_node("n1", 4.0);
        n1.labels = HashMap::from([("tier".into(), "fast".into())]);
        assert_eq!(
            fallback_group_node(&[p], &[0], &[cpu_node("n0", 4.0), n1]),
            1
        );
    }

    #[test]
    fn rollback_clears_partial_or_split_groups() {
        let pods = vec![cpu_pod("a", 1.0), cpu_pod("b", 1.0)];
        let nodes = vec![cpu_node("n0", 4.0), cpu_node("n1", 4.0)];
        let g = PodGroup {
            name: "g".into(),
            pod_indices: vec![0, 1],
            min_members: 2,
            node_selector: HashMap::new(),
            colocate: true,
        };
        let mut packing = Packing::from_assignment(&pods, &nodes, &[0, 1]);
        assert!(rollback_infeasible_groups(&mut packing, &[g]));
        assert_eq!(packing.assignment(), &[UNPLACED, UNPLACED]);
    }
}
