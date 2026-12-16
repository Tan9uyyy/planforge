from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from ..core.geometry import euclidean_dist
from ..core.models import (
    FixtureSpec,
    Opening,
    PlacedFixture,
    Room,
    ScoredLayout,
    UtilityPoint,
    WallSide,
)
from ..rules.nfc15100 import ElectricalPlan, generate_kitchen_electrical_plan
from .floorplan_cpsat import (
    AdjacencyRule,
    RoomSpec,
    SolvedFloorplan,
    SolvedRoom,
    solve_floorplan_cpsat,
)
from .generator import generate_valid_layouts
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


def _shared_wall_segment(
    room_a: SolvedRoom, room_b: SolvedRoom
) -> tuple[WallSide, float, WallSide, float, float] | None:
    """Find shared wall between room_a and room_b.

    Returns (wall_a, offset_a, wall_b, offset_b, shared_length) or None if non-adjacent.
    """
    a, b = room_a.rect, room_b.rect
    tol = 1e-4

    # Vertical contact: A on left of B (A.east == B.west)
    if abs(a.x2 - b.x1) <= tol:
        y_start = max(a.y1, b.y1)
        y_end = min(a.y2, b.y2)
        if y_end - y_start > tol:
            return ("east", round(y_start - a.y1, 3), "west", round(y_start - b.y1, 3), round(y_end - y_start, 3))

    # Vertical contact: B on left of A (A.west == B.east)
    if abs(a.x1 - b.x2) <= tol:
        y_start = max(a.y1, b.y1)
        y_end = min(a.y2, b.y2)
        if y_end - y_start > tol:
            return ("west", round(y_start - a.y1, 3), "east", round(y_start - b.y1, 3), round(y_end - y_start, 3))

    # Horizontal contact: A above B (A.south == B.north)
    if abs(a.y2 - b.y1) <= tol:
        x_start = max(a.x1, b.x1)
        x_end = min(a.x2, b.x2)
        if x_end - x_start > tol:
            return ("south", round(x_start - a.x1, 3), "north", round(x_start - b.x1, 3), round(x_end - x_start, 3))

    # Horizontal contact: B above A (A.north == B.south)
    if abs(a.y1 - b.y2) <= tol:
        x_start = max(a.x1, b.x1)
        x_end = min(a.x2, b.x2)
        if x_end - x_start > tol:
            return ("north", round(x_start - a.x1, 3), "south", round(x_start - b.x1, 3), round(x_end - x_start, 3))

    return None


def _exterior_walls(sr: SolvedRoom, building_w: float, building_h: float) -> list[tuple[WallSide, float]]:
    """Return exterior walls of a solved room along with their available length."""
    tol = 1e-4
    r = sr.rect
    walls: list[tuple[WallSide, float]] = []
    if abs(r.y2 - building_h) <= tol:
        walls.append(("south", r.width))
    if abs(r.y1 - 0.0) <= tol:
        walls.append(("north", r.width))
    if abs(r.x1 - 0.0) <= tol:
        walls.append(("west", r.height))
    if abs(r.x2 - building_w) <= tol:
        walls.append(("east", r.height))
    return walls


def build_rooms_with_openings(
    floorplan: SolvedFloorplan,
    adjacencies: list[AdjacencyRule],
) -> dict[str, Room]:
    """Convert CP-SAT solved rooms into local Room models with doors, windows, and risers."""
    by_id = {sr.spec.id: sr for sr in floorplan.rooms}
    openings_map: dict[str, list[Opening]] = {sr.spec.id: [] for sr in floorplan.rooms}
    utilities_map: dict[str, list[UtilityPoint]] = {sr.spec.id: [] for sr in floorplan.rooms}

    # 1. Place interior doors (or wide pass-throughs) on required adjacent walls
    for rule in adjacencies:
        sr_a = by_id.get(rule.room_a)
        sr_b = by_id.get(rule.room_b)
        if not sr_a or not sr_b:
            continue
        contact = _shared_wall_segment(sr_a, sr_b)
        if not contact:
            continue
        wall_a, off_a, wall_b, off_b, shared_len = contact
        # Use wide opening (>= 1.80m) for living-kitchen pass-through, standard 0.90m door otherwise
        is_open_pass = {rule.room_a, rule.room_b} == {"sejour", "cuisine"} and shared_len >= 2.0
        door_w = min(2.0, round(shared_len - 0.20, 2)) if is_open_pass else min(0.90, round(shared_len - 0.10, 2))
        margin = round((shared_len - door_w) / 2.0, 3)

        openings_map[sr_a.spec.id].append(
            Opening(kind="door", wall=wall_a, offset=round(off_a + margin, 3), width=door_w)
        )
        openings_map[sr_b.spec.id].append(
            Opening(kind="door", wall=wall_b, offset=round(off_b + margin, 3), width=door_w)
        )

    # 2. Place exterior windows (preferring South facade) & main entrance door on circulation
    for sr in floorplan.rooms:
        ext = _exterior_walls(sr, floorplan.width_m, floorplan.height_m)
        if not ext:
            continue

        if sr.spec.category == "circulation":
            # Main front door on the first available exterior wall
            entry_wall, wall_len = ext[0]
            door_w = 1.00
            off = round(max(0.20, (wall_len - door_w) / 2.0), 3)
            openings_map[sr.spec.id].append(Opening(kind="door", wall=entry_wall, offset=off, width=door_w))
        elif sr.spec.requires_exterior:
            # Best facade is South if present, otherwise longest exterior wall
            best_wall, wall_len = max(ext, key=lambda item: (item[0] == "south", item[1]))
            win_w = round(min(2.40 if sr.spec.category == "living" else 1.40, wall_len * 0.55), 2)
            off = round((wall_len - win_w) / 2.0, 3)
            sill = 0.0 if sr.spec.category == "living" else 1.00
            openings_map[sr.spec.id].append(
                Opening(kind="window", wall=best_wall, offset=off, width=win_w, sill_height=sill)
            )

    # 3. Place shared plumbing risers in wet rooms closest to the wet-cluster centroid
    wet_rooms = [sr for sr in floorplan.rooms if sr.spec.category == "wet"]
    if wet_rooms:
        cx = sum(sr.rect.center[0] for sr in wet_rooms) / len(wet_rooms)
        cy = sum(sr.rect.center[1] for sr in wet_rooms) / len(wet_rooms)
        for sr in wet_rooms:
            corners = [
                (sr.rect.x1 + 0.15, sr.rect.y1 + 0.15),
                (sr.rect.x2 - 0.15, sr.rect.y1 + 0.15),
                (sr.rect.x1 + 0.15, sr.rect.y2 - 0.15),
                (sr.rect.x2 - 0.15, sr.rect.y2 - 0.15),
            ]
            gx, gy = min(corners, key=lambda pt: euclidean_dist(pt, (cx, cy)))
            utilities_map[sr.spec.id].append(
                UtilityPoint(
                    kind="water_riser",
                    x=round(gx - sr.rect.x1, 3),
                    y=round(gy - sr.rect.y1, 3),
                )
            )

    # 4. Place main electrical panel (GTL) in circulation or utility room
    panel_host = next(
        (sr for sr in floorplan.rooms if sr.spec.category in ("circulation", "utility")),
        floorplan.rooms[0],
    )
    utilities_map[panel_host.spec.id].append(UtilityPoint(kind="electrical_panel", x=0.20, y=0.20))

    rooms: dict[str, Room] = {}
    for sr in floorplan.rooms:
        rooms[sr.spec.id] = Room(
            name=sr.spec.label,
            width=sr.rect.width,
            height=sr.rect.height,
            openings=openings_map[sr.spec.id],
            utilities=utilities_map[sr.spec.id],
        )
    return rooms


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

    # 1. Rooms background & labels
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

    # 2. Interior fixtures & utility points translated into global coordinates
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
            color = "#2563eb" if u.kind == "water_riser" else "#dc2626"
            lines.append(f'<circle cx="{px(ox + u.x)}" cy="{px(oy + u.y)}" r="5" fill="{color}"/>')

        # 3. Doors & windows on room walls
        for op in detail.room.openings:
            stroke = "#f59e0b" if op.kind == "door" else "#0284c7"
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

    # 4. Outer structural perimeter
    lines.append(
        f'<rect x="{px(0)}" y="{px(0)}" width="{fp.width_m * scale}" height="{fp.height_m * scale}" '
        f'fill="none" stroke="#0f172a" stroke-width="5"/>'
    )
    lines.append("</svg>")
    Path(output_path).write_text("\n".join(lines), encoding="utf-8")