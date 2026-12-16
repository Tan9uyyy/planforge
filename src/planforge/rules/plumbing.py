from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..core.geometry import manhattan_dist
from ..core.models import PlacedFixture, Room


@dataclass(frozen=True)
class PlumbingRun:
    fixture_id: str
    kind: Literal["supply", "drain"]
    length_m: float
    slope_ok: bool = True
    note: str = ""


@dataclass
class PlumbingPlan:
    room_name: str
    runs: list[PlumbingRun] = field(default_factory=list)
    total_supply_m: float = 0.0
    total_drain_m: float = 0.0
    max_hot_wait_s: float = 0.0
    compliant: bool = True
    score: float = 100.0
    warnings: list[str] = field(default_factory=list)


@dataclass
class HousePlumbingReport:
    room_plans: dict[str, PlumbingPlan] = field(default_factory=dict)
    total_supply_m: float = 0.0
    total_drain_m: float = 0.0
    wet_cluster_span_m: float = 0.0
    wet_vertical_alignment_m: float = 0.0
    max_hot_wait_s: float = 0.0
    compliant: bool = True
    score: float = 100.0
    warnings: list[str] = field(default_factory=list)


def generate_room_plumbing_plan(
    room: Room,
    placements: list[PlacedFixture],
) -> PlumbingPlan:
    """Compute EF/ECS supply and PVC drain runs, gravity slope feasibility, and hot-water wait time."""
    wet_items = [p for p in placements if p.spec.requires_water or p.spec.requires_drain]
    if not wet_items:
        return PlumbingPlan(room_name=room.name, score=100.0)

    risers = [u for u in room.utilities if u.kind in ("water_riser", "drain_stack")]
    riser_xy = (risers[0].x, risers[0].y) if risers else (0.15, 0.15)

    runs: list[PlumbingRun] = []
    warnings: list[str] = []
    total_supply = 0.0
    total_drain = 0.0
    max_hot_len = 0.0

    for p in wet_items:
        dist = round(manhattan_dist(riser_xy, p.body.center), 2)
        if p.spec.requires_water:
            # Cold + hot (most fixtures except WC/cold-only dishwasher)
            is_cold_only = p.spec.category == "wc" or p.spec.id in ("frigo_americain", "lave_linge", "lave_vaisselle")
            supply_len = dist if is_cold_only else round(dist * 2.0, 2)
            total_supply += supply_len
            if not is_cold_only:
                max_hot_len = max(max_hot_len, dist)
            runs.append(PlumbingRun(p.spec.id, "supply", supply_len, True))

        if p.spec.requires_drain:
            # DTU 60.11: WC Ø100 drain ideally <= 3.5m from stack to maintain 1.5-2cm/m slope in floor screed
            is_wc = p.spec.category == "wc"
            max_drain = 3.5 if is_wc else 5.5
            slope_ok = dist <= max_drain
            if not slope_ok:
                warnings.append(
                    f"Plomberie {room.name}: {p.spec.label} à {dist:.1f}m de la chute PVC (max conseillé {max_drain:.1f}m pour pente 2cm/m)."
                )
            total_drain += dist
            runs.append(PlumbingRun(p.spec.id, "drain", dist, slope_ok))

    # ~0.8s per meter of Ø12/16 PEX pipe + 2s purge
    hot_wait_s = round(max_hot_len * 0.8 + (1.5 if max_hot_len > 0 else 0.0), 1)
    penalty = len(warnings) * 20.0 + max(0.0, total_drain - 4.0) * 4.0
    score = max(0.0, min(100.0, 100.0 - penalty))

    return PlumbingPlan(
        room_name=room.name,
        runs=runs,
        total_supply_m=round(total_supply, 2),
        total_drain_m=round(total_drain, 2),
        max_hot_wait_s=hot_wait_s,
        compliant=len(warnings) == 0,
        score=round(score, 1),
        warnings=warnings,
    )


def compile_house_plumbing_plan(
    room_plans: dict[str, PlumbingPlan],
    wet_cluster_span_m: float = 0.0,
    wet_vertical_alignment_m: float = 0.0,
) -> HousePlumbingReport:
    """Aggregate room plumbing runs and macro wet-core compactness into a house report."""
    total_supply = round(sum(p.total_supply_m for p in room_plans.values()) + wet_cluster_span_m * 1.5, 2)
    total_drain = round(sum(p.total_drain_m for p in room_plans.values()) + wet_cluster_span_m, 2)
    max_wait = max((p.max_hot_wait_s for p in room_plans.values()), default=0.0)
    warnings = [w for p in room_plans.values() for w in p.warnings]

    if room_plans:
        avg_room_score = sum(p.score for p in room_plans.values()) / len(room_plans)
    else:
        avg_room_score = 100.0
    macro_penalty = max(0.0, wet_cluster_span_m - 4.0) * 5.0 + wet_vertical_alignment_m * 4.0
    score = max(0.0, min(100.0, avg_room_score - macro_penalty))

    return HousePlumbingReport(
        room_plans=room_plans,
        total_supply_m=total_supply,
        total_drain_m=total_drain,
        wet_cluster_span_m=wet_cluster_span_m,
        wet_vertical_alignment_m=wet_vertical_alignment_m,
        max_hot_wait_s=round(max_wait, 1),
        compliant=len(warnings) == 0,
        score=round(score, 1),
        warnings=warnings,
    )
