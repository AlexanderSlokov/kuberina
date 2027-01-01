"""IR v1 resource quantity parsing and integer scaling for CP-SAT models.

Units follow `docs/references/ir-v1.md` §1 and mirror `engine/src/quantity.rs`:
CPU in cores, RAM and storage in GiB (binary suffixes), and throughput in MB/s
(decimal suffixes).
"""

from __future__ import annotations

import math
from enum import Enum

RESOURCE_SCALE = 1000
MILLI_PER_GPU = 1000
FLOAT_EPS = 1e-9


class QuantityContext(Enum):
    """Select the unit conversion table for a resource quantity."""

    CPU = "cpu"
    MEMORY = "memory"
    THROUGHPUT = "throughput"


_MEMORY_SUFFIXES: tuple[tuple[str, float], ...] = (
    ("Ti", 1024.0),
    ("Gi", 1.0),
    ("Mi", 1.0 / 1024.0),
    ("Ki", 1.0 / (1024.0 * 1024.0)),
)

_THROUGHPUT_SUFFIXES: tuple[tuple[str, float], ...] = (
    ("G", 1000.0),
    ("M", 1.0),
    ("k", 0.001),
)


def parse_quantity(raw: object, ctx: QuantityContext) -> float:
    """Parse a numeric or Kubernetes-suffixed quantity into its IR v1 base unit.

    Example:
        >>> parse_quantity("512Mi", QuantityContext.MEMORY)
        0.5
        >>> parse_quantity("2500m", QuantityContext.CPU)
        2.5
    """
    if isinstance(raw, bool):
        raise ValueError(f"quantity {raw!r} is a bool; expected a non-negative number or string")
    if isinstance(raw, (int, float)):
        return _require_non_negative(float(raw), raw)
    if not isinstance(raw, str):
        raise ValueError(f"quantity {raw!r} has type {type(raw).__name__}; expected number or string")
    return _require_non_negative(_parse_quantity_text(raw.strip(), ctx), raw)


def scale_demand(value: float) -> int:
    """Scale a floating-point demand up to an integer so constraints stay sound.

    Example:
        >>> scale_demand(1.25)
        1250
    """
    return max(0, math.ceil(value * RESOURCE_SCALE - FLOAT_EPS))


def scale_capacity(value: float) -> int:
    """Scale a floating-point capacity down to an integer so constraints stay sound.

    Example:
        >>> scale_capacity(4.0)
        4000
    """
    return max(0, math.floor(value * RESOURCE_SCALE + FLOAT_EPS))


def _require_non_negative(value: float, raw: object) -> float:
    if math.isnan(value) or math.isinf(value) or value < 0.0:
        raise ValueError(f"quantity {raw!r} resolved to {value}; expected a finite value >= 0")
    return value


def _parse_quantity_text(text: str, ctx: QuantityContext) -> float:
    if not text:
        raise ValueError(f"quantity {text!r} is empty; expected a number or suffixed string")
    bare = _try_parse_float(text)
    if bare is not None:
        return bare
    if ctx is QuantityContext.CPU:
        return _parse_cpu_text(text)
    if ctx is QuantityContext.MEMORY:
        return _parse_suffixed(text, _MEMORY_SUFFIXES, "Ki/Mi/Gi/Ti or bare number")
    return _parse_suffixed(text, _THROUGHPUT_SUFFIXES, "k/M/G or bare number")


def _try_parse_float(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _parse_cpu_text(text: str) -> float:
    if not text.endswith("m"):
        raise ValueError(f"CPU quantity {text!r} is invalid; expected a bare number or 'm' suffix")
    return _parse_numeric_prefix(text[:-1], text) / 1000.0


def _parse_suffixed(text: str, table: tuple[tuple[str, float], ...], expected: str) -> float:
    for suffix, multiplier in table:
        if text.endswith(suffix):
            return _parse_numeric_prefix(text[: -len(suffix)], text) * multiplier
    raise ValueError(f"quantity {text!r} has an unrecognized suffix; expected {expected}")


def _parse_numeric_prefix(prefix: str, original: str) -> float:
    value = _try_parse_float(prefix)
    if value is None:
        raise ValueError(f"quantity {original!r} has non-numeric prefix {prefix!r}; expected a number")
    return value
