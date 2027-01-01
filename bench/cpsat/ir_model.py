"""Data model and eligibility helpers for Kuberina IR v1 CP-SAT instances."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from cpsat.quantity import FLOAT_EPS, MILLI_PER_GPU

DIM_NAMES: tuple[str, ...] = (
    "cpu",
    "ram",
    "gpu",
    "storage",
    "disk_read",
    "disk_write",
    "net_in",
    "net_out",
)

PACK_MEMORY_MODES: frozenset[str] = frozenset({"request", "usage-p99", "usage-peak", "limit"})


@dataclass(frozen=True)
class ResourceVec:
    """Eight-dimensional resource demand vector in IR v1 base units."""

    cpu: float = 0.0
    ram: float = 0.0
    gpu: float = 0.0
    storage: float = 0.0
    disk_read: float = 0.0
    disk_write: float = 0.0
    net_in: float = 0.0
    net_out: float = 0.0

    def as_tuple(self) -> tuple[float, ...]:
        """Return all eight dimensions in canonical `DIM_NAMES` order.

        Example:
            >>> ResourceVec(cpu=2.0, ram=4.0).as_tuple()[:3]
            (2.0, 4.0, 0.0)
        """
        return (
            self.cpu,
            self.ram,
            self.gpu,
            self.storage,
            self.disk_read,
            self.disk_write,
            self.net_in,
            self.net_out,
        )

    def with_ram(self, ram: float) -> ResourceVec:
        """Return a copy of this vector with `ram` replaced.

        Example:
            >>> ResourceVec(cpu=1.0, ram=4.0).with_ram(8.0).ram
            8.0
        """
        return ResourceVec(
            cpu=self.cpu,
            ram=ram,
            gpu=self.gpu,
            storage=self.storage,
            disk_read=self.disk_read,
            disk_write=self.disk_write,
            net_in=self.net_in,
            net_out=self.net_out,
        )


@dataclass(frozen=True)
class CapacityVec:
    """Eight-dimensional node capacity vector; `None` means unconstrained."""

    cpu: float | None = None
    ram: float | None = None
    gpu: float | None = None
    storage: float | None = None
    disk_read: float | None = None
    disk_write: float | None = None
    net_in: float | None = None
    net_out: float | None = None

    def as_tuple(self) -> tuple[float | None, ...]:
        """Return all eight dimensions in canonical `DIM_NAMES` order.

        Example:
            >>> CapacityVec(cpu=8.0, ram=32.0).as_tuple()[:3]
            (8.0, 32.0, None)
        """
        return (
            self.cpu,
            self.ram,
            self.gpu,
            self.storage,
            self.disk_read,
            self.disk_write,
            self.net_in,
            self.net_out,
        )

    def subtract(self, demand: ResourceVec) -> CapacityVec:
        """Subtract `demand` from every constrained dimension.

        Example:
            >>> CapacityVec(cpu=8.0, ram=32.0).subtract(ResourceVec(cpu=1.0, ram=2.0)).cpu
            7.0
        """
        caps = self.as_tuple()
        reqs = demand.as_tuple()
        result = [None if c is None else c - r for c, r in zip(caps, reqs, strict=True)]
        return CapacityVec(*result)

    def scale(self, factor: float) -> CapacityVec:
        """Multiply every constrained dimension by `factor`.

        Example:
            >>> CapacityVec(cpu=10.0, ram=100.0).scale(0.8).cpu
            8.0
        """
        result = [None if c is None else c * factor for c in self.as_tuple()]
        return CapacityVec(*result)


@dataclass(frozen=True)
class NodeSpec:
    """Normalized IR v1 cluster node after Phase 0 DaemonSet subtraction."""

    name: str
    zone: str
    rack: str
    labels: Mapping[str, str]
    taints: frozenset[str]
    net_capacity: CapacityVec
    plan_capacity: CapacityVec
    gpu_devices: int | None


@dataclass(frozen=True)
class TopologySpreadSpec:
    """Pod-level topology spread constraint from IR v1 §3.1.2."""

    max_skew: int
    topology_key: str


@dataclass(frozen=True)
class PodSpec:
    """Normalized unrolled IR v1 Pod with resolved target indices."""

    identity: str
    declaration: str
    namespace: str
    requests: ResourceVec
    limits_ram: float | None
    node_selector: Mapping[str, str]
    tolerations: frozenset[str]
    affinity_indices: tuple[tuple[int, ...], ...]
    anti_affinity_indices: tuple[int, ...]
    gpu_devices: int
    gpu_milli: int
    group_name: str
    topology_spread: TopologySpreadSpec | None
    arrival: int | None


@dataclass(frozen=True)
class PodGroupSpec:
    """Resolved all-or-nothing Pod group (`groups:` or inline `gang:`)."""

    name: str
    pod_indices: tuple[int, ...]
    min_members: int
    colocate: bool
    node_selector: Mapping[str, str]


@dataclass(frozen=True)
class TopologySpreadGroup:
    """Spread group keyed by `(declaration, topology_key)` per IR v1 §3.1.2."""

    declaration: str
    topology_key: str
    max_skew: int
    pod_indices: tuple[int, ...]
    domain_nodes: Mapping[str, tuple[int, ...]]


@dataclass(frozen=True)
class ClusterInstance:
    """Complete immutable IR v1 problem instance ready for CP-SAT solving."""

    nodes: tuple[NodeSpec, ...]
    pods: tuple[PodSpec, ...]
    groups: tuple[PodGroupSpec, ...]
    spread_groups: tuple[TopologySpreadGroup, ...]
    any_limits_ram: bool
    pack_memory_by: str
    headroom_pct: float | None
    warnings: tuple[str, ...] = ()

    def group_by_name(self, name: str) -> PodGroupSpec | None:
        """Return the resolved `PodGroupSpec` named `name`, or `None`.

        Example:
            >>> inst = ClusterInstance((), (), (), (), False, "request", None)
            >>> inst.group_by_name("missing") is None
            True
        """
        for group in self.groups:
            if group.name == name:
                return group
        return None

    def eligible_nodes(
        self,
        pod_idx: int,
        node_subset: tuple[int, ...] | None = None,
        cap_override: Mapping[int, CapacityVec] | None = None,
        card_capacities: Mapping[int, list[int]] | None = None,
    ) -> list[int]:
        """Return node indices that satisfy selector, taint, capacity, and device checks.

        Example:
            >>> node = NodeSpec("n1", "", "", {}, frozenset(), CapacityVec(cpu=4.0), CapacityVec(cpu=4.0), None)
            >>> pod = PodSpec("a/p-0", "a/p", "a", ResourceVec(cpu=2.0), None, {}, frozenset(), (), (), 0, 0, "", None, None)
            >>> ClusterInstance((node,), (pod,), (), (), False, "request", None).eligible_nodes(0)
            [0]
        """
        pod = self.pods[pod_idx]
        group = self.group_by_name(pod.group_name) if pod.group_name else None
        merged = dict(pod.node_selector)
        if group is not None:
            merged.update(group.node_selector)
        candidates = node_subset if node_subset is not None else tuple(range(len(self.nodes)))
        return [
            n
            for n in candidates
            if _node_accepts_pod(
                self.nodes[n],
                pod,
                merged,
                cap_override.get(n) if cap_override else None,
                card_capacities.get(n) if card_capacities else None,
            )
        ]

    def total_gpu_capacity(self) -> float:
        """Return total post-Phase-0 GPU capacity across all nodes.

        Example:
            >>> node = NodeSpec("n1", "", "", {}, frozenset(), CapacityVec(gpu=8.0), CapacityVec(gpu=8.0), 8)
            >>> ClusterInstance((node,), (), (), (), False, "request", None).total_gpu_capacity()
            8.0
        """
        return round(
            sum(node.net_capacity.gpu or 0.0 for node in self.nodes),
            4,
        )


def labels_match(labels: Mapping[str, str], selector: Mapping[str, str]) -> bool:
    """Return True when every key/value in `selector` matches `labels`.

    Example:
        >>> labels_match({"gpu": "h100", "zone": "a"}, {"gpu": "h100"})
        True
    """
    return all(labels.get(key) == value for key, value in selector.items())


def resolve_topology_domain(node: NodeSpec, topology_key: str) -> str:
    """Map `node` to its topology domain string per IR v1 §3.1.2.

    Example:
        >>> node = NodeSpec("n1", "az-1", "", {}, frozenset(), CapacityVec(), CapacityVec(), None)
        >>> resolve_topology_domain(node, "topology.kubernetes.io/zone")
        'az-1'
    """
    if topology_key in ("zone", "topology.kubernetes.io/zone"):
        return node.zone or node.labels.get("topology.kubernetes.io/zone", "")
    if topology_key in ("rack", "topology.kubernetes.io/rack", "kuberina.io/rack"):
        return (
            node.rack
            or node.labels.get("topology.kubernetes.io/rack", "")
            or node.labels.get("kuberina.io/rack", "")
        )
    if topology_key == "kubernetes.io/hostname":
        return node.labels.get("kubernetes.io/hostname", "") or node.name
    return node.labels.get(topology_key, "")


def _node_accepts_pod(
    node: NodeSpec,
    pod: PodSpec,
    selector: Mapping[str, str],
    cap_override: CapacityVec | None,
    cards: list[int] | None,
) -> bool:
    if not labels_match(node.labels, selector):
        return False
    if not node.taints.issubset(pod.tolerations):
        return False
    cap = cap_override if cap_override is not None else node.plan_capacity
    if not _capacity_fits_single(cap, pod.requests):
        return False
    return _cards_accept_pod(node, pod, cards)


def _capacity_fits_single(cap: CapacityVec, req: ResourceVec) -> bool:
    for limit, need in zip(cap.as_tuple(), req.as_tuple(), strict=True):
        if limit is not None and limit < need - FLOAT_EPS:
            return False
    return True


def _cards_accept_pod(node: NodeSpec, pod: PodSpec, cards: list[int] | None) -> bool:
    if pod.gpu_devices == 0 or node.gpu_devices is None:
        return True
    if pod.gpu_devices > node.gpu_devices:
        return False
    if cards is None:
        return pod.gpu_milli <= MILLI_PER_GPU
    usable = sum(1 for free in cards if free >= pod.gpu_milli)
    return usable >= pod.gpu_devices
