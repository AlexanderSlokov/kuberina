//! Capacity headroom scaling for `kuberina-engine`.

use kuberina_engine::model::{Node, ResourceVector};

/// Reject a headroom percentage outside `[0, 100)`.
pub fn validate_headroom(headroom: Option<f64>) -> Option<f64> {
    let pct = headroom?;
    if !(0.0..100.0).contains(&pct) {
        eprintln!("Error: --headroom must be a percentage in [0, 100), got {pct}");
        std::process::exit(1);
    }
    Some(pct)
}

/// Scale one capacity dimension when constrained (`< f64::MAX`).
pub fn scale_if_constrained(dimension: &mut f64, factor: f64) {
    if *dimension < f64::MAX {
        *dimension *= factor;
    }
}

/// Scale all eight capacity dimensions of one node by `factor`.
pub fn scale_allocatable(allocatable: &mut ResourceVector, factor: f64) {
    scale_if_constrained(&mut allocatable.cpu, factor);
    scale_if_constrained(&mut allocatable.ram, factor);
    scale_if_constrained(&mut allocatable.gpu, factor);
    scale_if_constrained(&mut allocatable.storage, factor);
    scale_if_constrained(&mut allocatable.disk_read, factor);
    scale_if_constrained(&mut allocatable.disk_write, factor);
    scale_if_constrained(&mut allocatable.net_in, factor);
    scale_if_constrained(&mut allocatable.net_out, factor);
}

/// Return a copy of `nodes` with `headroom_pct` withheld from every constrained dimension.
pub fn reserve_headroom(nodes: &[Node], headroom_pct: f64) -> Vec<Node> {
    let factor = 1.0 - headroom_pct / 100.0;
    let mut reserved = nodes.to_vec();
    for node in &mut reserved {
        scale_allocatable(&mut node.allocatable, factor);
    }
    reserved
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn node_with(allocatable: ResourceVector) -> Node {
        Node {
            name: "n-000".to_string(),
            allocatable,
            labels: HashMap::new(),
            taints: Vec::new(),
            zone: "us-east-1a".to_string(),
            rack: "rack-0".to_string(),
            gpu_devices: None,
        }
    }

    #[test]
    fn validate_headroom_passes_in_range_values() {
        assert_eq!(validate_headroom(None), None);
        assert_eq!(validate_headroom(Some(0.0)), Some(0.0));
        assert_eq!(validate_headroom(Some(20.0)), Some(20.0));
        assert_eq!(validate_headroom(Some(99.9)), Some(99.9));
    }

    #[test]
    fn scale_if_constrained_leaves_unconstrained_dimension_at_max() {
        let mut unconstrained = f64::MAX;
        scale_if_constrained(&mut unconstrained, 0.8);
        assert_eq!(unconstrained, f64::MAX);

        let mut cpu = 64.0;
        scale_if_constrained(&mut cpu, 0.8);
        assert!((cpu - 51.2).abs() < 1e-9);
    }

    #[test]
    fn scale_allocatable_touches_every_dimension() {
        let mut v = ResourceVector::new_8d(64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0);
        scale_allocatable(&mut v, 0.5);
        assert!((v.cpu - 32.0).abs() < 1e-9);
        assert!((v.ram - 128.0).abs() < 1e-9);
        assert!((v.gpu - 4.0).abs() < 1e-9);
        assert!((v.storage - 500.0).abs() < 1e-9);
        assert!((v.disk_read - 250.0).abs() < 1e-9);
        assert!((v.disk_write - 100.0).abs() < 1e-9);
        assert!((v.net_in - 500.0).abs() < 1e-9);
        assert!((v.net_out - 500.0).abs() < 1e-9);
    }

    #[test]
    fn reserve_headroom_withholds_the_requested_fraction() {
        let nodes = vec![node_with(ResourceVector::new_8d(
            64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0,
        ))];
        let reserved = reserve_headroom(&nodes, 20.0);
        assert!((reserved[0].allocatable.cpu - 51.2).abs() < 1e-9);
        assert!((reserved[0].allocatable.ram - 204.8).abs() < 1e-9);
        assert!((nodes[0].allocatable.cpu - 64.0).abs() < 1e-9);
    }

    #[test]
    fn reserve_headroom_of_zero_is_the_identity() {
        let nodes = vec![node_with(ResourceVector::new_8d(
            64.0, 256.0, 8.0, 1000.0, 500.0, 200.0, 1000.0, 1000.0,
        ))];
        let reserved = reserve_headroom(&nodes, 0.0);
        assert!((reserved[0].allocatable.cpu - 64.0).abs() < 1e-9);
        assert!((reserved[0].allocatable.net_out - 1000.0).abs() < 1e-9);
    }
}
