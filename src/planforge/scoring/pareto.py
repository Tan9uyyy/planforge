from __future__ import annotations

from ..catalog.profiles import PROFILE_CATALOG, WeightProfile
from .engine import ScoredHouse, rerank_houses


def _axis_value(sh: ScoredHouse, axis: str) -> float:
    """Extract numeric objective value to maximize (prefix '-' minimizes)."""
    if axis.startswith("-"):
        return -_axis_value(sh, axis[1:])
    if axis == "cost_eur" and sh.cost_breakdown is not None:
        return float(sh.cost_breakdown.total_eur)
    if axis in sh.domain_scores:
        return float(sh.domain_scores[axis])
    for c in sh.criteria:
        if c.criterion_id == axis:
            return float(c.score)
    return float(sh.total_score)


def compute_pareto_front(
    houses: list[ScoredHouse],
    axes: list[str] | None = None,
) -> list[str]:
    """Return variant_ids of non-dominated houses on the given objectives (and mark pareto_optimal)."""
    obj_axes = axes or ["ergonomics", "bioclimatic", "-cost_eur"]
    pareto_ids: list[str] = []

    for i, h_i in enumerate(houses):
        vals_i = [_axis_value(h_i, ax) for ax in obj_axes]
        dominated = False
        for j, h_j in enumerate(houses):
            if i == j:
                continue
            vals_j = [_axis_value(h_j, ax) for ax in obj_axes]
            if all(vj >= vi - 1e-6 for vj, vi in zip(vals_j, vals_i)) and any(
                vj > vi + 1e-6 for vj, vi in zip(vals_j, vals_i)
            ):
                dominated = True
                break
        h_i.pareto_optimal = not dominated
        if h_i.pareto_optimal:
            pareto_ids.append(h_i.variant_id)

    return pareto_ids


def sensitivity_analysis(
    houses: list[ScoredHouse],
    profiles: list[WeightProfile] | None = None,
) -> dict[str, list[tuple[str, float]]]:
    """Rank all candidate houses under every intention profile to show robustness and trade-offs."""
    prof_list = profiles or list(PROFILE_CATALOG.values())
    results: dict[str, list[tuple[str, float]]] = {}
    for prof in prof_list:
        ranked = rerank_houses(list(houses), prof)
        results[prof.id] = [(h.variant_id, h.total_score) for h in ranked]
    return results
