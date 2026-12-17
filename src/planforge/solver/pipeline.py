from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any, Callable

from ..catalog.profiles import WeightProfile, get_profile
from ..catalog.room_templates import get_room_fixtures
from ..core.geometry import euclidean_dist
from ..core.models import (
    FixtureSpec,
    FloorSpec,
    FootprintSpec,
    HouseProjectSpec,
    Opening,
    Room,
    ScoredLayout,
    UtilityPoint,
    WallSide,
)
from ..rules.nfc15100 import ElectricalPlan, generate_kitchen_electrical_plan
from ..scoring.criteria import evaluate_room_layout
from ..scoring.engine import ScoredHouse, evaluate_house, rerank_houses
from ..scoring.pareto import compute_pareto_front, sensitivity_analysis
from .door_optimizer import optimize_doors_with_furniture
from .floorplan_cpsat import (
    AdjacencyRule,
    RoomSpec,
    SolvedFloorplan,
    SolvedRoom,
    solve_floorplan_cpsat,
)
from .generator import generate_valid_layouts
from .interior_solver import SolverMode, optimize_room
from .multi_story import SolvedHouse, solve_multi_story_house
from .openings import build_rooms_with_openings as _build_rooms_with_openings_v2
from .openings import shared_wall_segment
from .scorer import score_kitchen_layout


@dataclass
class DetailedRoomResult:
    room: Room
    best_layout: ScoredLayout | None = None
    electrical_plan: ElectricalPlan | None = None


@dataclass
class FullHouseResult:
    floorplan: SolvedFloorplan
    detailed_rooms: dict[str, DetailedRoomResult] = field(default_factory=dict)
    total_cable_length_m: float = 0.0


@dataclass
class ExplorationReport:
    project_name: str
    profile: WeightProfile
    variants: list[ScoredHouse] = field(default_factory=list)
    pareto_ids: list[str] = field(default_factory=list)
    sensitivity: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def _shared_wall_segment(
    room_a: SolvedRoom, room_b: SolvedRoom
) -> tuple[WallSide, float, WallSide, float, float] | None:
    return shared_wall_segment(room_a, room_b)


def build_rooms_with_openings(
    floorplan: SolvedFloorplan,
    adjacencies: list[AdjacencyRule],
) -> dict[str, Room]:
    """Convert CP-SAT solved rooms into local Room models with doors, windows, and risers."""
    return _build_rooms_with_openings_v2(floorplan, adjacencies)


def run_full_house_pipeline(
    building_width_m: float,
    building_height_m: float,
    room_specs: list[RoomSpec],
    adjacencies: list[AdjacencyRule],
    fixtures_by_room: dict[str, list[FixtureSpec]],
    grid_step_m: float = 0.50,
) -> FullHouseResult | None:
    """End-to-end pipeline: CP-SAT zoning -> doors/windows -> interior optimization -> NF C 15-100."""
    plans = solve_floorplan_cpsat(
        building_width_m=building_width_m,
        building_height_m=building_height_m,
        room_specs=room_specs,
        adjacencies=adjacencies,
        grid_step_m=grid_step_m,
    )
    if not plans:
        return None

    best_plan = plans[0]
    rooms = build_rooms_with_openings(best_plan, adjacencies)
    detailed: dict[str, DetailedRoomResult] = {}
    total_cable = 0.0

    for sr in best_plan.rooms:
        rid = sr.spec.id
        room = rooms[rid]
        room_fixtures = fixtures_by_room.get(rid, [])

        if rid == "cuisine" and room_fixtures:
            valid = generate_valid_layouts(room, room_fixtures, step=0.30, max_layouts=600)
            scored = sorted(
                (score_kitchen_layout(room, layout) for layout in valid),
                key=lambda s: s.total_score,
                reverse=True,
            )
            best_layout = scored[0] if scored else None
            elec_plan = (
                generate_kitchen_electrical_plan(room, best_layout.placements)
                if best_layout
                else None
            )
            if elec_plan:
                total_cable += elec_plan.estimated_cable_length_m
            detailed[rid] = DetailedRoomResult(
                room=room, best_layout=best_layout, electrical_plan=elec_plan
            )
        else:
            detailed[rid] = DetailedRoomResult(room=room)

    return FullHouseResult(
        floorplan=best_plan,
        detailed_rooms=detailed,
        total_cable_length_m=round(total_cable, 2),
    )


def _footprint_label(fp: FootprintSpec, num_floors: int) -> str:
    shape_names = {
        "rectangle": "Rectangle",
        "l_shape": "Maison en L",
        "u_shape": "Maison en U",
        "t_shape": "Maison en T",
        "custom_voids": "Enveloppe sur mesure",
    }
    base = shape_names.get(fp.shape, fp.shape)
    prefix = f"R+{num_floors - 1} " if num_floors > 1 else ""
    return f"{prefix}{base} {fp.width_m:.0f}×{fp.height_m:.0f}m"


def run_house_exploration(
    project: HouseProjectSpec,
    profile: WeightProfile | None = None,
    max_variants_per_footprint: int = 4,
    mode: SolverMode = "balanced",
    room_top_k: int = 3,
    optimize_doors: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> ExplorationReport:
    """Full combinatorial house exploration across footprints, layouts, and all rooms."""
    log = progress_cb or (lambda _msg: None)
    overrides = dict(project.profile_overrides)
    if project.target_budget_eur is not None and "target_budget_eur" not in overrides:
        overrides["target_budget_eur"] = project.target_budget_eur
    if project.pmr_required and "pmr_required" not in overrides:
        overrides["pmr_required"] = True

    prof = profile or get_profile(project.profile_name, overrides=overrides)
    if not project.floors:
        return ExplorationReport(project_name=project.name, profile=prof)

    # Determine candidate floor stacks to explore
    floor_stacks: list[tuple[str, list[FloorSpec]]] = []
    if len(project.floors) == 1 and len(project.footprints) > 1:
        base_fl = project.floors[0]
        for fp_idx, fp in enumerate(project.footprints):
            fl_copy = FloorSpec(
                floor_index=base_fl.floor_index,
                label=base_fl.label,
                footprint=fp,
                room_specs=base_fl.room_specs,
                adjacencies=base_fl.adjacencies,
                ceiling_height_m=base_fl.ceiling_height_m,
            )
            floor_stacks.append((f"fp{fp_idx + 1}", [fl_copy]))
    else:
        floor_stacks.append(("fp1", project.floors))

    scored_variants: list[ScoredHouse] = []
    variant_counter = 0

    macro_timeout = 6.0 if mode == "fast" else (10.0 if mode == "balanced" else 16.0)
    for fp_tag, stack in floor_stacks:
        fp_label = _footprint_label(stack[0].footprint, len(stack))
        log(f"[1/4] Enveloppe '{fp_label}' : recherche topologique CP-SAT (mode={mode})...")
        t_macro = time.monotonic()
        solved_houses = solve_multi_story_house(
            floors=stack,
            grid_step_m=project.grid_step_m,
            max_variants=max_variants_per_footprint,
            max_time_seconds=macro_timeout,
            north_angle_deg=project.site.north_angle_deg,
        )
        log(f"      -> {len(solved_houses)} variante(s) trouvée(s) en {time.monotonic() - t_macro:.1f}s")

        for local_idx, sh_raw in enumerate(solved_houses, start=1):
            variant_counter += 1
            vid = f"var_{variant_counter}_{fp_tag}"
            sh_raw.variant_id = vid
            log(f"[2/4] Variante {vid} ({local_idx}/{len(solved_houses)}) : agencement intérieur des pièces...")
            t_var = time.monotonic()

            rooms_by_id: dict[str, Room] = {}
            room_layouts: dict[str, list[ScoredLayout]] = {}
            floor_fixtures: dict[str, list[FixtureSpec]] = {}

            for fl_idx, fp_plan in enumerate(sh_raw.floors):
                fl_spec = stack[fl_idx]
                fl_rooms = _build_rooms_with_openings_v2(
                    fp_plan,
                    fl_spec.adjacencies,
                    prefer_open_kitchen=prof.prefer_open_kitchen,
                    pmr_required=prof.pmr_required,
                    north_angle_deg=project.site.north_angle_deg,
                )
                fl_room_id_map: dict[str, str] = {}
                for rid, rm in fl_rooms.items():
                    # Avoid ID collision if same room id appears on multiple floors (e.g. escalier)
                    unique_rid = rid if rid not in rooms_by_id else f"{rid}_f{fl_idx}"
                    rm.id = unique_rid
                    rooms_by_id[unique_rid] = rm
                    fl_room_id_map[rid] = unique_rid

                    custom_fixs = project.fixtures_by_room.get(unique_rid) or project.fixtures_by_room.get(rid)
                    if custom_fixs is not None:
                        fixs = list(custom_fixs)
                    elif "__seg" in rid:
                        # Secondary L/T corridor branch stays clear of extra furniture by default
                        fixs = []
                    else:
                        fixs = get_room_fixtures(rm.room_type, tier="standard", pmr=prof.pmr_required)

                    floor_fixtures[unique_rid] = fixs
                    layouts = optimize_room(
                        room=rm,
                        fixtures=fixs,
                        mode=mode,
                        step_m=project.interior_step_m,
                        top_k=room_top_k,
                        score_fn=evaluate_room_layout,
                    )
                    room_layouts[unique_rid] = layouts

                if optimize_doors:
                    rooms_by_id, room_layouts, _ = optimize_doors_with_furniture(
                        floorplan=fp_plan,
                        rooms_by_id=rooms_by_id,
                        fixtures_by_room=floor_fixtures,
                        room_layouts=room_layouts,
                        mode=mode,
                        interior_step_m=project.interior_step_m,
                        room_top_k=room_top_k,
                        room_id_map=fl_room_id_map,
                    )

            scored_house = evaluate_house(
                variant_id=vid,
                footprint_label=fp_label,
                house=sh_raw,
                rooms_by_id=rooms_by_id,
                room_layouts=room_layouts,
                profile=prof,
                site=project.site,
            )
            scored_variants.append(scored_house)
            log(f"      -> {vid} évaluée ({scored_house.total_score}/100) en {time.monotonic() - t_var:.1f}s")

    log("[3/4] Calcul du front de Pareto et analyse de sensibilité (42 critères)...")

    if scored_variants:
        pareto_ids = compute_pareto_front(
            scored_variants, axes=["ergonomics", "bioclimatic", "-cost_eur"]
        )
        sens = sensitivity_analysis(scored_variants)
        scored_variants = rerank_houses(scored_variants, prof)
    else:
        pareto_ids = []
        sens = {}

    return ExplorationReport(
        project_name=project.name,
        profile=prof,
        variants=scored_variants,
        pareto_ids=pareto_ids,
        sensitivity=sens,
        metadata={
            "mode": mode,
            "variants_evaluated": len(scored_variants),
            "footprints_tested": len(floor_stacks),
        },
    )


def export_full_house_svg(result: FullHouseResult, output_path: str | Path, scale: int = 85) -> None:
    """Render the complete house with solved rooms, doors, windows, fixtures, and utility runs."""
    fp = result.floorplan
    margin = 55
    svg_w = int(fp.width_m * scale + 2 * margin)
    svg_h = int(fp.height_m * scale + 2 * margin + 45)

    def px(val: float) -> float:
        return margin + val * scale

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="{margin}" y="28" font-family="sans-serif" font-size="16" font-weight="bold" fill="#0f172a">'
        f'PlanForge End-to-End — {fp.width_m:.1f}m × {fp.height_m:.1f}m ({fp.width_m * fp.height_m:.0f} m²)</text>',
        f'<text x="{margin}" y="46" font-family="sans-serif" font-size="11" fill="#475569">'
        f'Score CP-SAT : {fp.objective_score} | Dispersion eau : {fp.wet_cluster_span_m:.2f}m | Nord ↑ / Sud ↓</text>',
    ]

    for sr in fp.rooms:
        b = sr.rect
        lines.append(
            f'<rect x="{px(b.x1)}" y="{px(b.y1)}" width="{b.width * scale}" height="{b.height * scale}" '
            f'fill="{sr.spec.color}" stroke="#1e293b" stroke-width="2"/>'
        )
        cx, cy = b.center
        lines.append(
            f'<text x="{px(cx)}" y="{px(cy) - 8}" font-family="sans-serif" font-size="11" font-weight="bold" '
            f'text-anchor="middle" fill="#0f172a">{sr.spec.label}</text>'
        )
        lines.append(
            f'<text x="{px(cx)}" y="{px(cy) + 8}" font-family="sans-serif" font-size="9.5" '
            f'text-anchor="middle" fill="#334155">{sr.area_m2:.1f} m²</text>'
        )

    for sr in fp.rooms:
        detail = result.detailed_rooms.get(sr.spec.id)
        if not detail:
            continue
        ox, oy = sr.rect.x1, sr.rect.y1

        if detail.best_layout:
            for p in detail.best_layout.placements:
                fb = p.body
                lines.append(
                    f'<rect x="{px(ox + fb.x1)}" y="{px(oy + fb.y1)}" '
                    f'width="{fb.width * scale}" height="{fb.height * scale}" '
                    f'fill="{p.spec.color}" stroke="#0f172a" stroke-width="1.2"/>'
                )
                fcx, fcy = fb.center
                lines.append(
                    f'<text x="{px(ox + fcx)}" y="{px(oy + fcy)}" font-family="sans-serif" font-size="8.5" '
                    f'font-weight="bold" text-anchor="middle" dominant-baseline="middle" fill="#0f172a">{p.spec.label}</text>'
                )

        for u in detail.room.utilities:
            color = "#2563eb" if u.kind in ("water_riser", "drain_stack") else "#dc2626"
            lines.append(f'<circle cx="{px(ox + u.x)}" cy="{px(oy + u.y)}" r="5" fill="{color}"/>')

        for op in detail.room.openings:
            stroke = "#f59e0b" if op.is_door_like else "#0284c7"
            if op.wall in ("north", "south"):
                wy = oy if op.wall == "north" else oy + detail.room.height
                lines.append(
                    f'<line x1="{px(ox + op.offset)}" y1="{px(wy)}" '
                    f'x2="{px(ox + op.offset + op.width)}" y2="{px(wy)}" '
                    f'stroke="{stroke}" stroke-width="4.5"/>'
                )
            else:
                wx = ox if op.wall == "west" else ox + detail.room.width
                lines.append(
                    f'<line x1="{px(wx)}" y1="{px(oy + op.offset)}" '
                    f'x2="{px(wx)}" y2="{px(oy + op.offset + op.width)}" '
                    f'stroke="{stroke}" stroke-width="4.5"/>'
                )

    lines.append(
        f'<rect x="{px(0)}" y="{px(0)}" width="{fp.width_m * scale}" height="{fp.height_m * scale}" '
        f'fill="none" stroke="#0f172a" stroke-width="5"/>'
    )
    lines.append("</svg>")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
