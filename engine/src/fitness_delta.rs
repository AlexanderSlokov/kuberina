//! Incremental delta fitness evaluation across pod moves (backlog S-1).
//!
//! Maintains per-node, affinity, and spread state so moving or swapping pods updates
//! only the affected objective terms without rescanning the full cluster.

use crate::csp::{can_place_pod_on_node, compute_selector_violations};
use crate::fitness::{
    breach_surcharge, compute_utilization_variance, gang_penalty_raw, node_waste,
};
use crate::fitness_index::{
    FitnessIndex, combine_fitness, is_entry_violated, same_placed, scorecard_from_hard,
    sum_overflow, unplaced_cost,
};
use crate::gangs::has_admission;
use crate::gpu_devices::{decode_devices, device_demand};
use crate::gpu_stranding::stranded_milli;
use crate::model::{
    Blueprint, FitnessWeights, GpuShare, Node, Pod, PodGroup, ResourceVector, Scorecard, UNPLACED,
    placements,
};
use crate::phase1_ffd::compute_node_loads;
use crate::spread::{domain_of, skew_excess};

#[derive(Debug, Clone, Copy)]
struct NodeSlot {
    count: usize,
    frag: f64,
    over: f64,
}

#[derive(Debug, Clone)]
struct SpreadSlot {
    counts: Vec<usize>,
    penalty: usize,
}

/// Incremental fitness evaluator updating only affected terms across pod moves.
///
/// ```ignore
/// let mut delta = DeltaEvaluator::new(&index, &seed, &pods, &nodes, &groups, &weights);
/// delta.move_pod(0, 1);
/// let (fitness, sc) = delta.fitness();
/// ```
pub struct DeltaEvaluator<'a> {
    index: &'a FitnessIndex,
    pods: &'a [Pod],
    nodes: &'a [Node],
    groups: &'a [PodGroup],
    weights: &'a FitnessWeights,
    assignment: Vec<usize>,
    node_load: Vec<ResourceVector>,
    slots: Vec<NodeSlot>,
    active_nodes: usize,
    total_frag: f64,
    total_overflow: f64,
    selector_violations: usize,
    entry_violated: Vec<bool>,
    anti_violated: Vec<bool>,
    affinity_violations: usize,
    spread_slots: Vec<SpreadSlot>,
    total_spread_penalty: usize,
    unplaced_penalty: f64,
    gang_penalty_val: f64,
}

impl<'a> DeltaEvaluator<'a> {
    /// Initialize incremental state from an existing blueprint.
    ///
    /// ```ignore
    /// let delta = DeltaEvaluator::new(&index, &seed, &pods, &nodes, &groups, &weights);
    /// ```
    pub fn new(
        index: &'a FitnessIndex,
        bp: &Blueprint,
        pods: &'a [Pod],
        nodes: &'a [Node],
        groups: &'a [PodGroup],
        weights: &'a FitnessWeights,
    ) -> Self {
        let assignment = bp.assignment.clone();
        let node_load = if bp.node_load.len() == nodes.len() {
            bp.node_load.clone()
        } else {
            compute_node_loads(&assignment, pods, nodes.len())
        };
        let (slots, active_nodes) =
            init_slots(&assignment, &node_load, pods, nodes, index.has_gpu_devices);
        let (entry_violated, anti_violated, affinity_violations) =
            init_affinity(index, &assignment);
        let (spread_slots, total_spread_penalty) = init_spread(index, &assignment);
        Self {
            index,
            pods,
            nodes,
            groups,
            weights,
            selector_violations: compute_selector_violations(&assignment, pods, nodes),
            unplaced_penalty: unplaced_cost(&assignment, pods, weights),
            gang_penalty_val: gang_penalty_raw(
                &assignment,
                &node_load,
                pods,
                nodes,
                groups,
                has_admission(weights),
            ),
            total_frag: slots.iter().map(|s| s.frag).sum(),
            total_overflow: slots.iter().map(|s| s.over).sum(),
            assignment,
            node_load,
            slots,
            active_nodes,
            entry_violated,
            anti_violated,
            affinity_violations,
            spread_slots,
            total_spread_penalty,
        }
    }

    /// Move `pod_idx` to `new_node` (or `UNPLACED`) and update affected fitness terms.
    ///
    /// ```ignore
    /// delta.move_pod(0, 1);
    /// ```
    pub fn move_pod(&mut self, pod_idx: usize, new_node: usize) {
        let old_node = self.assignment[pod_idx];
        if old_node == new_node {
            return;
        }
        self.assignment[pod_idx] = new_node;
        self.leave_node(pod_idx, old_node);
        self.enter_node(pod_idx, new_node);
        self.update_selector_unplaced(pod_idx, old_node, new_node);
        self.update_affinity_on_move(pod_idx);
        self.update_spread_on_move(pod_idx, old_node, new_node);
        if !self.groups.is_empty() {
            self.gang_penalty_val = gang_penalty_raw(
                &self.assignment,
                &self.node_load,
                self.pods,
                self.nodes,
                self.groups,
                has_admission(self.weights),
            );
        }
    }

    /// Swap the node assignments of `pod_a` and `pod_b`.
    ///
    /// ```ignore
    /// delta.swap_pods(0, 1);
    /// ```
    pub fn swap_pods(&mut self, pod_a: usize, pod_b: usize) {
        let (na, nb) = (self.assignment[pod_a], self.assignment[pod_b]);
        if na == nb {
            return;
        }
        self.move_pod(pod_a, nb);
        self.move_pod(pod_b, na);
    }

    /// Return the current fitness scalar and full scorecard.
    ///
    /// ```ignore
    /// let (fitness, sc) = delta.fitness();
    /// ```
    pub fn fitness(&self) -> (f64, Scorecard) {
        let mut sc = scorecard_from_hard(
            self.total_overflow,
            self.selector_violations,
            self.gang_penalty_val,
        );
        let penalty = sc.capacity_penalty
            + sc.selector_penalty
            + sc.gang_penalty
            + breach_surcharge(&sc, self.weights);
        sc.active_nodes = self.active_nodes as f64;
        sc.fragmentation = self.total_frag;
        sc.affinity_violations = self.affinity_violations as f64;
        sc.utilization_variance = compute_utilization_variance(&self.node_load, self.nodes);
        sc.topology_spread_penalty = self.total_spread_penalty as f64;
        sc.unplaced_penalty = self.unplaced_penalty;
        (combine_fitness(penalty, &sc, self.weights), sc)
    }

    /// Current pod assignment slice.
    pub fn assignment(&self) -> &[usize] {
        &self.assignment
    }

    /// Current per-node resource load slice.
    pub fn node_load(&self) -> &[ResourceVector] {
        &self.node_load
    }

    fn leave_node(&mut self, pod_idx: usize, old_node: usize) {
        if old_node == UNPLACED {
            return;
        }
        self.slots[old_node].count -= 1;
        if self.slots[old_node].count == 0 {
            self.active_nodes -= 1;
            self.node_load[old_node] = ResourceVector::zero();
        } else {
            self.node_load[old_node] =
                self.node_load[old_node].subtract(self.pods[pod_idx].requests);
        }
        self.refresh_slot(old_node);
    }

    fn enter_node(&mut self, pod_idx: usize, new_node: usize) {
        if new_node == UNPLACED {
            return;
        }
        if self.slots[new_node].count == 0 {
            self.active_nodes += 1;
        }
        self.slots[new_node].count += 1;
        self.node_load[new_node] = self.node_load[new_node] + self.pods[pod_idx].requests;
        self.refresh_slot(new_node);
    }

    fn refresh_slot(&mut self, node_idx: usize) {
        let (strand, dev) = node_device_stats(
            node_idx,
            &self.assignment,
            self.pods,
            &self.nodes[node_idx],
            self.index.has_gpu_devices,
        );
        let (load, cap) = (&self.node_load[node_idx], &self.nodes[node_idx].allocatable);
        let new_frag = if load.is_zero() {
            strand
        } else {
            node_waste(load, cap) + strand
        };
        let new_over = sum_overflow(load, cap, dev);
        self.total_frag += new_frag - self.slots[node_idx].frag;
        self.total_overflow += new_over - self.slots[node_idx].over;
        self.slots[node_idx].frag = new_frag;
        self.slots[node_idx].over = new_over;
    }

    fn update_selector_unplaced(&mut self, pod_idx: usize, old_node: usize, new_node: usize) {
        let pod = &self.pods[pod_idx];
        if old_node != UNPLACED && !can_place_pod_on_node(pod, &self.nodes[old_node]) {
            self.selector_violations -= 1;
        }
        if new_node != UNPLACED && !can_place_pod_on_node(pod, &self.nodes[new_node]) {
            self.selector_violations += 1;
        }
        let delta =
            self.weights.unplaced.per_pod + self.weights.unplaced.per_gpu * pod.requests.gpu;
        if old_node == UNPLACED && new_node != UNPLACED {
            self.unplaced_penalty -= delta;
        } else if old_node != UNPLACED && new_node == UNPLACED {
            self.unplaced_penalty += delta;
        }
    }

    fn update_affinity_on_move(&mut self, pod_idx: usize) {
        for &eid in &self.index.pod_entries[pod_idx] {
            let now = is_entry_violated(&self.index.affinity_entries[eid], &self.assignment);
            if now != self.entry_violated[eid] {
                self.entry_violated[eid] = now;
                self.affinity_violations =
                    self.affinity_violations + usize::from(now) - usize::from(!now);
            }
        }
        for &pid in &self.index.pod_pairs[pod_idx] {
            let (a, b) = self.index.anti_pairs[pid];
            let now = same_placed(&self.assignment, a, b);
            if now != self.anti_violated[pid] {
                self.anti_violated[pid] = now;
                self.affinity_violations =
                    self.affinity_violations + usize::from(now) - usize::from(!now);
            }
        }
    }

    fn update_spread_on_move(&mut self, pod_idx: usize, old_node: usize, new_node: usize) {
        for &g_idx in &self.index.pod_spreads[pod_idx] {
            let group = &self.index.spread_groups[g_idx];
            let table = &self.index.domain_tables[group.key_idx];
            let (old_d, new_d) = (domain_of(old_node, table), domain_of(new_node, table));
            if old_d == new_d {
                continue;
            }
            let slot = &mut self.spread_slots[g_idx];
            if old_d != usize::MAX {
                slot.counts[old_d] -= 1;
            }
            if new_d != usize::MAX {
                slot.counts[new_d] += 1;
            }
            let new_pen = skew_excess(&slot.counts, group.max_skew) as usize;
            self.total_spread_penalty = self.total_spread_penalty + new_pen - slot.penalty;
            slot.penalty = new_pen;
        }
    }
}

fn node_device_stats(
    node_idx: usize,
    assignment: &[usize],
    pods: &[Pod],
    node: &Node,
    has_gpu: bool,
) -> (f64, f64) {
    if !has_gpu || node.gpu_devices.is_none() {
        return (0.0, 0.0);
    }
    let demands: Vec<GpuShare> = placements(assignment)
        .filter(|&(_, n)| n == node_idx)
        .filter_map(|(p, _)| device_demand(&pods[p]))
        .collect();
    let d = decode_devices(node.gpu_devices.unwrap_or(0), &demands);
    (
        stranded_milli(&d.free) as f64 / 1000.0,
        d.unplaced_milli as f64 / 1000.0,
    )
}

fn init_slots(
    assignment: &[usize],
    loads: &[ResourceVector],
    pods: &[Pod],
    nodes: &[Node],
    has_gpu: bool,
) -> (Vec<NodeSlot>, usize) {
    let (mut counts, mut active) = (vec![0_usize; nodes.len()], 0_usize);
    for (_, n) in placements(assignment) {
        if counts[n] == 0 {
            active += 1;
        }
        counts[n] += 1;
    }
    let slots = (0..nodes.len())
        .map(|j| {
            let (strand, dev) = node_device_stats(j, assignment, pods, &nodes[j], has_gpu);
            let cap = &nodes[j].allocatable;
            let frag = if loads[j].is_zero() {
                strand
            } else {
                node_waste(&loads[j], cap) + strand
            };
            NodeSlot {
                count: counts[j],
                frag,
                over: sum_overflow(&loads[j], cap, dev),
            }
        })
        .collect();
    (slots, active)
}

fn init_affinity(index: &FitnessIndex, a: &[usize]) -> (Vec<bool>, Vec<bool>, usize) {
    let e: Vec<bool> = index
        .affinity_entries
        .iter()
        .map(|x| is_entry_violated(x, a))
        .collect();
    let p: Vec<bool> = index
        .anti_pairs
        .iter()
        .map(|&(x, y)| same_placed(a, x, y))
        .collect();
    let total = e.iter().filter(|&&v| v).count() + p.iter().filter(|&&v| v).count();
    (e, p, total)
}

fn init_spread(index: &FitnessIndex, assignment: &[usize]) -> (Vec<SpreadSlot>, usize) {
    let mut total = 0_usize;
    let slots = index
        .spread_groups
        .iter()
        .map(|g| {
            let table = &index.domain_tables[g.key_idx];
            let mut counts = vec![0_usize; table.num_domains];
            for &p in &g.members {
                let d = domain_of(assignment[p], table);
                if d != usize::MAX {
                    counts[d] += 1;
                }
            }
            let penalty = skew_excess(&counts, g.max_skew) as usize;
            total += penalty;
            SpreadSlot { counts, penalty }
        })
        .collect();
    (slots, total)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fitness::compute_fitness;
    use crate::model::TopologySpread;
    use crate::target_resolution::resolve_affinity_targets;
    use crate::test_fixtures::{cpu_node, cpu_pod, eight_gpu_node, sixty_percent_then_half};
    use crate::unplaced_term::derive_unplaced_weights;
    use rand::{Rng, SeedableRng, rngs::StdRng};
    use std::collections::HashMap;

    fn assert_match(got: &(f64, Scorecard), want: &(f64, Scorecard), ctx: &str) {
        let (a, b) = (&got.1, &want.1);
        let ok = (got.0 - want.0).abs() < 1e-9
            && (a.capacity_penalty - b.capacity_penalty).abs() < 1e-9
            && (a.selector_penalty - b.selector_penalty).abs() < 1e-9
            && (a.gang_penalty - b.gang_penalty).abs() < 1e-9
            && (a.active_nodes - b.active_nodes).abs() < 1e-9
            && (a.fragmentation - b.fragmentation).abs() < 1e-9
            && (a.affinity_violations - b.affinity_violations).abs() < 1e-9
            && (a.utilization_variance - b.utilization_variance).abs() < 1e-9
            && (a.topology_spread_penalty - b.topology_spread_penalty).abs() < 1e-9
            && (a.unplaced_penalty - b.unplaced_penalty).abs() < 1e-9;
        assert!(ok, "{ctx}: {got:?} != {want:?}");
    }

    fn bp_of(assignment: Vec<usize>, pods: &[Pod], n: usize) -> Blueprint {
        let node_load = compute_node_loads(&assignment, pods, n);
        Blueprint {
            assignment,
            fitness: 0.0,
            node_load,
            scorecard: Default::default(),
        }
    }

    #[test]
    fn delta_matches_full_across_random_moves_swaps_and_unplaced() {
        let ts = Some(TopologySpread {
            max_skew: 1,
            topology_key: "zone".into(),
        });
        let mut pods: Vec<Pod> = (0..3)
            .map(|i| cpu_pod(&format!("w-{i}"), 2.0 + i as f64))
            .collect();
        pods.iter_mut().for_each(|p| p.topology_spread = ts.clone());
        pods.push(cpu_pod("db-0", 3.0));
        pods[0].affinity_targets = vec![vec!["ns/db-0".into()]];
        pods[1].anti_affinity_targets = vec!["ns/w-0".into()];
        pods[3].node_selector = HashMap::from([("disk".into(), "ssd".into())]);
        let decls = HashMap::from([("ns/w".into(), vec![0, 1, 2]), ("ns/db".into(), vec![3])]);
        resolve_affinity_targets(&mut pods, &decls).unwrap();
        let mut nodes: Vec<Node> = (0..3).map(|i| cpu_node(&format!("n{i}"), 8.0)).collect();
        (nodes[0].zone, nodes[1].zone, nodes[2].zone) = ("z0".into(), "z1".into(), "z1".into());
        nodes[0].labels.insert("disk".into(), "ssd".into());
        let groups = vec![PodGroup {
            name: "g".into(),
            pod_indices: vec![0, 1],
            min_members: 2,
            node_selector: HashMap::new(),
            colocate: false,
        }];
        let mut w = FitnessWeights::default();
        w.unplaced = derive_unplaced_weights(&pods, &nodes, &w);
        let index = FitnessIndex::new(&pods, &nodes, &groups);
        let seed = Blueprint {
            assignment: vec![0, 1, 2, 0],
            fitness: 0.0,
            node_load: vec![],
            scorecard: Default::default(),
        };
        let mut delta = DeltaEvaluator::new(&index, &seed, &pods, &nodes, &groups, &w);
        let mut rng = StdRng::seed_from_u64(123);
        for step in 0..80 {
            if step % 3 == 0 {
                delta.swap_pods(rng.random_range(0..4), rng.random_range(0..4));
            } else {
                let n = if rng.random_bool(0.2) {
                    UNPLACED
                } else {
                    rng.random_range(0..3)
                };
                delta.move_pod(rng.random_range(0..4), n);
            }
            let bp = bp_of(delta.assignment().to_vec(), &pods, 3);
            assert_match(
                &delta.fitness(),
                &compute_fitness(&bp, &pods, &nodes, &groups, &w),
                &format!("step {step}"),
            );
        }
    }

    #[test]
    fn delta_handles_gpu_devices_and_node_load_slice() {
        let pods = sixty_percent_then_half();
        let nodes = vec![eight_gpu_node("g0"), eight_gpu_node("g1")];
        let index = FitnessIndex::new(&pods, &nodes, &[]);
        let w = FitnessWeights::default();
        let mut delta =
            DeltaEvaluator::new(&index, &bp_of(vec![0; 9], &pods, 2), &pods, &nodes, &[], &w);
        delta.move_pod(8, 1);
        delta.move_pod(1, 1);
        let after = bp_of(delta.assignment().to_vec(), &pods, 2);
        assert_match(
            &delta.fitness(),
            &compute_fitness(&after, &pods, &nodes, &[], &w),
            "gpu",
        );
        assert!((delta.node_load()[1].gpu - after.node_load[1].gpu).abs() < 1e-9);
    }
}
