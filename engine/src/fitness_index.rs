//! Indexed fitness evaluation for fast repeated scoring (backlog S-1).
//!
//! Pre-resolves affinity entries, anti-affinity pairs, spread groups, and node domain
//! tables to integer indices. Re-exports `DeltaEvaluator` from `fitness_delta`.

use std::collections::HashMap;

use crate::csp::compute_selector_violations;
use crate::fitness::{
    breach_surcharge, compute_fragmentation, compute_utilization_variance, count_active_nodes,
    gang_penalty_raw,
};
use crate::gangs::has_admission;
use crate::gpu_devices::device_overflow_per_node;
use crate::gpu_stranding::stranded_gpu;
use crate::model::{
    Blueprint, FitnessWeights, Node, Pod, PodGroup, ResourceVector, Scorecard, UNPLACED,
};
use crate::phase1_ffd::compute_node_loads;
use crate::spread::{DomainTable, SpreadGroup, build_spread_index, score_spread_groups};
use crate::unplaced_term::compute_unplaced_penalty;

pub use crate::fitness_delta::DeltaEvaluator;

#[derive(Debug, Clone)]
pub(crate) struct AffinityEntry {
    pub(crate) owner: usize,
    pub(crate) targets: Vec<usize>,
}

struct PodBackrefs {
    entries: Vec<Vec<usize>>,
    pairs: Vec<Vec<usize>>,
    spreads: Vec<Vec<usize>>,
}

/// Precomputed integer indices for fast repeated fitness evaluation.
///
/// ```ignore
/// let index = FitnessIndex::new(&pods, &nodes, &groups);
/// let (fitness, sc) = index.evaluate(&bp, &pods, &nodes, &groups, &weights);
/// ```
#[derive(Debug, Clone)]
pub struct FitnessIndex {
    pub(crate) affinity_entries: Vec<AffinityEntry>,
    pub(crate) anti_pairs: Vec<(usize, usize)>,
    pub(crate) pod_entries: Vec<Vec<usize>>,
    pub(crate) pod_pairs: Vec<Vec<usize>>,
    pub(crate) domain_tables: Vec<DomainTable>,
    pub(crate) spread_groups: Vec<SpreadGroup>,
    pub(crate) pod_spreads: Vec<Vec<usize>>,
    pub(crate) has_gpu_devices: bool,
}

impl FitnessIndex {
    /// Build integer lookup tables once; falls back to string matching if unresolved.
    ///
    /// ```ignore
    /// let index = FitnessIndex::new(&pods, &nodes, &groups);
    /// ```
    pub fn new(pods: &[Pod], nodes: &[Node], _groups: &[PodGroup]) -> Self {
        let (affinity_entries, anti_pairs) = build_affinity_tables(pods);
        let (domain_tables, spread_groups) = build_spread_index(pods, nodes);
        let backrefs =
            build_pod_backrefs(pods.len(), &affinity_entries, &anti_pairs, &spread_groups);
        Self {
            affinity_entries,
            anti_pairs,
            pod_entries: backrefs.entries,
            pod_pairs: backrefs.pairs,
            domain_tables,
            spread_groups,
            pod_spreads: backrefs.spreads,
            has_gpu_devices: nodes.iter().any(|n| n.gpu_devices.is_some()),
        }
    }

    /// Evaluate full fitness and scorecard using precomputed indices without hash lookups.
    ///
    /// ```ignore
    /// let (fitness, sc) = index.evaluate(&bp, &pods, &nodes, &groups, &weights);
    /// ```
    pub fn evaluate(
        &self,
        bp: &Blueprint,
        pods: &[Pod],
        nodes: &[Node],
        groups: &[PodGroup],
        weights: &FitnessWeights,
    ) -> (f64, Scorecard) {
        let owned;
        let loads = if bp.node_load.len() == nodes.len() {
            &bp.node_load
        } else {
            owned = compute_node_loads(&bp.assignment, pods, nodes.len());
            &owned
        };
        let mut sc = self.hard_scorecard(
            &bp.assignment,
            loads,
            pods,
            nodes,
            groups,
            has_admission(weights),
        );
        let pen = sc.capacity_penalty
            + sc.selector_penalty
            + sc.gang_penalty
            + breach_surcharge(&sc, weights);
        self.fill_soft_terms(&bp.assignment, loads, pods, nodes, weights, &mut sc);
        (combine_fitness(pen, &sc, weights), sc)
    }

    /// Count unmet affinity entries and colocated anti-affinity pairs via integer lookups.
    ///
    /// ```ignore
    /// let violations = index.affinity_violations(&bp.assignment);
    /// ```
    pub fn affinity_violations(&self, assignment: &[usize]) -> usize {
        let unmet = self
            .affinity_entries
            .iter()
            .filter(|e| is_entry_violated(e, assignment))
            .count();
        let anti = self
            .anti_pairs
            .iter()
            .filter(|&&(a, b)| same_placed(assignment, a, b))
            .count();
        unmet + anti
    }

    /// Compute topology spread penalty across all pre-indexed spread groups.
    ///
    /// ```ignore
    /// let penalty = index.topology_spread_penalty(&bp.assignment);
    /// ```
    pub fn topology_spread_penalty(&self, assignment: &[usize]) -> f64 {
        score_spread_groups(&self.spread_groups, &self.domain_tables, assignment)
    }

    fn hard_scorecard(
        &self,
        assignment: &[usize],
        loads: &[ResourceVector],
        pods: &[Pod],
        nodes: &[Node],
        groups: &[PodGroup],
        free_admission: bool,
    ) -> Scorecard {
        let over = overflow_from_loads(loads, assignment, pods, nodes, self.has_gpu_devices);
        let sel = compute_selector_violations(assignment, pods, nodes);
        let gang = gang_penalty_raw(assignment, loads, pods, nodes, groups, free_admission);
        scorecard_from_hard(over, sel, gang)
    }

    fn fill_soft_terms(
        &self,
        assignment: &[usize],
        loads: &[ResourceVector],
        pods: &[Pod],
        nodes: &[Node],
        weights: &FitnessWeights,
        sc: &mut Scorecard,
    ) {
        sc.active_nodes = count_active_nodes(assignment, nodes.len()) as f64;
        let strand = if self.has_gpu_devices {
            stranded_gpu(assignment, pods, nodes)
        } else {
            0.0
        };
        sc.fragmentation = compute_fragmentation(loads, nodes) + strand;
        sc.affinity_violations = self.affinity_violations(assignment) as f64;
        sc.utilization_variance = compute_utilization_variance(loads, nodes);
        sc.topology_spread_penalty = self.topology_spread_penalty(assignment);
        sc.unplaced_penalty = unplaced_cost(assignment, pods, weights);
    }
}

pub(crate) fn scorecard_from_hard(over: f64, sel: usize, gang: f64) -> Scorecard {
    let mut sc = Scorecard::default();
    if over > 1e-9 {
        sc.capacity_penalty = 1_000_000.0 + over * 10_000.0;
    }
    if sel > 0 {
        sc.selector_penalty = 500_000.0 + sel as f64 * 50_000.0;
    }
    sc.gang_penalty = gang;
    sc
}

/// Evaluate topology spread skew penalty in a single O(|N| + |P|) pass.
///
/// ```ignore
/// let penalty = eval_topology_spread(&assignment, &pods, &nodes);
/// ```
pub fn eval_topology_spread(assignment: &[usize], pods: &[Pod], nodes: &[Node]) -> f64 {
    if !pods.iter().any(|p| p.topology_spread.is_some()) {
        return 0.0;
    }
    let (tables, groups) = build_spread_index(pods, nodes);
    score_spread_groups(&groups, &tables, assignment)
}

pub(crate) fn unplaced_cost(assignment: &[usize], pods: &[Pod], w: &FitnessWeights) -> f64 {
    if w.unplaced.per_pod == 0.0 && w.unplaced.per_gpu == 0.0 {
        return 0.0;
    }
    compute_unplaced_penalty(assignment, pods, &w.unplaced)
}

pub(crate) fn combine_fitness(penalty: f64, sc: &Scorecard, w: &FitnessWeights) -> f64 {
    penalty
        + w.node_count * sc.active_nodes
        + w.fragmentation * sc.fragmentation
        + w.affinity_violation * sc.affinity_violations
        + w.utilization_variance * sc.utilization_variance
        + w.topology_spread * sc.topology_spread_penalty
        + sc.unplaced_penalty
}

fn build_affinity_tables(pods: &[Pod]) -> (Vec<AffinityEntry>, Vec<(usize, usize)>) {
    if !pods.iter().all(|p| p.targets_resolved) {
        return collect_string_affinity(pods);
    }
    let (mut entries, mut pairs) = (Vec::new(), Vec::new());
    for (owner, p) in pods.iter().enumerate() {
        for t in p.affinity_indices.iter().filter(|t| !t.is_empty()) {
            entries.push(AffinityEntry {
                owner,
                targets: t.clone(),
            });
        }
        pairs.extend(p.anti_affinity_indices.iter().map(|&j| (owner, j)));
    }
    (entries, pairs)
}

fn collect_string_affinity(pods: &[Pod]) -> (Vec<AffinityEntry>, Vec<(usize, usize)>) {
    let idx: HashMap<(&str, &str), usize> = pods
        .iter()
        .enumerate()
        .map(|(i, p)| ((p.namespace.as_str(), p.name.as_str()), i))
        .collect();
    let (mut entries, mut pairs) = (Vec::new(), Vec::new());
    for (owner, pod) in pods.iter().enumerate() {
        for e in &pod.affinity_targets {
            let targets: Vec<usize> = e
                .iter()
                .filter_map(|t| t.split_once('/').and_then(|k| idx.get(&k).copied()))
                .collect();
            if !targets.is_empty() {
                entries.push(AffinityEntry { owner, targets });
            }
        }
        for t in &pod.anti_affinity_targets {
            if let Some(k) = t.split_once('/')
                && let Some(&j) = idx.get(&k)
                && owner != j
            {
                pairs.push((owner.min(j), owner.max(j)));
            }
        }
    }
    pairs.sort_unstable();
    pairs.dedup();
    (entries, pairs)
}

fn build_pod_backrefs(
    num_pods: usize,
    entries: &[AffinityEntry],
    pairs: &[(usize, usize)],
    spreads: &[SpreadGroup],
) -> PodBackrefs {
    let (mut by_e, mut by_p, mut by_s) = (
        vec![Vec::new(); num_pods],
        vec![Vec::new(); num_pods],
        vec![Vec::new(); num_pods],
    );
    for (eid, e) in entries.iter().enumerate() {
        by_e[e.owner].push(eid);
        e.targets.iter().for_each(|&t| by_e[t].push(eid));
    }
    by_e.iter_mut().for_each(|l| {
        l.sort_unstable();
        l.dedup();
    });
    pairs.iter().enumerate().for_each(|(i, &(a, b))| {
        by_p[a].push(i);
        by_p[b].push(i);
    });
    spreads.iter().enumerate().for_each(|(i, g)| {
        g.members.iter().for_each(|&p| by_s[p].push(i));
    });
    PodBackrefs {
        entries: by_e,
        pairs: by_p,
        spreads: by_s,
    }
}

pub(crate) fn same_placed(assignment: &[usize], a: usize, b: usize) -> bool {
    assignment[a] != UNPLACED && assignment[a] == assignment[b]
}

pub(crate) fn is_entry_violated(e: &AffinityEntry, a: &[usize]) -> bool {
    a[e.owner] != UNPLACED && e.targets.iter().all(|&j| a[j] != a[e.owner])
}

fn overflow_dims(l: &ResourceVector, c: &ResourceVector, dev: f64) -> [f64; 8] {
    [
        (l.cpu - c.cpu).max(0.0),
        (l.ram - c.ram).max(0.0),
        (l.gpu - c.gpu).max(0.0).max(dev),
        (l.storage - c.storage).max(0.0),
        (l.disk_read - c.disk_read).max(0.0),
        (l.disk_write - c.disk_write).max(0.0),
        (l.net_in - c.net_in).max(0.0),
        (l.net_out - c.net_out).max(0.0),
    ]
}

fn overflow_from_loads(
    loads: &[ResourceVector],
    assignment: &[usize],
    pods: &[Pod],
    nodes: &[Node],
    has_gpu: bool,
) -> f64 {
    let stranded = if has_gpu {
        device_overflow_per_node(assignment, pods, nodes)
    } else {
        Vec::new()
    };
    let mut o = [0.0_f64; 8];
    for (j, l) in loads.iter().enumerate() {
        let v = overflow_dims(
            l,
            &nodes[j].allocatable,
            stranded.get(j).copied().unwrap_or(0.0),
        );
        o.iter_mut().zip(v).for_each(|(a, x)| *a += x);
    }
    o.into_iter().sum()
}

pub(crate) fn sum_overflow(l: &ResourceVector, c: &ResourceVector, dev: f64) -> f64 {
    overflow_dims(l, c, dev).into_iter().sum()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fitness::compute_fitness;
    use crate::model::TopologySpread;
    use crate::target_resolution::resolve_affinity_targets;
    use crate::test_fixtures::{cpu_node, cpu_pod};

    #[test]
    fn indexed_evaluate_matches_full_for_resolved_and_unresolved() {
        let ts = Some(TopologySpread {
            max_skew: 1,
            topology_key: "zone".into(),
        });
        let (mut p0, mut p1, p2) = (
            cpu_pod("w-0", 2.0),
            cpu_pod("w-1", 3.0),
            cpu_pod("db-0", 1.0),
        );
        (p0.topology_spread, p1.topology_spread) = (ts.clone(), ts);
        p0.affinity_targets = vec![vec!["ns/db-0".into()]];
        p1.anti_affinity_targets = vec!["ns/w-0".into()];
        let mut pods = vec![p0, p1, p2];
        let mut nodes = vec![cpu_node("n0", 8.0), cpu_node("n1", 8.0)];
        (nodes[0].zone, nodes[1].zone) = ("z0".into(), "z1".into());
        let mut bp = Blueprint {
            assignment: vec![0, 0, 1],
            fitness: 0.0,
            node_load: vec![],
            scorecard: Default::default(),
        };
        let w = FitnessWeights::default();
        let (f_u, _) = FitnessIndex::new(&pods, &nodes, &[]).evaluate(&bp, &pods, &nodes, &[], &w);
        bp.node_load = compute_node_loads(&[0, 0, 1], &pods, 2);
        let (f_full, _) = compute_fitness(&bp, &pods, &nodes, &[], &w);
        assert!((f_u - f_full).abs() < 1e-9);
        let decls = HashMap::from([("ns/w".into(), vec![0, 1]), ("ns/db".into(), vec![2])]);
        resolve_affinity_targets(&mut pods, &decls).unwrap();
        let (f_r, _) = FitnessIndex::new(&pods, &nodes, &[]).evaluate(&bp, &pods, &nodes, &[], &w);
        assert!((f_r - f_full).abs() < 1e-9);
    }
}
