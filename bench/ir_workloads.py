"""Read Kuberina IR v1 resource blocks and workloads documents for benchmark proofs.

Used by `bench/mathematical_proof.py` after the independent verifier moved to Go
(`cli/internal/check`).
"""


def _as_float(value, dimension):
    """Coerce one IR quantity to a float, naming it if the shape is wrong."""
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"resource dimension {dimension!r} must be a number, got {value!r}; "
            "expected a numeric IR value"
        ) from None


def flatten_resources(block):
    """Project a Kuberina IR resource block onto the flat 8-dimension vector.

    Example:
        >>> flatten_resources({"cpu": 4.0, "network": {"in": 500.0}})
        {'cpu': 4.0, 'net_in': 500.0}
    """
    disk = block.get("disk") or {}
    network = block.get("network") or {}
    sources = (
        ("cpu", block.get("cpu")),
        ("ram", block.get("ram")),
        ("gpu", block.get("gpu")),
        ("storage", block.get("storage")),
        ("disk_read", disk.get("read")),
        ("disk_write", disk.get("write")),
        ("net_in", network.get("in")),
        ("net_out", network.get("out")),
    )
    return {r: _as_float(v, r) for r, v in sources if v is not None}


def replica_name(name, index, total):
    """Name one unrolled replica (ir-v1.md §3.1).

    Example:
        >>> replica_name("worker", 3, 18)
        'worker-0003'
    """
    return f"{name}-0" if total <= 1 else f"{name}-{index:04d}"


def unroll_workloads(workloads):
    """Turn every declaration into one pod dict per replica, in document order.

    Example:
        >>> unroll_workloads({"namespaces": {"ai": [{"name": "web"}]}})[0]["identity"]
        'ai/web-0'
    """
    pods = []
    for namespace in sorted(workloads.get("namespaces") or {}):
        for declaration in workloads["namespaces"][namespace]:
            pods.extend(_replicas_of(namespace, declaration))
    return pods


def _replicas_of(namespace, declaration):
    """The unrolled pods of one declaration."""
    total = max(int(declaration.get("replicas", 1)), 1)
    requests = flatten_resources(declaration.get("requests") or {})
    name = f"{namespace}/{declaration['name']}"
    device_fields = _gpu_device_fields(name, declaration.get("gpuMilli"), requests)
    return [
        {
            "identity": f"{namespace}/{replica_name(declaration['name'], i, total)}",
            "declaration": name,
            "requests": requests,
            **device_fields,
            **({"arrival": declaration["arrival"]} if "arrival" in declaration else {}),
            "nodeSelector": declaration.get("nodeSelector") or {},
            "affinity": list(declaration.get("affinity") or []),
            "antiAffinity": list(declaration.get("antiAffinity") or []),
            **(
                {"topologySpread": declaration["topologySpread"]}
                if declaration.get("topologySpread")
                else {}
            ),
        }
        for i in range(total)
    ]


def _gpu_device_fields(declaration, gpu_milli, requests):
    """Read `gpuMilli` (ir-v1.md §3.4) and rewrite `requests["gpu"]` to the aggregate."""
    if gpu_milli is None:
        return {}
    if not isinstance(gpu_milli, int) or not 1 <= gpu_milli <= 1000:
        raise ValueError(
            f"{declaration} has gpuMilli: {gpu_milli!r}; expected an integer in 1..=1000"
        )
    devices = requests.get("gpu", 0.0)
    if devices < 1 or devices != int(devices):
        raise ValueError(
            f"{declaration} has gpuMilli with requests.gpu: {devices!r}; "
            "expected a whole number of devices, at least 1"
        )
    requests["gpu"] = int(devices) * gpu_milli / 1000
    return {"gpuDevices": int(devices), "gpuMilli": gpu_milli}
