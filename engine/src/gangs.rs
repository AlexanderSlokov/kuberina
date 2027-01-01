//! Pod group (`groups:` and `gang:`) enforcement for IR v1 (§3.2).
//!
//! Provides `group.nodeSelector` merging, `min_members` and `colocate` penalty
//! evaluation, and index lookups. Atomic packing and GA operators live in
//! `gang_packing`.

use std::collections::{HashMap, HashSet};

use crate::csp::node_within_capacity;
pub use crate::gang_ga::*;
pub use crate::gang_packing::*;
use crate::model::{FitnessWeights, Node, Pod, PodGroup, ResourceVector, UNPLACED};

const BASE_GANG_PENALTY: f64 = 500_000.0;
const PER_MISSING_PENALTY: f64 = 10_000.0;

/// Merge `group_selector` into each member Pod's `node_selector`.
///
/// Rejects conflicting key/value pairs with an error naming the Pod, group, key,
/// and both values.
///
/// ```
/// # use kuberina_engine::gangs::merge_group_node_selector;
/// # use kuberina_engine::model::{Pod, ResourceVector};
/// # use std::collections::HashMap;
/// let mut pods = vec![Pod {
///     name: "w-0".into(), namespace: "ai".into(), requests: ResourceVector::zero(),
///     tolerations: vec![], node_selector: HashMap::new(), affinity_targets: vec![],
///     anti_affinity_targets: vec![], affinity_indices: vec![],
///     anti_affinity_indices: vec![], targets_resolved: false,
///     group_name: "g".into(), topology_spread: None, usage: None,
///     limits_ram: None, gpu_share: None, arrival: None,
/// }];
/// let sel = HashMap::from([("gpu".into(), "a100".into())]);
/// merge_group_node_selector("g", &sel, &[0], &mut pods).unwrap();
/// assert_eq!(pods[0].node_selector.get("gpu").map(String::as_str), Some("a100"));
/// ```
pub fn merge_group_node_selector(
    group_name: &str,
    group_selector: &HashMap<String, String>,
    pod_indices: &[usize],
    pods: &mut [Pod],
) -> Result<(), String> {
    if group_selector.is_empty() {
        return Ok(());
    }
    for &pod_idx in pod_indices {
        merge_pod_selectors(&mut pods[pod_idx], group_name, group_selector)?;
    }
    Ok(())
}

fn merge_pod_selectors(
    pod: &mut Pod,
    group_name: &str,
    group_selector: &HashMap<String, String>,
) -> Result<(), String> {
    for (key, value) in group_selector {
        if let Some(existing) = pod.node_selector.get(key)
            && existing != value
        {
            return Err(format!(
                "pod '{}' conflicts with group '{group_name}' on nodeSelector '{key}': pod has '{existing}', group requires '{value}'",
                pod.identity()
            ));
        }
        pod.node_selector.insert(key.clone(), value.clone());
    }
    Ok(())
}

/// Return true when unplaced-Pod admission weights are active.
///
/// ```
/// # use kuberina_engine::gangs::has_admission;
/// # use kuberina_engine::model::FitnessWeights;
/// assert!(!has_admission(&FitnessWeights::default()));
/// ```
pub fn has_admission(weights: &FitnessWeights) -> bool {
    let unplaced = &weights.unplaced;
    unplaced.ceiling > 0.0 || unplaced.per_pod > 0.0
}

/// Compute total gang penalty across all groups for `min_members` and `colocate`.
///
/// In admission mode (`free_admission == true`), a group with zero placed members is
/// cleanly declined (`0.0` penalty); `0 < placed < min_members` is penalized.
/// When `colocate == true`, placed members on more than one distinct node incur a
/// hard penalty.
///
/// ```ignore
/// let pen = evaluate_gang_penalty(&assignment, &loads, &pods, &nodes, &groups, false);
/// ```
pub fn evaluate_gang_penalty(
    assignment: &[usize],
    node_load: &[ResourceVector],
    pods: &[Pod],
    nodes: &[Node],
    groups: &[PodGroup],
    free_admission: bool,
) -> f64 {
    groups
        .iter()
        .map(|g| single_group_penalty(assignment, node_load, pods, nodes, g, free_admission))
        .sum()
}

fn single_group_penalty(
    assignment: &[usize],
    node_load: &[ResourceVector],
    pods: &[Pod],
    nodes: &[Node],
    group: &PodGroup,
    free_admission: bool,
) -> f64 {
    let placed = count_valid_placed(assignment, node_load, pods, nodes, group);
    let allow_zero = free_admission && placed == 0;
    let member_penalty = if !allow_zero && placed < group.min_members {
        let missing = group.min_members - placed;
        BASE_GANG_PENALTY + missing as f64 * PER_MISSING_PENALTY
    } else {
        0.0
    };
    member_penalty + colocate_penalty(assignment, group)
}

fn colocate_penalty(assignment: &[usize], group: &PodGroup) -> f64 {
    if !group.colocate {
        return 0.0;
    }
    let distinct = distinct_placed_nodes(assignment, &group.pod_indices);
    if distinct <= 1 {
        return 0.0;
    }
    BASE_GANG_PENALTY + (distinct - 1) as f64 * PER_MISSING_PENALTY
}

fn count_valid_placed(
    assignment: &[usize],
    node_load: &[ResourceVector],
    pods: &[Pod],
    nodes: &[Node],
    group: &PodGroup,
) -> usize {
    group
        .pod_indices
        .iter()
        .filter(|&&pod_idx| {
            let node_idx = assignment[pod_idx];
            node_idx != UNPLACED
                && node_within_capacity(node_idx, assignment, node_load, pods, nodes)
        })
        .count()
}

/// Count distinct non-`UNPLACED` nodes occupied by `pod_indices`.
///
/// ```
/// # use kuberina_engine::gangs::distinct_placed_nodes;
/// # use kuberina_engine::model::UNPLACED;
/// assert_eq!(distinct_placed_nodes(&[0, 0, UNPLACED], &[0, 1, 2]), 1);
/// assert_eq!(distinct_placed_nodes(&[0, 1, UNPLACED], &[0, 1, 2]), 2);
/// ```
pub fn distinct_placed_nodes(assignment: &[usize], pod_indices: &[usize]) -> usize {
    let mut seen = HashSet::new();
    for &pod_idx in pod_indices {
        let node_idx = assignment[pod_idx];
        if node_idx != UNPLACED {
            seen.insert(node_idx);
        }
    }
    seen.len()
}

/// Check whether `group` satisfies `min_members`, node capacity, and `colocate`.
///
/// ```ignore
/// assert!(is_gang_feasible(&bp.assignment, &bp.node_load, &group, &pods, &nodes, false));
/// ```
pub fn is_gang_feasible(
    assignment: &[usize],
    node_load: &[ResourceVector],
    group: &PodGroup,
    pods: &[Pod],
    nodes: &[Node],
    free_admission: bool,
) -> bool {
    let placed = count_valid_placed(assignment, node_load, pods, nodes, group);
    let members_ok = (free_admission && placed == 0) || placed >= group.min_members;
    let colocate_ok = !group.colocate || distinct_placed_nodes(assignment, &group.pod_indices) <= 1;
    members_ok && colocate_ok
}

/// Map each Pod index to its `colocate: true` group index, if any.
///
/// ```ignore
/// let map = colocate_group_index(pods.len(), &groups);
/// ```
pub fn colocate_group_index(num_pods: usize, groups: &[PodGroup]) -> Vec<Option<usize>> {
    let mut map = vec![None; num_pods];
    for (g_idx, group) in groups.iter().enumerate() {
        if !group.colocate {
            continue;
        }
        for &pod_idx in &group.pod_indices {
            map[pod_idx] = Some(g_idx);
        }
    }
    map
}

/// Map each Pod index to its group index, if any.
///
/// ```ignore
/// let map = pod_group_index(pods.len(), &groups);
/// ```
pub fn pod_group_index(num_pods: usize, groups: &[PodGroup]) -> Vec<Option<usize>> {
    let mut map = vec![None; num_pods];
    for (g_idx, group) in groups.iter().enumerate() {
        for &pod_idx in &group.pod_indices {
            map[pod_idx] = Some(g_idx);
        }
    }
    map
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::phase1_ffd::compute_node_loads;
    use crate::test_fixtures::{cpu_node, cpu_pod};
    use crate::unplaced_term::UnplacedWeights;

    fn group(indices: Vec<usize>, min_members: usize, colocate: bool) -> PodGroup {
        PodGroup {
            name: "g".into(),
            pod_indices: indices,
            min_members,
            node_selector: HashMap::new(),
            colocate,
        }
    }

    #[test]
    fn merge_selector_applies_and_rejects_conflict() {
        let mut pods = vec![cpu_pod("a", 1.0), cpu_pod("b", 1.0)];
        pods[1].node_selector.insert("gpu".into(), "v100".into());
        let sel = HashMap::from([("gpu".into(), "a100".into())]);
        let err = merge_group_node_selector("train", &sel, &[0, 1], &mut pods).unwrap_err();
        assert!(
            err.contains("ns/b")
                && err.contains("train")
                && err.contains("v100")
                && err.contains("a100")
        );
    }

    #[test]
    fn penalty_allows_zero_placed_only_with_admission() {
        let pods = vec![cpu_pod("a", 1.0), cpu_pod("b", 1.0)];
        let nodes = vec![cpu_node("n", 4.0)];
        let groups = vec![group(vec![0, 1], 2, false)];
        let loads = compute_node_loads(&[UNPLACED, UNPLACED], &pods, 1);
        assert!(
            evaluate_gang_penalty(&[UNPLACED, UNPLACED], &loads, &pods, &nodes, &groups, false)
                >= 520_000.0
        );
        assert_eq!(
            evaluate_gang_penalty(&[UNPLACED, UNPLACED], &loads, &pods, &nodes, &groups, true),
            0.0
        );
        let partial_loads = compute_node_loads(&[0, UNPLACED], &pods, 1);
        assert!(
            evaluate_gang_penalty(&[0, UNPLACED], &partial_loads, &pods, &nodes, &groups, true)
                >= 510_000.0
        );
    }

    #[test]
    fn colocate_split_triggers_penalty_and_infeasibility() {
        let pods = vec![cpu_pod("a", 1.0), cpu_pod("b", 1.0)];
        let nodes = vec![cpu_node("n0", 4.0), cpu_node("n1", 4.0)];
        let g = group(vec![0, 1], 2, true);
        let split_loads = compute_node_loads(&[0, 1], &pods, 2);
        assert!(
            evaluate_gang_penalty(&[0, 1], &split_loads, &pods, &nodes, &[g.clone()], false)
                >= 510_000.0
        );
        assert!(!is_gang_feasible(
            &[0, 1],
            &split_loads,
            &g,
            &pods,
            &nodes,
            false
        ));
        let same_loads = compute_node_loads(&[0, 0], &pods, 2);
        assert_eq!(
            evaluate_gang_penalty(&[0, 0], &same_loads, &pods, &nodes, &[g.clone()], false),
            0.0
        );
        assert!(is_gang_feasible(
            &[0, 0],
            &same_loads,
            &g,
            &pods,
            &nodes,
            false
        ));
    }

    #[test]
    fn has_admission_checks_unplaced_weights() {
        let mut w = FitnessWeights::default();
        assert!(!has_admission(&w));
        w.unplaced = UnplacedWeights {
            per_pod: 10.0,
            per_gpu: 0.0,
            ceiling: 10.0,
        };
        assert!(has_admission(&w));
    }
}
