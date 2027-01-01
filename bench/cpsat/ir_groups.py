"""Group, spread-group, and YAML mapping validation helpers for IR v1 parsing."""

from __future__ import annotations

from collections.abc import Mapping

from cpsat.ir_model import (
    NodeSpec,
    PodGroupSpec,
    PodSpec,
    TopologySpreadGroup,
    resolve_topology_domain,
)


def resolve_groups(pods: list[PodSpec], raw_groups: object) -> list[PodGroupSpec]:
    """Resolve explicit `groups:` and inline `gang:` shorthands per IR v1 §3.2.

    Example:
        groups = resolve_groups(pods, work_doc.get("groups") or [])
    """
    if not isinstance(raw_groups, list):
        raise ValueError(f"groups is {type(raw_groups).__name__}; expected list")
    by_decl: dict[str, list[int]] = {}
    for idx, pod in enumerate(pods):
        by_decl.setdefault(pod.declaration, []).append(idx)
    groups, explicit_names, claimed = _resolve_explicit_groups(pods, raw_groups, by_decl)
    groups.extend(_resolve_inline_groups(pods, explicit_names, claimed))
    return sorted(groups, key=lambda g: g.name)


def attach_group_names(pods: list[PodSpec], groups: list[PodGroupSpec]) -> list[PodSpec]:
    """Return Pods with `group_name` populated from resolved `groups`.

    Example:
        updated = attach_group_names(pods, groups)
    """
    owner: dict[int, str] = {}
    for group in groups:
        for idx in group.pod_indices:
            owner[idx] = group.name
    return [PodSpec(**{**pod.__dict__, "group_name": owner.get(i, "")}) for i, pod in enumerate(pods)]


def build_spread_groups(
    nodes: list[NodeSpec], pods: list[PodSpec]
) -> list[TopologySpreadGroup]:
    """Group Pods carrying `topologySpread` by `(declaration, topologyKey)`.

    Example:
        spreads = build_spread_groups(nodes, pods)
    """
    by_key: dict[tuple[str, str], tuple[int, list[int]]] = {}
    for idx, pod in enumerate(pods):
        if pod.topology_spread is None:
            continue
        key = (pod.declaration, pod.topology_spread.topology_key)
        entry = by_key.setdefault(key, (pod.topology_spread.max_skew, []))
        entry[1].append(idx)
    return [
        TopologySpreadGroup(decl, tkey, skew, tuple(p_ids), _domain_node_map(nodes, tkey))
        for (decl, tkey), (skew, p_ids) in sorted(by_key.items())
    ]


def parse_str_map(raw: object, context: str) -> dict[str, str]:
    """Validate and copy a YAML mapping into `dict[str, str]`.

    Example:
        >>> parse_str_map({"gpu": "h100"}, "node.labels")
        {'gpu': 'h100'}
    """
    mapping = require_mapping(raw, context)
    return {str(k): str(v) for k, v in mapping.items()}


def require_mapping(raw: object, context: str) -> Mapping[str, object]:
    """Validate that `raw` is a YAML mapping or raise `ValueError`.

    Example:
        >>> dict(require_mapping({"a": 1}, "test"))
        {'a': 1}
    """
    if not isinstance(raw, Mapping):
        raise ValueError(f"{context} is {type(raw).__name__}; expected YAML mapping")
    return raw


def reject_unknown_keys(mapping: Mapping[str, object], allowed: frozenset[str], context: str) -> None:
    """Reject any key outside `allowed` with an error naming the key.

    Example:
        >>> reject_unknown_keys({"ram": "1Gi"}, frozenset({"ram"}), "limits")
    """
    for key in mapping:
        if str(key) not in allowed:
            raise ValueError(
                f"unknown field {key!r} in {context}; expected one of {sorted(allowed)}"
            )


def _resolve_explicit_groups(
    pods: list[PodSpec], raw_groups: list[object], by_decl: Mapping[str, list[int]]
) -> tuple[list[PodGroupSpec], set[str], dict[int, str]]:
    groups: list[PodGroupSpec] = []
    explicit_names: set[str] = set()
    claimed: dict[int, str] = {}
    for raw in raw_groups:
        g = _parse_one_explicit_group(pods, require_mapping(raw, "group"), by_decl, explicit_names, claimed)
        groups.append(g)
    return groups, explicit_names, claimed


def _parse_one_explicit_group(
    pods: list[PodSpec],
    mapping: Mapping[str, object],
    by_decl: Mapping[str, list[int]],
    explicit_names: set[str],
    claimed: dict[int, str],
) -> PodGroupSpec:
    name = str(mapping.get("name") or "")
    if not name or name in explicit_names:
        raise ValueError(f"group name {name!r} is empty or duplicated; expected unique non-empty name")
    explicit_names.add(name)
    member_indices = _resolve_group_member_indices(name, mapping.get("members") or [], by_decl)
    sel = parse_str_map(mapping.get("nodeSelector") or {}, f"group {name}.nodeSelector")
    _check_group_claim_and_selectors(name, member_indices, pods, sel, claimed)
    raw_min = mapping.get("min_members")
    min_m = len(member_indices) if raw_min is None else int(raw_min)
    if not (1 <= min_m <= len(member_indices)):
        raise ValueError(f"group {name!r} has min_members {min_m}; expected integer in 1..={len(member_indices)}")
    return PodGroupSpec(name, tuple(member_indices), min_m, bool(mapping.get("colocate", False)), sel)


def _resolve_group_member_indices(
    name: str, raw_members: object, by_decl: Mapping[str, list[int]]
) -> list[int]:
    if not isinstance(raw_members, list):
        raise ValueError(f"group {name!r} members must be a list")
    indices: list[int] = []
    seen: set[int] = set()
    for member in raw_members:
        key = str(member)
        if key not in by_decl:
            raise ValueError(f"group {name!r} member {key!r} matches no declaration; expected namespace/name")
        for idx in by_decl[key]:
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)
    if not indices:
        raise ValueError(f"group {name!r} resolved to 0 Pods; expected at least 1 member")
    return indices


def _check_group_claim_and_selectors(
    name: str, indices: list[int], pods: list[PodSpec], sel: Mapping[str, str], claimed: dict[int, str]
) -> None:
    for idx in indices:
        if idx in claimed:
            raise ValueError(f"Pod {pods[idx].identity!r} belongs to both {claimed[idx]!r} and {name!r}")
        for key, want in sel.items():
            got = pods[idx].node_selector.get(key)
            if got is not None and got != want:
                raise ValueError(
                    f"Pod {pods[idx].identity!r} conflicts with group {name!r} on {key!r}: {got!r} != {want!r}"
                )
        claimed[idx] = name


def _resolve_inline_groups(
    pods: list[PodSpec], explicit_names: set[str], claimed: dict[int, str]
) -> list[PodGroupSpec]:
    inline: dict[str, list[int]] = {}
    for idx, pod in enumerate(pods):
        if not pod.group_name:
            continue
        if idx in claimed and claimed[idx] != pod.group_name:
            raise ValueError(f"Pod {pod.identity!r} is in both group {claimed[idx]!r} and gang {pod.group_name!r}")
        if idx in claimed or pod.group_name in explicit_names:
            continue
        claimed[idx] = pod.group_name
        inline.setdefault(pod.group_name, []).append(idx)
    return [PodGroupSpec(name, tuple(ids), len(ids), False, {}) for name, ids in inline.items()]


def _domain_node_map(nodes: list[NodeSpec], topology_key: str) -> dict[str, tuple[int, ...]]:
    domains: dict[str, list[int]] = {}
    for idx, node in enumerate(nodes):
        dom = resolve_topology_domain(node, topology_key)
        if dom:
            domains.setdefault(dom, []).append(idx)
    return {dom: tuple(ids) for dom, ids in sorted(domains.items())}
