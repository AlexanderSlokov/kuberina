"""Strict IR v1 YAML loader producing `ClusterInstance` for CP-SAT runners."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

from alibaba.yaml_io import read_yaml_document
from cpsat.ir_groups import (
    attach_group_names,
    build_spread_groups,
    parse_str_map,
    reject_unknown_keys,
    require_mapping,
    resolve_groups,
)
from cpsat.ir_model import (
    PACK_MEMORY_MODES,
    CapacityVec,
    ClusterInstance,
    NodeSpec,
    PodSpec,
    ResourceVec,
    TopologySpreadSpec,
    labels_match,
)
from cpsat.quantity import MILLI_PER_GPU, QuantityContext, parse_quantity

IR_API_VERSION = "kuberina.io/v1"
_POD_ALLOWED_KEYS = frozenset(
    {
        "name",
        "replicas",
        "requests",
        "limits",
        "nodeSelector",
        "tolerations",
        "affinity",
        "antiAffinity",
        "topologySpread",
        "gang",
        "usage",
        "gpuMilli",
        "arrival",
    }
)
_LIMITS_ALLOWED_KEYS = frozenset({"ram"})
_USAGE_ALLOWED_KEYS = frozenset({"window", "p50", "p95", "p99", "peak", "exceeded_request_fraction"})


def load_cluster_instance(
    infra_path: Path,
    workloads_path: Path,
    headroom_pct: float | None = None,
    pack_memory_by: str = "request",
) -> ClusterInstance:
    """Load IR v1 Infrastructure and Workloads YAML into a `ClusterInstance`.

    Example:
        inst = load_cluster_instance(Path("infra.yaml"), Path("workloads.yaml"))
    """
    _validate_options(headroom_pct, pack_memory_by)
    infra_doc = read_yaml_document(infra_path)
    work_doc = read_yaml_document(workloads_path)
    _check_header(infra_doc, "Infrastructure", infra_path)
    _check_header(work_doc, "Workloads", workloads_path)
    nodes = _parse_nodes_with_phase0(infra_doc, headroom_pct)
    has_gpu_devices = any(n.gpu_devices is not None for n in nodes)
    pods, warnings, any_limits = _parse_workloads(work_doc, pack_memory_by, has_gpu_devices)
    groups = resolve_groups(pods, work_doc.get("groups") or [])
    pods = attach_group_names(pods, groups)
    spread_groups = build_spread_groups(nodes, pods)
    return ClusterInstance(
        nodes=tuple(nodes),
        pods=tuple(pods),
        groups=tuple(groups),
        spread_groups=tuple(spread_groups),
        any_limits_ram=any_limits,
        pack_memory_by=pack_memory_by,
        headroom_pct=headroom_pct,
        warnings=tuple(warnings),
    )


def _validate_options(headroom_pct: float | None, pack_memory_by: str) -> None:
    if pack_memory_by not in PACK_MEMORY_MODES:
        raise ValueError(
            f"pack_memory_by {pack_memory_by!r} is invalid; "
            f"expected one of {sorted(PACK_MEMORY_MODES)}"
        )
    if headroom_pct is not None and not (0.0 <= headroom_pct < 100.0):
        raise ValueError(f"headroom {headroom_pct!r} is invalid; expected a value in [0, 100)")


def _check_header(doc: Mapping[str, object], expected_kind: str, path: Path) -> None:
    api_version = doc.get("apiVersion")
    if api_version is not None and api_version != IR_API_VERSION:
        raise ValueError(
            f"{path} has apiVersion {api_version!r}; expected {IR_API_VERSION!r}"
        )
    kind = doc.get("kind")
    if kind is not None and kind != expected_kind:
        raise ValueError(f"{path} has kind {kind!r}; expected {expected_kind!r}")


def _parse_nodes_with_phase0(
    infra_doc: Mapping[str, object], headroom_pct: float | None
) -> list[NodeSpec]:
    raw_nodes = infra_doc.get("nodes") or []
    raw_ds = infra_doc.get("daemonsets") or []
    if not isinstance(raw_nodes, list) or not isinstance(raw_ds, list):
        raise ValueError("Infrastructure nodes and daemonsets must be YAML lists")
    daemonsets = [_parse_daemonset(entry) for entry in raw_ds]
    factor = (100.0 - headroom_pct) / 100.0 if headroom_pct is not None else 1.0
    return [_parse_node(entry, daemonsets, factor) for entry in raw_nodes]


def _parse_daemonset(raw: object) -> tuple[ResourceVec, dict[str, str], frozenset[str]]:
    mapping = require_mapping(raw, "daemonset")
    req = _parse_resource_demand(mapping.get("resources") or {})
    sel = parse_str_map(mapping.get("nodeSelector") or {}, "daemonset.nodeSelector")
    tols = _parse_tolerations(mapping.get("tolerations") or [])
    return req, sel, tols


def _parse_node(
    raw: object,
    daemonsets: list[tuple[ResourceVec, dict[str, str], frozenset[str]]],
    headroom_factor: float,
) -> NodeSpec:
    mapping = require_mapping(raw, "node")
    name = str(mapping["name"])
    labels = parse_str_map(mapping.get("labels") or {}, f"node {name}.labels")
    taints = _parse_taints(mapping.get("taints") or [])
    gpu_devices = _parse_gpu_devices(mapping.get("gpuDevices"), name)
    cap = _parse_capacity(mapping.get("allocatable") or {}, gpu_devices, name)
    net = _subtract_daemonsets(cap, labels, taints, daemonsets)
    plan = net.scale(headroom_factor)
    return NodeSpec(
        name=name,
        zone=str(mapping.get("zone") or ""),
        rack=str(mapping.get("rack") or ""),
        labels=labels,
        taints=taints,
        net_capacity=net,
        plan_capacity=plan,
        gpu_devices=gpu_devices,
    )


def _subtract_daemonsets(
    cap: CapacityVec,
    labels: Mapping[str, str],
    taints: frozenset[str],
    daemonsets: list[tuple[ResourceVec, dict[str, str], frozenset[str]]],
) -> CapacityVec:
    net = cap
    for req, sel, tols in daemonsets:
        if not labels_match(labels, sel):
            continue
        if tols and not taints.issubset(tols):
            continue
        net = net.subtract(req)
    return net


def _parse_gpu_devices(raw: object, node_name: str) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError(f"node {node_name} has gpuDevices {raw!r}; expected integer >= 1")
    return raw


def _parse_capacity(raw: object, gpu_devices: int | None, node_name: str) -> CapacityVec:
    mapping = require_mapping(raw, f"node {node_name}.allocatable")
    disk = require_mapping(mapping.get("disk") or {}, "allocatable.disk")
    net = require_mapping(mapping.get("network") or {}, "allocatable.network")
    gpu_val = _opt_qty(mapping, "gpu", QuantityContext.CPU)
    if gpu_devices is not None:
        if gpu_val is not None and abs(gpu_val - gpu_devices) > 1e-9:
            raise ValueError(
                f"node {node_name} has allocatable.gpu {gpu_val} and gpuDevices {gpu_devices}; "
                "expected matching values"
            )
        gpu_val = float(gpu_devices)
    return CapacityVec(
        cpu=_opt_qty(mapping, "cpu", QuantityContext.CPU),
        ram=_opt_qty(mapping, "ram", QuantityContext.MEMORY),
        gpu=gpu_val,
        storage=_opt_qty(mapping, "storage", QuantityContext.MEMORY),
        disk_read=_opt_qty(disk, "read", QuantityContext.THROUGHPUT),
        disk_write=_opt_qty(disk, "write", QuantityContext.THROUGHPUT),
        net_in=_opt_qty(net, "in", QuantityContext.THROUGHPUT),
        net_out=_opt_qty(net, "out", QuantityContext.THROUGHPUT),
    )


def _parse_resource_demand(raw: object) -> ResourceVec:
    mapping = require_mapping(raw, "resources")
    disk = require_mapping(mapping.get("disk") or {}, "resources.disk")
    net = require_mapping(mapping.get("network") or {}, "resources.network")
    return ResourceVec(
        cpu=_req_qty(mapping, "cpu", QuantityContext.CPU),
        ram=_req_qty(mapping, "ram", QuantityContext.MEMORY),
        gpu=_req_qty(mapping, "gpu", QuantityContext.CPU),
        storage=_req_qty(mapping, "storage", QuantityContext.MEMORY),
        disk_read=_req_qty(disk, "read", QuantityContext.THROUGHPUT),
        disk_write=_req_qty(disk, "write", QuantityContext.THROUGHPUT),
        net_in=_req_qty(net, "in", QuantityContext.THROUGHPUT),
        net_out=_req_qty(net, "out", QuantityContext.THROUGHPUT),
    )


def _opt_qty(mapping: Mapping[str, object], key: str, ctx: QuantityContext) -> float | None:
    if key not in mapping or mapping[key] is None:
        return None
    return parse_quantity(mapping[key], ctx)


def _req_qty(mapping: Mapping[str, object], key: str, ctx: QuantityContext) -> float:
    return _opt_qty(mapping, key, ctx) or 0.0


def _parse_workloads(
    work_doc: Mapping[str, object], pack_memory_by: str, has_gpu_devices: bool
) -> tuple[list[PodSpec], list[str], bool]:
    ns_map = require_mapping(work_doc.get("namespaces") or {}, "namespaces")
    raw_pods: list[tuple[PodSpec, list[str], list[str]]] = []
    warnings: list[str] = []
    any_limits = False
    for ns in sorted(str(k) for k in ns_map):
        decls = ns_map[ns]
        if not isinstance(decls, list):
            raise ValueError(f"namespace {ns!r} is {type(decls).__name__}; expected list")
        for decl in decls:
            expanded, warn, has_lim = _expand_declaration(ns, decl, pack_memory_by, has_gpu_devices)
            raw_pods.extend(expanded)
            warnings.extend(warn)
            any_limits = any_limits or has_lim
    return _resolve_affinity_targets(raw_pods), warnings, any_limits


def _expand_declaration(
    ns: str, raw: object, pack_memory_by: str, has_gpu_devices: bool
) -> tuple[list[tuple[PodSpec, list[str], list[str]]], list[str], bool]:
    mapping = require_mapping(raw, f"workload in {ns}")
    reject_unknown_keys(mapping, _POD_ALLOWED_KEYS, f"workload in {ns}")
    name = str(mapping["name"])
    decl_id = f"{ns}/{name}"
    replicas = _parse_replicas(mapping.get("replicas", 1), decl_id)
    req, gpu_devs, gpu_milli = _parse_pod_gpu(
        _parse_resource_demand(mapping.get("requests") or {}),
        mapping.get("gpuMilli"),
        has_gpu_devices,
        decl_id,
    )
    limits_ram = _parse_limits_ram(mapping.get("limits"), decl_id)
    packed_ram, warn = _compute_packed_ram(req.ram, limits_ram, mapping.get("usage"), pack_memory_by, decl_id)
    req = req.with_ram(packed_ram)
    common = _extract_common_fields(mapping, decl_id)
    pods = [
        (_make_pod(ns, name, decl_id, i, replicas, req, limits_ram, gpu_devs, gpu_milli, common), common[4], common[5])
        for i in range(replicas)
    ]
    warns = [warn] * replicas if warn else []
    return pods, warns, limits_ram is not None


def _extract_common_fields(
    mapping: Mapping[str, object], decl_id: str
) -> tuple[dict[str, str], frozenset[str], str, TopologySpreadSpec | None, list[str], list[str], int | None]:
    sel = parse_str_map(mapping.get("nodeSelector") or {}, f"{decl_id}.nodeSelector")
    tols = _parse_tolerations(mapping.get("tolerations") or [])
    gang = str(mapping.get("gang") or "")
    spread = _parse_spread(mapping.get("topologySpread"), decl_id)
    aff = [str(t) for t in (mapping.get("affinity") or [])]
    anti = [str(t) for t in (mapping.get("antiAffinity") or [])]
    arrival_raw = mapping.get("arrival")
    arrival = int(arrival_raw) if isinstance(arrival_raw, int) and not isinstance(arrival_raw, bool) else None
    return sel, tols, gang, spread, aff, anti, arrival


def _make_pod(
    ns: str,
    name: str,
    decl_id: str,
    idx: int,
    total: int,
    req: ResourceVec,
    limits_ram: float | None,
    gpu_devs: int,
    gpu_milli: int,
    common: tuple[dict[str, str], frozenset[str], str, TopologySpreadSpec | None, list[str], list[str], int | None],
) -> PodSpec:
    suffix = "0" if total <= 1 else f"{idx:04d}"
    sel, tols, gang, spread, _aff, _anti, arrival = common
    return PodSpec(
        identity=f"{ns}/{name}-{suffix}",
        declaration=decl_id,
        namespace=ns,
        requests=req,
        limits_ram=limits_ram,
        node_selector=sel,
        tolerations=tols,
        affinity_indices=(),
        anti_affinity_indices=(),
        gpu_devices=gpu_devs,
        gpu_milli=gpu_milli,
        group_name=gang,
        topology_spread=spread,
        arrival=arrival,
    )


def _parse_replicas(raw: object, decl_id: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError(f"{decl_id} has replicas {raw!r}; expected integer >= 1")
    return raw


def _parse_pod_gpu(
    req: ResourceVec, raw_milli: object, has_gpu_devices: bool, decl_id: str
) -> tuple[ResourceVec, int, int]:
    if raw_milli is not None:
        return _apply_gpu_milli(req, raw_milli, decl_id)
    if not has_gpu_devices or req.gpu == 0.0:
        return req, 0, 0
    if abs(req.gpu - math.trunc(req.gpu)) > 1e-9 or req.gpu < 1.0:
        raise ValueError(
            f"{decl_id} has fractional requests.gpu {req.gpu} without gpuMilli on a gpuDevices cluster"
        )
    return req, int(round(req.gpu)), MILLI_PER_GPU


def _apply_gpu_milli(req: ResourceVec, raw_milli: object, decl_id: str) -> tuple[ResourceVec, int, int]:
    if isinstance(raw_milli, bool) or not isinstance(raw_milli, int) or not (1 <= raw_milli <= MILLI_PER_GPU):
        raise ValueError(f"{decl_id} has gpuMilli {raw_milli!r}; expected integer in 1..=1000")
    if req.gpu < 1.0 or abs(req.gpu - math.trunc(req.gpu)) > 1e-9:
        raise ValueError(f"{decl_id} has gpuMilli {raw_milli} with requests.gpu {req.gpu}; expected whole number >= 1")
    devices = int(round(req.gpu))
    updated = ResourceVec(
        cpu=req.cpu,
        ram=req.ram,
        gpu=devices * raw_milli / MILLI_PER_GPU,
        storage=req.storage,
        disk_read=req.disk_read,
        disk_write=req.disk_write,
        net_in=req.net_in,
        net_out=req.net_out,
    )
    return updated, devices, raw_milli


def _parse_limits_ram(raw: object, decl_id: str) -> float | None:
    if raw is None:
        return None
    mapping = require_mapping(raw, f"{decl_id}.limits")
    reject_unknown_keys(mapping, _LIMITS_ALLOWED_KEYS, f"{decl_id}.limits")
    return _opt_qty(mapping, "ram", QuantityContext.MEMORY)


def _compute_packed_ram(
    req_ram: float, limits_ram: float | None, raw_usage: object, mode: str, decl_id: str
) -> tuple[float, str]:
    usage_map = _validate_usage(raw_usage, decl_id)
    if mode == "limit":
        if limits_ram is None:
            return req_ram, f"Warning: {decl_id} has no limits.ram; using requests.ram for --pack-memory-by limit"
        return max(req_ram, limits_ram), ""
    if mode in ("usage-p99", "usage-peak"):
        key = "p99" if mode == "usage-p99" else "peak"
        bucket = usage_map.get(key)
        if isinstance(bucket, Mapping) and bucket.get("ram") is not None:
            return max(req_ram, parse_quantity(bucket["ram"], QuantityContext.MEMORY)), ""
    return req_ram, ""


def _validate_usage(raw_usage: object, decl_id: str) -> Mapping[str, object]:
    if raw_usage is None:
        return {}
    mapping = require_mapping(raw_usage, f"{decl_id}.usage")
    reject_unknown_keys(mapping, _USAGE_ALLOWED_KEYS, f"{decl_id}.usage")
    return mapping


def _parse_spread(raw: object, decl_id: str) -> TopologySpreadSpec | None:
    if raw is None:
        return None
    mapping = require_mapping(raw, f"{decl_id}.topologySpread")
    key = str(mapping.get("topologyKey") or "")
    if not key:
        raise ValueError(f"{decl_id} has empty topologySpread.topologyKey; expected non-empty string")
    max_skew = mapping.get("maxSkew")
    if isinstance(max_skew, bool) or not isinstance(max_skew, int) or max_skew < 0:
        raise ValueError(f"{decl_id} has maxSkew {max_skew!r}; expected integer >= 0")
    return TopologySpreadSpec(max_skew=max_skew, topology_key=key)


def _resolve_affinity_targets(
    raw_pods: list[tuple[PodSpec, list[str], list[str]]]
) -> list[PodSpec]:
    by_decl: dict[str, list[int]] = {}
    by_id: dict[str, int] = {}
    for idx, (pod, _aff, _anti) in enumerate(raw_pods):
        by_decl.setdefault(pod.declaration, []).append(idx)
        by_id[pod.identity] = idx
    anti_pairs: dict[int, set[int]] = {}
    aff_lists: list[tuple[tuple[int, ...], ...]] = []
    for idx, (pod, aff, anti) in enumerate(raw_pods):
        aff_lists.append(tuple(_lookup_target(t, pod.identity, idx, by_decl, by_id) for t in aff))
        for raw_t in anti:
            for other in _lookup_target(raw_t, pod.identity, idx, by_decl, by_id):
                lo, hi = (idx, other) if idx < other else (other, idx)
                anti_pairs.setdefault(lo, set()).add(hi)
    return [
        PodSpec(**{**pod.__dict__, "affinity_indices": aff_lists[i], "anti_affinity_indices": tuple(sorted(anti_pairs.get(i, ())))})
        for i, (pod, _a, _b) in enumerate(raw_pods)
    ]


def _lookup_target(
    target: str, self_id: str, self_idx: int, by_decl: Mapping[str, list[int]], by_id: Mapping[str, int]
) -> tuple[int, ...]:
    if target in by_decl:
        return tuple(i for i in by_decl[target] if i != self_idx)
    if target in by_id:
        other = by_id[target]
        return () if other == self_idx else (other,)
    raise ValueError(
        f"Pod {self_id!r} target {target!r} matches no declaration or Pod; "
        "expected namespace/name or namespace/name-NNNN"
    )


def _parse_taints(raw: object) -> frozenset[str]:
    if not isinstance(raw, list):
        raise ValueError(f"taints is {type(raw).__name__}; expected list")
    return frozenset(str(require_mapping(t, "taint")["key"]) for t in raw)


def _parse_tolerations(raw: object) -> frozenset[str]:
    if not isinstance(raw, list):
        raise ValueError(f"tolerations is {type(raw).__name__}; expected list")
    out: set[str] = set()
    for item in raw:
        out.add(str(item["key"]) if isinstance(item, Mapping) else str(item))
    return frozenset(out)
