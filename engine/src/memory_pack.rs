//! Memory packing modes and per-node memory-limit reporting (backlog M-2).
//!
//! Controls which memory value (`requests.ram`, `usage.p99.ram`, `usage.peak.ram`,
//! or `limits.ram`) the planner packs against, and computes per-node `limits.ram`
//! sums for `blueprint.yaml` and console warnings.

use std::str::FromStr;

use crate::model::{Blueprint, Node, Pod, placements};

/// Memory target used when packing Pods onto nodes (`--pack-memory-by`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum PackMemoryBy {
    #[default]
    Request,
    UsageP99,
    UsagePeak,
    Limit,
}

impl PackMemoryBy {
    /// Return the CLI spelling and `metadata.packMemoryBy` label for this mode.
    ///
    /// ```
    /// # use kuberina_engine::memory_pack::PackMemoryBy;
    /// assert_eq!(PackMemoryBy::UsageP99.label(), "usage-p99");
    /// ```
    pub fn label(self) -> &'static str {
        match self {
            PackMemoryBy::Request => "request",
            PackMemoryBy::UsageP99 => "usage-p99",
            PackMemoryBy::UsagePeak => "usage-peak",
            PackMemoryBy::Limit => "limit",
        }
    }
}

impl FromStr for PackMemoryBy {
    type Err = String;

    /// Parse a `--pack-memory-by` mode from its CLI string.
    ///
    /// ```
    /// # use kuberina_engine::memory_pack::PackMemoryBy;
    /// assert_eq!("limit".parse::<PackMemoryBy>(), Ok(PackMemoryBy::Limit));
    /// ```
    fn from_str(value: &str) -> Result<Self, Self::Err> {
        match value {
            "request" => Ok(PackMemoryBy::Request),
            "usage-p99" => Ok(PackMemoryBy::UsageP99),
            "usage-peak" => Ok(PackMemoryBy::UsagePeak),
            "limit" => Ok(PackMemoryBy::Limit),
            other => Err(format!(
                "memory packing mode {other:?} is not valid; expected request, usage-p99, usage-peak, or limit"
            )),
        }
    }
}

/// Replace each Pod's `requests.ram` according to `mode`, leaving other fields intact.
///
/// Always packs at least `requests.ram` (`max(requests.ram, selected)`). Returns
/// ASD-STE100 warnings when `PackMemoryBy::Limit` falls back on Pods lacking `limits.ram`.
///
/// ```
/// # use kuberina_engine::memory_pack::{apply_memory_packing, PackMemoryBy};
/// let warnings = apply_memory_packing(&mut [], PackMemoryBy::Request);
/// assert!(warnings.is_empty());
/// ```
pub fn apply_memory_packing(pods: &mut [Pod], mode: PackMemoryBy) -> Vec<String> {
    if mode == PackMemoryBy::Request {
        return Vec::new();
    }
    let mut warnings = Vec::new();
    for pod in pods {
        if let Some(warning) = pack_single_pod_memory(pod, mode) {
            warnings.push(warning);
        }
    }
    warnings
}

fn pack_single_pod_memory(pod: &mut Pod, mode: PackMemoryBy) -> Option<String> {
    match mode {
        PackMemoryBy::Request => None,
        PackMemoryBy::UsageP99 => {
            let selected = pod.usage.as_ref().and_then(|u| u.p99).map(|v| v.ram);
            apply_max_ram(&mut pod.requests.ram, selected);
            None
        }
        PackMemoryBy::UsagePeak => {
            let selected = pod.usage.as_ref().and_then(|u| u.peak).map(|v| v.ram);
            apply_max_ram(&mut pod.requests.ram, selected);
            None
        }
        PackMemoryBy::Limit => pack_pod_by_limit(pod),
    }
}

fn pack_pod_by_limit(pod: &mut Pod) -> Option<String> {
    let Some(limit_ram) = pod.limits_ram else {
        return Some(format!(
            "Warning: Pod {} has no limits.ram; using requests.ram for --pack-memory-by limit",
            pod.identity()
        ));
    };
    pod.requests.ram = pod.requests.ram.max(limit_ram);
    None
}

fn apply_max_ram(request_ram: &mut f64, selected: Option<f64>) {
    if let Some(candidate) = selected {
        *request_ram = request_ram.max(candidate);
    }
}

/// Per-node summary of placed Pod memory limits against net node allocatable RAM.
#[derive(Debug, Clone, PartialEq)]
pub struct NodeMemoryLimits {
    pub node_name: String,
    pub limits: f64,
    pub allocatable: f64,
    pub overcommitted: bool,
}

/// Compute memory-limit sums and overcommit flags for every active node, sorted by name.
///
/// ```ignore
/// let summary = compute_memory_limits(&best, &pods, &net_nodes);
/// ```
pub fn compute_memory_limits(
    best: &Blueprint,
    pods: &[Pod],
    net_nodes: &[Node],
) -> Vec<NodeMemoryLimits> {
    let mut active = vec![false; net_nodes.len()];
    let mut limit_sums = vec![0.0_f64; net_nodes.len()];
    for (pod_idx, node_idx) in placements(&best.assignment) {
        active[node_idx] = true;
        limit_sums[node_idx] += pods[pod_idx].limits_ram.unwrap_or(0.0);
    }
    let mut entries: Vec<NodeMemoryLimits> = net_nodes
        .iter()
        .enumerate()
        .filter(|&(idx, _)| active[idx])
        .map(|(idx, node)| build_node_entry(node, limit_sums[idx]))
        .collect();
    entries.sort_by(|a, b| a.node_name.cmp(&b.node_name));
    entries
}

fn build_node_entry(node: &Node, limits: f64) -> NodeMemoryLimits {
    let allocatable = node.allocatable.ram;
    if allocatable >= f64::MAX {
        return NodeMemoryLimits {
            node_name: node.name.clone(),
            limits,
            allocatable: 0.0,
            overcommitted: false,
        };
    }
    NodeMemoryLimits {
        node_name: node.name.clone(),
        limits,
        allocatable,
        overcommitted: limits > allocatable + 1e-9,
    }
}

/// Format a floating-point number cleanly for YAML output without trailing `.0`.
///
/// ```
/// # use kuberina_engine::memory_pack::format_yaml_f64;
/// assert_eq!(format_yaml_f64(128.0), "128");
/// assert_eq!(format_yaml_f64(61.25), "61.25");
/// ```
pub fn format_yaml_f64(value: f64) -> String {
    let rounded = value.round();
    if (value - rounded).abs() < 1e-9 {
        let normalized = if rounded == 0.0 { 0.0 } else { rounded };
        return format!("{normalized:.0}");
    }
    let formatted = format!("{value:.6}");
    let trimmed = formatted.trim_end_matches('0').trim_end_matches('.');
    if trimmed == "-0" {
        return "0".to_string();
    }
    trimmed.to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{ResourceVector, UNPLACED, Usage};
    use crate::test_fixtures::{cpu_node, cpu_pod};

    fn ram_pod(name: &str, ram: f64, limits_ram: Option<f64>, usage: Option<Usage>) -> Pod {
        let mut pod = cpu_pod(name, 1.0);
        pod.requests = ResourceVector::new_8d(1.0, ram, 0.0, 10.0, 20.0, 30.0, 40.0, 50.0);
        pod.limits_ram = limits_ram;
        pod.usage = usage;
        pod
    }

    #[test]
    fn pack_memory_by_parses_all_modes_and_rejects_invalid() {
        assert_eq!("request".parse::<PackMemoryBy>(), Ok(PackMemoryBy::Request));
        assert_eq!(
            "usage-p99".parse::<PackMemoryBy>(),
            Ok(PackMemoryBy::UsageP99)
        );
        assert_eq!(
            "usage-peak".parse::<PackMemoryBy>(),
            Ok(PackMemoryBy::UsagePeak)
        );
        assert_eq!("limit".parse::<PackMemoryBy>(), Ok(PackMemoryBy::Limit));

        let err = "median".parse::<PackMemoryBy>().unwrap_err();
        for token in ["median", "request", "usage-p99", "usage-peak", "limit"] {
            assert!(err.contains(token), "missing {token:?} in {err}");
        }
    }

    #[test]
    fn request_mode_leaves_ram_and_other_dimensions_unchanged() {
        let mut pods = vec![ram_pod("a", 4.0, Some(8.0), None)];
        let warnings = apply_memory_packing(&mut pods, PackMemoryBy::Request);
        assert!(warnings.is_empty());
        assert_eq!(pods[0].requests.ram, 4.0);
        assert_eq!(pods[0].limits_ram, Some(8.0));
    }

    #[test]
    fn usage_p99_and_peak_take_max_and_fall_back_when_absent() {
        let usage = Usage {
            p99: Some(ResourceVector::new(1.0, 6.0, 0.0)),
            peak: Some(ResourceVector::new(1.0, 9.0, 0.0)),
            ..Usage::default()
        };
        let lower_usage = Usage {
            p99: Some(ResourceVector::new(1.0, 2.0, 0.0)),
            peak: None,
            ..Usage::default()
        };
        let mut pods = vec![
            ram_pod("with-usage", 4.0, Some(12.0), Some(usage)),
            ram_pod("lower-usage", 4.0, None, Some(lower_usage)),
            ram_pod("no-usage", 4.0, None, None),
        ];

        let mut p99_pods = pods.clone();
        assert!(apply_memory_packing(&mut p99_pods, PackMemoryBy::UsageP99).is_empty());
        assert_eq!(p99_pods[0].requests.ram, 6.0);
        assert_eq!(p99_pods[1].requests.ram, 4.0);
        assert_eq!(p99_pods[2].requests.ram, 4.0);
        // Other 7 dimensions stay unchanged.
        assert_eq!(p99_pods[0].requests.net_out, 50.0);
        assert_eq!(p99_pods[0].limits_ram, Some(12.0));

        assert!(apply_memory_packing(&mut pods, PackMemoryBy::UsagePeak).is_empty());
        assert_eq!(pods[0].requests.ram, 9.0);
        assert_eq!(pods[1].requests.ram, 4.0);
        assert_eq!(pods[2].requests.ram, 4.0);
    }

    #[test]
    fn limit_mode_packs_by_max_limit_and_warns_when_missing() {
        let mut pods = vec![
            ram_pod("higher-limit", 4.0, Some(8.0), None),
            ram_pod("lower-limit", 4.0, Some(2.0), None),
            ram_pod("missing-limit", 4.0, None, None),
        ];
        let warnings = apply_memory_packing(&mut pods, PackMemoryBy::Limit);
        assert_eq!(pods[0].requests.ram, 8.0);
        assert_eq!(pods[1].requests.ram, 4.0);
        assert_eq!(pods[2].requests.ram, 4.0);
        assert_eq!(pods[0].limits_ram, Some(8.0));
        assert_eq!(warnings.len(), 1);
        assert!(warnings[0].contains("ns/missing-limit"), "{}", warnings[0]);
        assert!(warnings[0].contains("limits.ram"), "{}", warnings[0]);
    }

    #[test]
    fn compute_memory_limits_sorts_active_nodes_and_flags_overcommit() {
        let mut n_b = cpu_node("node-b", 16.0);
        n_b.allocatable.ram = 64.0;
        let mut n_a = cpu_node("node-a", 16.0);
        n_a.allocatable.ram = 64.0;
        let mut n_empty = cpu_node("node-c", 16.0);
        n_empty.allocatable.ram = 64.0;

        let pods = vec![
            ram_pod("p0", 4.0, Some(40.0), None),
            ram_pod("p1", 4.0, Some(30.0), None),
            ram_pod("p2", 4.0, Some(32.0), None),
            ram_pod("p3", 4.0, Some(16.0), None),
            ram_pod("unplaced", 4.0, Some(99.0), None),
        ];
        let bp = Blueprint {
            assignment: vec![1, 1, 0, 0, UNPLACED],
            fitness: 0.0,
            node_load: vec![],
            scorecard: Default::default(),
        };
        let limits = compute_memory_limits(&bp, &pods, &[n_b, n_a, n_empty]);
        assert_eq!(limits.len(), 2);
        assert_eq!(limits[0].node_name, "node-a");
        assert_eq!(limits[0].limits, 70.0);
        assert_eq!(limits[0].allocatable, 64.0);
        assert!(limits[0].overcommitted);
        assert_eq!(limits[1].node_name, "node-b");
        assert_eq!(limits[1].limits, 48.0);
        assert!(!limits[1].overcommitted);
    }

    #[test]
    fn format_yaml_f64_handles_integers_and_decimals() {
        assert_eq!(format_yaml_f64(128.0), "128");
        assert_eq!(format_yaml_f64(-0.0), "0");
        assert_eq!(format_yaml_f64(64.00000000001), "64");
        assert_eq!(format_yaml_f64(0.5), "0.5");
        assert_eq!(format_yaml_f64(61.25), "61.25");
    }
}
