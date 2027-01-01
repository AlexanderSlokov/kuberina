//! Device-aware Best-Fit Decreasing (BFD) placements for `gpuDevices` clusters (X-12).
//!
//! Standard `ffd_warmstart` scans nodes in input order and ranks Pods by a weighted sum
//! where large CPU-only Pods outrank fractional-GPU Pods. On clusters with per-device
//! GPUs (`gpuDevices`), that leaves hundreds of GPUs stranded behind CPU-exhausted nodes
//! and opens small 2-GPU nodes before 8-GPU nodes.
//!
//! This module provides two deterministic Phase 1 placements when any node declares
//! `gpu_devices`, leaving non-device clusters (MSC Irina) untouched:
//! - `consolidating_device_seed`: packs 100% of Pods onto the smallest feasible prefix
//!   of high-capacity nodes (`admission == None`).
//! - `overload_device_seed`: places GPU Pods before CPU-only Pods by best device fit
//!   without reading `arrival` (`--admission free`).

use std::cmp::Ordering;

use crate::csp::can_place_pod_on_node;
use crate::gangs::{
    OverloadState, PrefixState, colocate_group_index, fallback_group_node, place_colocate_overload,
    place_colocate_prefix, rollback_overload_if_needed,
};
use crate::gpu_devices::{DeviceLedger, device_demand};
use crate::gpu_stranding::stranding_delta;
use crate::model::{Blueprint, Node, Pod, PodGroup, ResourceVector, UNPLACED};
use crate::phase1_ffd::{compute_node_loads, max_node_capacity};

/// Consolidating Phase 1 placement for clusters where a node declares `gpu_devices`.
///
/// Binary-searches the smallest prefix of capacity-ordered nodes that fits every Pod.
/// When the whole cluster cannot hold every Pod, places remaining Pods onto a fallback
/// node so the solver reports the exact capacity overflow, matching `ffd_warmstart`.
///
/// ```
/// # use kuberina_engine::device_bfd::consolidating_device_seed;
/// # use kuberina_engine::model::{GpuShare, Node, Pod, ResourceVector};
/// # use std::collections::HashMap;
/// let node = Node { name: "g1".into(), allocatable: ResourceVector::new(16.0, 64.0, 2.0),
///     labels: HashMap::new(), taints: vec![], zone: String::new(), rack: String::new(), gpu_devices: Some(2) };
/// let pod = Pod { name: "p".into(), namespace: "ns".into(), requests: ResourceVector::new(4.0, 8.0, 0.5),
///     tolerations: vec![], node_selector: HashMap::new(), affinity_targets: vec![], anti_affinity_targets: vec![],
///     affinity_indices: vec![], anti_affinity_indices: vec![], targets_resolved: false, group_name: String::new(),
///     topology_spread: None, usage: None, limits_ram: None,
///     gpu_share: Some(GpuShare { devices: 1, milli: 500 }), arrival: None };
/// assert_eq!(consolidating_device_seed(&[pod], &[node]).assignment, vec![0]);
/// ```
pub fn consolidating_device_seed(pods: &[Pod], nodes: &[Node]) -> Blueprint {
    consolidating_device_seed_with_groups(pods, nodes, &[])
}

/// Consolidating Phase 1 placement for `gpu_devices` clusters, packing `colocate: true`
/// groups atomically.
///
/// ```ignore
/// let bp = consolidating_device_seed_with_groups(&pods, &nodes, &groups);
/// ```
pub fn consolidating_device_seed_with_groups(
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
) -> Blueprint {
    if pods.is_empty() || nodes.is_empty() {
        return blueprint_from(vec![0; pods.len()], pods, nodes.len());
    }
    let node_rank = nodes_by_decreasing_capacity(nodes);
    let pod_order = pods_by_scarcity(pods, nodes);
    if let Some(assignment) = smallest_feasible_prefix(pods, nodes, groups, &node_rank, &pod_order)
    {
        return blueprint_from(assignment, pods, nodes.len());
    }
    let mut partial = try_pack_prefix(pods, nodes, groups, &node_rank, nodes.len(), &pod_order);
    assign_overflow_fallbacks(&mut partial, pods, nodes, groups, &pod_order);
    blueprint_from(partial, pods, nodes.len())
}

/// Snapshot BFD placement for `--admission free` on clusters with `gpu_devices`.
///
/// Places GPU Pods before CPU-only Pods and never reads `Pod::arrival`, so manifests
/// without `arrival` plan identically to trace workloads (plan #24, decision 18).
///
/// ```
/// # use kuberina_engine::device_bfd::overload_device_seed;
/// # use kuberina_engine::model::{GpuShare, Node, Pod, ResourceVector};
/// # use std::collections::HashMap;
/// let node = Node { name: "g1".into(), allocatable: ResourceVector::new(8.0, 32.0, 1.0),
///     labels: HashMap::new(), taints: vec![], zone: String::new(), rack: String::new(), gpu_devices: Some(1) };
/// let cpu_hog = Pod { name: "cpu".into(), namespace: "ns".into(), requests: ResourceVector::new(8.0, 16.0, 0.0),
///     tolerations: vec![], node_selector: HashMap::new(), affinity_targets: vec![], anti_affinity_targets: vec![],
///     affinity_indices: vec![], anti_affinity_indices: vec![], targets_resolved: false, group_name: String::new(),
///     topology_spread: None, usage: None, limits_ram: None, gpu_share: None, arrival: Some(0) };
/// let gpu_pod = Pod { name: "gpu".into(), requests: ResourceVector::new(4.0, 8.0, 1.0),
///     gpu_share: Some(GpuShare { devices: 1, milli: 1000 }), arrival: Some(1), ..cpu_hog.clone() };
/// assert_eq!(overload_device_seed(&[cpu_hog, gpu_pod], &[node]).assignment[1], 0);
/// ```
pub fn overload_device_seed(pods: &[Pod], nodes: &[Node]) -> Blueprint {
    overload_device_seed_with_groups(pods, nodes, &[])
}

/// Snapshot BFD placement for `--admission free` on `gpu_devices` clusters, packing
/// `colocate: true` groups atomically and rolling back infeasible groups.
///
/// ```ignore
/// let bp = overload_device_seed_with_groups(&pods, &nodes, &groups);
/// ```
pub fn overload_device_seed_with_groups(
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
) -> Blueprint {
    let mut state = OverloadState::new(pods.len(), nodes);
    let colocate_of = colocate_group_index(pods.len(), groups);
    let mut handled = vec![false; groups.len()];
    let order = pods_for_overload(pods);
    for &pod_idx in &order {
        if let Some(g_idx) = colocate_of[pod_idx] {
            place_colocate_overload(
                &groups[g_idx].pod_indices,
                &mut handled[g_idx],
                pods,
                nodes,
                &mut state,
            );
            continue;
        }
        place_single_overload(pod_idx, pods, nodes, &mut state);
    }
    rollback_overload_if_needed(pods, nodes, groups, &order, &mut state.assignment);
    blueprint_from(state.assignment, pods, nodes.len())
}

fn place_single_overload(pod_idx: usize, pods: &[Pod], nodes: &[Node], state: &mut OverloadState) {
    let pod = &pods[pod_idx];
    let Some((node_idx, chosen)) =
        best_overload_node(pod, nodes, &state.residual, &state.free_devs)
    else {
        return;
    };
    state.assignment[pod_idx] = node_idx;
    state.residual[node_idx] = state.residual[node_idx].subtract(pod.requests);
    let milli = device_demand(pod).map_or(0, |s| s.milli);
    for dev_idx in chosen {
        state.free_devs[node_idx][dev_idx] -= milli;
    }
}

fn blueprint_from(assignment: Vec<usize>, pods: &[Pod], num_nodes: usize) -> Blueprint {
    let node_load = compute_node_loads(&assignment, pods, num_nodes);
    Blueprint {
        assignment,
        fitness: 0.0,
        node_load,
        scorecard: Default::default(),
    }
}

/// Binary-search the smallest node prefix `1..=nodes.len()` that places all Pods.
fn smallest_feasible_prefix(
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    node_rank: &[usize],
    pod_order: &[usize],
) -> Option<Vec<usize>> {
    let full = try_pack_prefix(pods, nodes, groups, node_rank, nodes.len(), pod_order);
    if full.contains(&UNPLACED) {
        return None;
    }
    let (mut low, mut high) = (1_usize, nodes.len());
    let mut best = full;
    while low < high {
        let mid = low + (high - low) / 2;
        let candidate = try_pack_prefix(pods, nodes, groups, node_rank, mid, pod_order);
        if !candidate.contains(&UNPLACED) {
            best = candidate;
            high = mid;
        } else {
            low = mid + 1;
        }
    }
    Some(best)
}

struct PrefixContext<'a> {
    pods: &'a [Pod],
    nodes: &'a [Node],
    groups: &'a [PodGroup],
    allowed: &'a [usize],
    scale: ResourceVector,
    colocate_of: &'a [Option<usize>],
}

/// Try packing `pod_order` onto the first `prefix_len` nodes of `node_rank`.
fn try_pack_prefix(
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    node_rank: &[usize],
    prefix_len: usize,
    pod_order: &[usize],
) -> Vec<usize> {
    let colocate_of = colocate_group_index(pods.len(), groups);
    let ctx = PrefixContext {
        pods,
        nodes,
        groups,
        allowed: &node_rank[..prefix_len],
        scale: max_node_capacity(nodes),
        colocate_of: &colocate_of,
    };
    run_prefix_order(&ctx, pod_order)
}

fn run_prefix_order(ctx: &PrefixContext<'_>, pod_order: &[usize]) -> Vec<usize> {
    let mut state = PrefixState::new(ctx.pods.len(), ctx.nodes);
    let mut handled = vec![false; ctx.groups.len()];
    for &pod_idx in pod_order {
        place_prefix_step(pod_idx, ctx, &mut handled, &mut state);
    }
    state.assignment
}

fn place_prefix_step(
    pod_idx: usize,
    ctx: &PrefixContext<'_>,
    handled: &mut [bool],
    state: &mut PrefixState,
) {
    let Some(g_idx) = ctx.colocate_of[pod_idx] else {
        place_single_prefix(pod_idx, ctx, state);
        return;
    };
    place_colocate_prefix(
        &ctx.groups[g_idx].pod_indices,
        &mut handled[g_idx],
        ctx.pods,
        ctx.nodes,
        ctx.allowed,
        ctx.scale,
        state,
    );
}

fn place_single_prefix(pod_idx: usize, ctx: &PrefixContext<'_>, state: &mut PrefixState) {
    let chosen = best_aligned_node(
        &ctx.pods[pod_idx],
        ctx.nodes,
        ctx.allowed,
        &state.residual,
        &state.ledger,
        &state.used,
        ctx.scale,
    );
    let Some(node_idx) = chosen else {
        return;
    };
    state.assignment[pod_idx] = node_idx;
    state.residual[node_idx] = state.residual[node_idx].subtract(ctx.pods[pod_idx].requests);
    state.ledger.record(node_idx, &ctx.pods[pod_idx]);
    state.used[node_idx] = true;
}

/// Pick the allowed node with highest Tetris dot-product alignment minus device stranding.
fn best_aligned_node(
    pod: &Pod,
    nodes: &[Node],
    allowed: &[usize],
    residual: &[ResourceVector],
    ledger: &DeviceLedger,
    used: &[bool],
    scale: ResourceVector,
) -> Option<usize> {
    let mut best_node = None;
    let mut best_score = f64::NEG_INFINITY;
    for &node_idx in allowed {
        if !can_place_pod_on_node(pod, &nodes[node_idx]) || !residual[node_idx].fits(pod.requests) {
            continue;
        }
        // WHY upper-bound filter before `admits`: `admits` sorts device shares; skipping
        // nodes whose best possible alignment cannot beat `best_score` avoids 95% of decodes.
        let base = alignment_score(pod.requests, residual[node_idx], used[node_idx], scale);
        if base + 0.5 <= best_score || !ledger.admits(&nodes[node_idx], node_idx, pod) {
            continue;
        }
        let strand = stranding_delta(ledger, &nodes[node_idx], node_idx, pod) as f64 / 1000.0;
        let score = base - 0.5 * strand;
        if score > best_score {
            best_score = score;
            best_node = Some(node_idx);
        }
    }
    best_node
}

pub(crate) fn alignment_score(
    req: ResourceVector,
    rem: ResourceVector,
    active: bool,
    scale: ResourceVector,
) -> f64 {
    let dot = share(req.cpu, scale.cpu) * share(rem.cpu, scale.cpu)
        + share(req.ram, scale.ram) * share(rem.ram, scale.ram)
        + share(req.gpu, scale.gpu) * share(rem.gpu, scale.gpu);
    if active { dot + 0.05 } else { dot }
}

fn assign_overflow_fallbacks(
    assignment: &mut [usize],
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    pod_order: &[usize],
) {
    let colocate_of = colocate_group_index(pods.len(), groups);
    for &pod_idx in pod_order {
        if assignment[pod_idx] != UNPLACED {
            continue;
        }
        if let Some(g_idx) = colocate_of[pod_idx] {
            let members = &groups[g_idx].pod_indices;
            let fallback = fallback_group_node(pods, members, nodes);
            members.iter().for_each(|&m| assignment[m] = fallback);
            continue;
        }
        let fallback = (0..nodes.len())
            .find(|&n| can_place_pod_on_node(&pods[pod_idx], &nodes[n]))
            .unwrap_or(0);
        assignment[pod_idx] = fallback;
    }
}

/// Nodes ordered largest GPU first, then CPU, then RAM, so consolidation opens big bins first.
fn nodes_by_decreasing_capacity(nodes: &[Node]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..nodes.len()).collect();
    order.sort_by(|&a, &b| {
        let (na, nb) = (&nodes[a].allocatable, &nodes[b].allocatable);
        nb.gpu
            .total_cmp(&na.gpu)
            .then_with(|| nb.cpu.total_cmp(&na.cpu))
            .then_with(|| nb.ram.total_cmp(&na.ram))
            .then_with(|| a.cmp(&b))
    });
    order
}

/// Multi-GPU Pods first, then descending multi-resource scarcity `(cpu + ram + 2*gpu)`.
fn pods_by_scarcity(pods: &[Pod], nodes: &[Node]) -> Vec<usize> {
    let scale = max_node_capacity(nodes);
    let mut order: Vec<usize> = (0..pods.len()).collect();
    order.sort_by(|&a, &b| compare_scarcity(&pods[a], &pods[b], scale).then_with(|| a.cmp(&b)));
    order
}

fn compare_scarcity(a: &Pod, b: &Pod, scale: ResourceVector) -> Ordering {
    let (da, db) = (multi_device_count(a), multi_device_count(b));
    if da != db {
        return db.cmp(&da);
    }
    scarcity_score(b.requests, scale).total_cmp(&scarcity_score(a.requests, scale))
}

fn multi_device_count(pod: &Pod) -> u32 {
    let count = device_demand(pod).map_or(0, |s| s.devices);
    if count > 1 { count } else { 0 }
}

fn scarcity_score(req: ResourceVector, scale: ResourceVector) -> f64 {
    share(req.cpu, scale.cpu) + share(req.ram, scale.ram) + 2.0 * share(req.gpu, scale.gpu)
}

/// GPU Pods before CPU-only Pods; within GPU Pods, largest GPU and lowest CPU-per-GPU first.
fn pods_for_overload(pods: &[Pod]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..pods.len()).collect();
    order.sort_by(|&a, &b| compare_overload_priority(&pods[a], &pods[b]).then_with(|| a.cmp(&b)));
    order
}

fn compare_overload_priority(a: &Pod, b: &Pod) -> Ordering {
    let (ga, gb) = (a.requests.gpu > 0.0, b.requests.gpu > 0.0);
    if ga != gb {
        return gb.cmp(&ga);
    }
    if ga {
        let (ma, mb) = (
            device_demand(a).map_or(0, |s| s.milli),
            device_demand(b).map_or(0, |s| s.milli),
        );
        return b
            .requests
            .gpu
            .total_cmp(&a.requests.gpu)
            .then_with(|| mb.cmp(&ma))
            .then_with(|| a.requests.cpu.total_cmp(&b.requests.cpu))
            .then_with(|| a.requests.ram.total_cmp(&b.requests.ram));
    }
    b.requests
        .cpu
        .total_cmp(&a.requests.cpu)
        .then_with(|| b.requests.ram.total_cmp(&a.requests.ram))
}

/// Choose the fitting node with tightest post-placement device room, then tightest CPU.
///
/// WHY tightest CPU (not GPU count): 2-GPU nodes carry 32–52 CPU per GPU while 8-GPU
/// nodes carry 12 CPU per GPU. Tightest-CPU packs low-CPU 1-GPU Pods onto 8-GPU nodes
/// and preserves high-CPU-per-GPU 2-GPU nodes for shared fractional-GPU Pods.
fn best_overload_node(
    pod: &Pod,
    nodes: &[Node],
    residual: &[ResourceVector],
    free_devs: &[Vec<u32>],
) -> Option<(usize, Vec<usize>)> {
    let mut best: Option<(u32, f64, usize, Vec<usize>)> = None;
    for (node_idx, node) in nodes.iter().enumerate() {
        if !can_place_pod_on_node(pod, node) || !residual[node_idx].fits(pod.requests) {
            continue;
        }
        let Some((dev_rem, chosen)) = pick_tightest_devices(pod, &free_devs[node_idx]) else {
            continue;
        };
        let cpu_rem = residual[node_idx].cpu - pod.requests.cpu;
        if is_tighter_overload(dev_rem, cpu_rem, node_idx, &best) {
            best = Some((dev_rem, cpu_rem, node_idx, chosen));
        }
    }
    best.map(|(_, _, node_idx, chosen)| (node_idx, chosen))
}

fn is_tighter_overload(
    dev_rem: u32,
    cpu_rem: f64,
    node_idx: usize,
    current: &Option<(u32, f64, usize, Vec<usize>)>,
) -> bool {
    let Some(&(b_dev, b_cpu, b_idx, _)) = current.as_ref() else {
        return true;
    };
    dev_rem
        .cmp(&b_dev)
        .then_with(|| cpu_rem.total_cmp(&b_cpu))
        .then_with(|| node_idx.cmp(&b_idx))
        .is_lt()
}

pub(crate) fn pick_tightest_devices(pod: &Pod, free_on_node: &[u32]) -> Option<(u32, Vec<usize>)> {
    let (Some(share), false) = (device_demand(pod), free_on_node.is_empty()) else {
        return Some((0, Vec::new()));
    };
    let mut candidates: Vec<usize> = (0..free_on_node.len())
        .filter(|&d| free_on_node[d] >= share.milli)
        .collect();
    if candidates.len() < share.devices as usize {
        return None;
    }
    candidates.sort_by_key(|&d| (free_on_node[d], d));
    candidates.truncate(share.devices as usize);
    let dev_rem = free_on_node[candidates[0]] - share.milli;
    Some((dev_rem, candidates))
}

fn share(value: f64, max_cap: f64) -> f64 {
    if max_cap <= 0.0 || !max_cap.is_finite() {
        return 0.0;
    }
    value / max_cap
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_fixtures::{cpu_pod, eight_gpu_node, shared_gpu_pod};

    #[test]
    fn consolidation_packs_onto_one_eight_gpu_node_instead_of_spreading() {
        let nodes = [eight_gpu_node("a"), eight_gpu_node("b")];
        let pods = [shared_gpu_pod("p1", 600), shared_gpu_pod("p2", 400)];
        let bp = consolidating_device_seed(&pods, &nodes);
        assert_eq!(bp.assignment[0], bp.assignment[1]);
    }

    #[test]
    fn overload_seed_places_gpu_pods_before_cpu_hogs_regardless_of_arrival() {
        let mut hog = cpu_pod("hog", 64.0);
        hog.arrival = Some(0);
        let mut gpu = shared_gpu_pod("gpu", 1000);
        gpu.requests.cpu = 4.0;
        gpu.arrival = Some(1);
        let nodes = [eight_gpu_node("a")];
        let with_arrival = overload_device_seed(&[hog.clone(), gpu.clone()], &nodes);
        hog.arrival = None;
        gpu.arrival = None;
        let without_arrival = overload_device_seed(&[hog, gpu], &nodes);
        assert_eq!(with_arrival.assignment, without_arrival.assignment);
        assert_eq!(with_arrival.assignment, vec![UNPLACED, 0]);
    }
}
