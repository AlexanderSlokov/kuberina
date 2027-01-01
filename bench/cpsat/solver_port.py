"""Thin wrapper around Google OR-Tools CP-SAT and process peak RSS tracking."""

from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from ortools.sat.python import cp_model

VarLike = cp_model.IntVar
ExprLike = cp_model.LinearExprT


@dataclass(frozen=True)
class TrajectoryPoint:
    """One incumbent objective value recorded during CP-SAT search."""

    elapsed_seconds: float
    objective: float
    best_bound: float


@dataclass(frozen=True)
class SolverOutcome:
    """Summary metrics returned by one CP-SAT solve call."""

    status: str
    feasible: bool
    optimal: bool
    objective: float | None
    best_bound: float | None
    mip_gap_pct: float | None
    wall_seconds: float
    num_booleans: int
    num_branches: int
    num_conflicts: int
    peak_rss_mb: float
    trajectory: list[TrajectoryPoint]


class _TrajectoryCallback(cp_model.CpSolverSolutionCallback):
    """Record incumbent objective and bound timestamps as CP-SAT improves."""

    def __init__(self, start_time: float) -> None:
        super().__init__()
        self._start_time = start_time
        self.points: list[TrajectoryPoint] = []

    def on_solution_callback(self) -> None:
        elapsed = round(time.perf_counter() - self._start_time, 4)
        self.points.append(
            TrajectoryPoint(
                elapsed_seconds=elapsed,
                objective=float(self.objective_value),
                best_bound=float(self.best_objective_bound),
            )
        )


def process_peak_rss_mb() -> float:
    """Return peak resident memory usage of the current process in MiB.

    Example:
        >>> process_peak_rss_mb() > 0.0
        True
    """
    if sys.platform == "win32":
        return _windows_peak_rss_mb()
    return _posix_peak_rss_mb()


def _windows_peak_rss_mb() -> float:
    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    # WHY explicit argtypes/restype: 64-bit pseudo-handle -1 is truncated without c_void_p.
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    handle = kernel32.GetCurrentProcess()
    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb) == 0:
        return 0.0
    return round(counters.PeakWorkingSetSize / (1024.0 * 1024.0), 2)


def _posix_peak_rss_mb() -> float:
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
    return round(peak / divisor, 2)


class CpSatPort:
    """Project-owned facade over `ortools.sat.python.cp_model`.

    Example:
        >>> port = CpSatPort()
        >>> x = port.new_bool_var("x")
        >>> port.minimize(x)
        >>> outcome, value_of = port.solve(1.0, 1, 42)
        >>> (outcome.optimal, value_of(x))
        (True, 0)
    """

    def __init__(self) -> None:
        self._model = cp_model.CpModel()
        self.num_vars = 0
        self.num_constraints = 0

    def new_bool_var(self, name: str) -> VarLike:
        """Create and count a Boolean decision variable."""
        self.num_vars += 1
        return self._model.new_bool_var(name)

    def new_int_var(self, lb: int, ub: int, name: str) -> VarLike:
        """Create and count a bounded integer decision variable."""
        self.num_vars += 1
        return self._model.new_int_var(lb, ub, name)

    def add(self, expr: cp_model.BoundedLinearExpression) -> None:
        """Add and count a linear constraint."""
        self.num_constraints += 1
        self._model.add(expr)

    def minimize(self, expr: ExprLike) -> None:
        """Set the linear objective to minimize."""
        self._model.minimize(expr)

    def add_hint(self, var: VarLike, value: int) -> None:
        """Supply a warm-start hint value for `var`."""
        self._model.add_hint(var, value)

    def solve(
        self, time_limit_s: float, num_workers: int, random_seed: int
    ) -> tuple[SolverOutcome, Callable[[VarLike], int]]:
        """Run CP-SAT with fixed thread count, wall-clock limit, and seed."""
        solver = _configure_solver(time_limit_s, num_workers, random_seed)
        start = time.perf_counter()
        callback = _TrajectoryCallback(start)
        status = solver.solve(self._model, callback)
        wall = round(time.perf_counter() - start, 4)
        outcome = _build_outcome(solver, status, wall, callback.points)
        return outcome, lambda var: int(solver.value(var))


def _configure_solver(time_limit_s: float, num_workers: int, random_seed: int) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.01, float(time_limit_s))
    solver.parameters.num_search_workers = max(1, int(num_workers))
    solver.parameters.random_seed = int(random_seed)
    return solver


def _build_outcome(
    solver: cp_model.CpSolver,
    status: int,
    wall_seconds: float,
    trajectory: list[TrajectoryPoint],
) -> SolverOutcome:
    name = solver.status_name(status)
    optimal = status == cp_model.OPTIMAL
    feasible = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    obj = float(solver.objective_value) if feasible else None
    bound = float(solver.best_objective_bound) if status != cp_model.INFEASIBLE else None
    gap = _compute_gap_pct(obj, bound)
    return SolverOutcome(
        status=name,
        feasible=feasible,
        optimal=optimal,
        objective=obj,
        best_bound=bound,
        mip_gap_pct=gap,
        wall_seconds=wall_seconds,
        num_booleans=int(solver.num_booleans),
        num_branches=int(solver.num_branches),
        num_conflicts=int(solver.num_conflicts),
        peak_rss_mb=process_peak_rss_mb(),
        trajectory=trajectory,
    )


def _compute_gap_pct(objective: float | None, bound: float | None) -> float | None:
    if objective is None or bound is None:
        return None
    denom = max(1.0, abs(objective))
    return round(100.0 * abs(objective - bound) / denom, 4)
