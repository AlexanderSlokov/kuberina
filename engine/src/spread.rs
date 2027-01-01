//! Topology domain resolution and spread penalty evaluation (IR v1 §3.1.2).
//!
//! Maps each `topologyKey` to a per-node domain table and evaluates soft skew
//! excess across spread groups identified by `(namespace, declaration, topologyKey)`.

use std::collections::HashMap;

use crate::model::{Node, Pod, UNPLACED};

#[derive(Debug, Clone)]
pub(crate) struct SpreadGroup {
    pub(crate) key_idx: usize,
    pub(crate) max_skew: usize,
    pub(crate) members: Vec<usize>,
}

#[derive(Debug, Clone)]
pub(crate) struct DomainTable {
    pub(crate) num_domains: usize,
    pub(crate) node_domain: Vec<usize>,
}

/// Return the topology domain string of `node` for `topology_key` (IR v1 §3.1.2).
///
/// Returns `""` when `topology_key` is empty or the node carries no matching domain.
///
/// ```
/// # use std::collections::HashMap;
/// # use kuberina_engine::model::{Node, ResourceVector};
/// # use kuberina_engine::spread::resolve_topology_domain;
/// let node = Node {
///     name: "gpu-01".into(),
///     allocatable: ResourceVector::zero(),
///     labels: HashMap::from([("topology.kubernetes.io/zone".into(), "az-1".into())]),
///     taints: vec![],
///     zone: String::new(),
///     rack: String::new(),
///     gpu_devices: None,
/// };
/// assert_eq!(resolve_topology_domain(&node, "topology.kubernetes.io/zone"), "az-1");
/// assert_eq!(resolve_topology_domain(&node, "kubernetes.io/hostname"), "gpu-01");
/// ```
pub fn resolve_topology_domain<'a>(node: &'a Node, topology_key: &str) -> &'a str {
    match topology_key {
        "" => "",
        "zone" | "topology.kubernetes.io/zone" => non_empty_str(&node.zone)
            .or_else(|| label_str(node, "topology.kubernetes.io/zone"))
            .unwrap_or(""),
        "rack" | "topology.kubernetes.io/rack" | "kuberina.io/rack" => non_empty_str(&node.rack)
            .or_else(|| label_str(node, "topology.kubernetes.io/rack"))
            .or_else(|| label_str(node, "kuberina.io/rack"))
            .unwrap_or(""),
        "kubernetes.io/hostname" => label_str(node, "kubernetes.io/hostname").unwrap_or(&node.name),
        _ => label_str(node, topology_key).unwrap_or(""),
    }
}

fn non_empty_str(value: &str) -> Option<&str> {
    if value.is_empty() { None } else { Some(value) }
}

fn label_str<'a>(node: &'a Node, key: &str) -> Option<&'a str> {
    node.labels
        .get(key)
        .map(String::as_str)
        .and_then(non_empty_str)
}

/// Build per-key node domain tables and spread groups for all pods.
pub(crate) fn build_spread_index(
    pods: &[Pod],
    nodes: &[Node],
) -> (Vec<DomainTable>, Vec<SpreadGroup>) {
    let mut key_to_idx: HashMap<&str, usize> = HashMap::new();
    let mut tables: Vec<DomainTable> = Vec::new();
    let mut by_group: HashMap<(&str, &str, usize), usize> = HashMap::new();
    let mut groups: Vec<SpreadGroup> = Vec::new();

    for (pod_idx, pod) in pods.iter().enumerate() {
        let Some(ts) = &pod.topology_spread else {
            continue;
        };
        let key_idx = resolve_key_idx(&ts.topology_key, nodes, &mut key_to_idx, &mut tables);
        if tables[key_idx].num_domains < 2 {
            continue;
        }
        let base = declaration_base_name(&pod.name);
        let gid = *by_group
            .entry((pod.namespace.as_str(), base, key_idx))
            .or_insert_with(|| push_spread_group(&mut groups, key_idx, ts.max_skew));
        groups[gid].members.push(pod_idx);
    }
    (tables, groups)
}

fn resolve_key_idx<'a>(
    key: &'a str,
    nodes: &[Node],
    key_to_idx: &mut HashMap<&'a str, usize>,
    tables: &mut Vec<DomainTable>,
) -> usize {
    if let Some(&idx) = key_to_idx.get(key) {
        return idx;
    }
    let idx = tables.len();
    tables.push(build_domain_table(nodes, key));
    key_to_idx.insert(key, idx);
    idx
}

fn build_domain_table(nodes: &[Node], topology_key: &str) -> DomainTable {
    let (mut ids, mut node_domain) = (HashMap::new(), Vec::with_capacity(nodes.len()));
    for node in nodes {
        let dom = resolve_topology_domain(node, topology_key);
        if dom.is_empty() {
            node_domain.push(usize::MAX);
            continue;
        }
        let next = ids.len();
        node_domain.push(*ids.entry(dom).or_insert(next));
    }
    DomainTable {
        num_domains: ids.len(),
        node_domain,
    }
}

fn declaration_base_name(pod_name: &str) -> &str {
    pod_name
        .rsplit_once('-')
        .map(|(base, _)| base)
        .unwrap_or(pod_name)
}

fn push_spread_group(groups: &mut Vec<SpreadGroup>, key_idx: usize, max_skew: usize) -> usize {
    groups.push(SpreadGroup {
        key_idx,
        max_skew,
        members: Vec::new(),
    });
    groups.len() - 1
}

/// Score total skew excess across all spread groups for an assignment.
pub(crate) fn score_spread_groups(
    groups: &[SpreadGroup],
    tables: &[DomainTable],
    assignment: &[usize],
) -> f64 {
    let mut stack_buf = [0_usize; 64];
    let mut heap_buf = Vec::new();
    let mut penalty = 0.0_f64;
    for group in groups {
        let table = &tables[group.key_idx];
        let counts = domain_counts_buffer(table.num_domains, &mut stack_buf, &mut heap_buf);
        count_group_domains(group, table, assignment, counts);
        penalty += skew_excess(counts, group.max_skew);
    }
    penalty
}

fn domain_counts_buffer<'a>(
    num_domains: usize,
    stack_buf: &'a mut [usize; 64],
    heap_buf: &'a mut Vec<usize>,
) -> &'a mut [usize] {
    let buf = if num_domains <= stack_buf.len() {
        &mut stack_buf[..num_domains]
    } else {
        heap_buf.resize(num_domains, 0);
        heap_buf.as_mut_slice()
    };
    buf.fill(0);
    buf
}

fn count_group_domains(
    group: &SpreadGroup,
    table: &DomainTable,
    assignment: &[usize],
    counts: &mut [usize],
) {
    for &pod_idx in &group.members {
        let domain = domain_of(assignment[pod_idx], table);
        if domain != usize::MAX {
            counts[domain] += 1;
        }
    }
}

/// Return the domain index of `node_idx`, or `usize::MAX` if unplaced or unmapped.
pub(crate) fn domain_of(node_idx: usize, table: &DomainTable) -> usize {
    if node_idx == UNPLACED {
        usize::MAX
    } else {
        table.node_domain[node_idx]
    }
}

/// Compute `max(0, max_count - min_count - max_skew)` across domain counts.
pub(crate) fn skew_excess(counts: &[usize], max_skew: usize) -> f64 {
    let max_c = counts.iter().copied().max().unwrap_or(0);
    let min_c = counts.iter().copied().min().unwrap_or(0);
    max_c.saturating_sub(min_c).saturating_sub(max_skew) as f64
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::TopologySpread;
    use crate::test_fixtures::{cpu_node, cpu_pod};

    #[test]
    fn resolve_topology_domain_covers_aliases_fallbacks_and_custom_keys() {
        let mut both = cpu_node("n1", 4.0);
        both.zone = "zone-field".into();
        both.rack = "rack-field".into();
        both.labels = HashMap::from([
            ("topology.kubernetes.io/zone".into(), "zone-label".into()),
            ("topology.kubernetes.io/rack".into(), "rack-label".into()),
            ("kuberina.io/rack".into(), "rack-legacy".into()),
            ("kubernetes.io/hostname".into(), "host-a".into()),
            ("topology.kubernetes.io/region".into(), "eu-west".into()),
        ]);
        assert_eq!(resolve_topology_domain(&both, "zone"), "zone-field");
        assert_eq!(
            resolve_topology_domain(&both, "topology.kubernetes.io/zone"),
            "zone-field"
        );
        assert_eq!(resolve_topology_domain(&both, "rack"), "rack-field");
        assert_eq!(
            resolve_topology_domain(&both, "topology.kubernetes.io/rack"),
            "rack-field"
        );
        assert_eq!(
            resolve_topology_domain(&both, "kuberina.io/rack"),
            "rack-field"
        );
        assert_eq!(
            resolve_topology_domain(&both, "kubernetes.io/hostname"),
            "host-a"
        );
        assert_eq!(
            resolve_topology_domain(&both, "topology.kubernetes.io/region"),
            "eu-west"
        );
        assert_eq!(resolve_topology_domain(&both, "missing"), "");
        assert_eq!(resolve_topology_domain(&both, ""), "");

        let mut fallback = cpu_node("n2", 4.0);
        fallback.labels = HashMap::from([
            ("topology.kubernetes.io/zone".into(), "az-2".into()),
            ("kuberina.io/rack".into(), "r22".into()),
        ]);
        assert_eq!(resolve_topology_domain(&fallback, "zone"), "az-2");
        assert_eq!(
            resolve_topology_domain(&fallback, "topology.kubernetes.io/rack"),
            "r22"
        );
        assert_eq!(
            resolve_topology_domain(&fallback, "kubernetes.io/hostname"),
            "n2"
        );
    }

    #[test]
    fn raw_topology_key_keeps_zone_and_k8s_zone_groups_separate() {
        let mut p0 = cpu_pod("a-0000", 1.0);
        let mut p1 = cpu_pod("a-0001", 1.0);
        p0.topology_spread = Some(TopologySpread {
            max_skew: 1,
            topology_key: "zone".into(),
        });
        p1.topology_spread = Some(TopologySpread {
            max_skew: 1,
            topology_key: "topology.kubernetes.io/zone".into(),
        });
        let mut n0 = cpu_node("n0", 4.0);
        let mut n1 = cpu_node("n1", 4.0);
        n0.zone = "az-1".into();
        n1.zone = "az-2".into();

        let (tables, groups) = build_spread_index(&[p0, p1], &[n0, n1]);
        assert_eq!(tables.len(), 2);
        assert_eq!(groups.len(), 2);
        // Each single-member group placed in az-1 leaves az-2 at 0 -> skew 1 -> penalty 0.
        assert_eq!(score_spread_groups(&groups, &tables, &[0, 0]), 0.0);
    }
}
