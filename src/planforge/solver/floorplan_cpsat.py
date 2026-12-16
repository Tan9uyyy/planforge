from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from ortools.sat.python import cp_model
from ..core.geometry import Rect

RoomCategory = Literal["living", "bedroom", "wet", "circulation", "utility"]


@dataclass(frozen=True)
class RoomSpec:
    id: str
    label: str
    category: RoomCategory
    min_area_m2: float
    max_area_m2: float
    min_side_m: float
    max_side_m: float
    requires_exterior: bool = True
    prefer_south: bool = False
    color: str = "#e2e8f0"


@dataclass(frozen=True)
class AdjacencyRule:
    room_a: str
    room_b: str
    min_shared_wall_m: float = 1.0  # Enough for a standard 0.90m doorway


@dataclass(frozen=True)
class SolvedRoom:
    spec: RoomSpec
    rect: Rect

    @property
    def area_m2(self) -> float:
        return round(self.rect.width * self.rect.height, 2)


@dataclass
class SolvedFloorplan:
    width_m: float
    height_m: float
    rooms: list[SolvedRoom] = field(default_factory=list)
    objective_score: int = 0
    wet_cluster_span_m: float = 0.0


def solve_floorplan_cpsat(
    building_width_m: float,
    building_height_m: float,
    room_specs: list[RoomSpec],
    adjacencies: list[AdjacencyRule],
    grid_step_m: float = 0.50,
    max_time_seconds: float = 10.0,
) -> list[SolvedFloorplan]:
    """Partition a rectangular building footprint into rooms using OR-Tools CP-SAT."""
    grid_w = round(building_width_m / grid_step_m)
    grid_h = round(building_height_m / grid_step_m)
    total_cells = grid_w * grid_h
    cell_area_m2 = grid_step_m * grid_step_m

    model = cp_model.CpModel()
    idx_by_id = {spec.id: i for i, spec in enumerate(room_specs)}

    x_vars, y_vars, w_vars, h_vars = [], [], [], []
    x_end_vars, y_end_vars, area_vars = [], [], []
    x_intervals, y_intervals = [], []
    south_flags, south_widths = [], []

    for i, spec in enumerate(room_specs):
        min_side = max(1, round(spec.min_side_m / grid_step_m))
        max_side_w = min(grid_w, round(spec.max_side_m / grid_step_m))
        max_side_h = min(grid_h, round(spec.max_side_m / grid_step_m))
        min_area = max(1, round(spec.min_area_m2 / cell_area_m2))
        max_area = round(spec.max_area_m2 / cell_area_m2)

        x = model.new_int_var(0, grid_w - min_side, f"x_{i}")
        y = model.new_int_var(0, grid_h - min_side, f"y_{i}")
        w = model.new_int_var(min_side, max_side_w, f"w_{i}")
        h = model.new_int_var(min_side, max_side_h, f"h_{i}")
        x_end = model.new_int_var(min_side, grid_w, f"x_end_{i}")
        y_end = model.new_int_var(min_side, grid_h, f"y_end_{i}")
        area = model.new_int_var(min_area, max_area, f"area_{i}")

        x_iv = model.new_interval_var(x, w, x_end, f"x_iv_{i}")
        y_iv = model.new_interval_var(y, h, y_end, f"y_iv_{i}")
        model.add_multiplication_equality(area, [w, h])

        # Aspect ratio safeguard: avoid overly narrow strips (max 3:1 ratio)
        model.add(w <= 3 * h)
        model.add(h <= 3 * w)

        # Exterior facade detection (Convention: y=0 North, y=grid_h South, x=0 West, x=grid_w East)
        is_north = model.new_bool_var(f"north_{i}")
        is_south = model.new_bool_var(f"south_{i}")
        is_west = model.new_bool_var(f"west_{i}")
        is_east = model.new_bool_var(f"east_{i}")

        model.add(y == 0).only_enforce_if(is_north)
        model.add(y != 0).only_enforce_if(is_north.negated())

        model.add(y_end == grid_h).only_enforce_if(is_south)
        model.add(y_end != grid_h).only_enforce_if(is_south.negated())

        model.add(x == 0).only_enforce_if(is_west)
        model.add(x != 0).only_enforce_if(is_west.negated())

        model.add(x_end == grid_w).only_enforce_if(is_east)
        model.add(x_end != grid_w).only_enforce_if(is_east.negated())

        if spec.requires_exterior:
            model.add_bool_or([is_north, is_south, is_west, is_east])

        # Track South facade width for solar gain optimization
        s_width = model.new_int_var(0, grid_w, f"south_w_{i}")
        model.add(s_width == w).only_enforce_if(is_south)
        model.add(s_width == 0).only_enforce_if(is_south.negated())

        x_vars.append(x)
        y_vars.append(y)
        w_vars.append(w)
        h_vars.append(h)
        x_end_vars.append(x_end)
        y_end_vars.append(y_end)
        area_vars.append(area)
        x_intervals.append(x_iv)
        y_intervals.append(y_iv)
        south_flags.append(is_south)
        south_widths.append(s_width)

    # 1. Exact space-filling tessellation (no overlaps + 100% area coverage = zero gaps)
    model.add_no_overlap_2d(x_intervals, y_intervals)
    model.add(sum(area_vars) == total_cells)

    # 2. Mandatory adjacency constraints (shared wall >= min_shared_wall_m)
    for idx, rule in enumerate(adjacencies):
        a = idx_by_id[rule.room_a]
        b = idx_by_id[rule.room_b]
        min_shared = max(1, round(rule.min_shared_wall_m / grid_step_m))

        a_left_b = model.new_bool_var(f"adj_{idx}_al_b")
        b_left_a = model.new_bool_var(f"adj_{idx}_bl_a")
        a_top_b = model.new_bool_var(f"adj_{idx}_at_b")
        b_top_a = model.new_bool_var(f"adj_{idx}_bt_a")

        # Vertical wall contact: x_end[a] == x[b] and vertical overlap >= min_shared
        model.add(x_end_vars[a] == x_vars[b]).only_enforce_if(a_left_b)
        model.add(y_end_vars[a] - y_vars[b] >= min_shared).only_enforce_if(a_left_b)
        model.add(y_end_vars[b] - y_vars[a] >= min_shared).only_enforce_if(a_left_b)

        model.add(x_end_vars[b] == x_vars[a]).only_enforce_if(b_left_a)
        model.add(y_end_vars[a] - y_vars[b] >= min_shared).only_enforce_if(b_left_a)
        model.add(y_end_vars[b] - y_vars[a] >= min_shared).only_enforce_if(b_left_a)

        # Horizontal wall contact: y_end[a] == y[b] and horizontal overlap >= min_shared
        model.add(y_end_vars[a] == y_vars[b]).only_enforce_if(a_top_b)
        model.add(x_end_vars[a] - x_vars[b] >= min_shared).only_enforce_if(a_top_b)
        model.add(x_end_vars[b] - x_vars[a] >= min_shared).only_enforce_if(a_top_b)

        model.add(y_end_vars[b] == y_vars[a]).only_enforce_if(b_top_a)
        model.add(x_end_vars[a] - x_vars[b] >= min_shared).only_enforce_if(b_top_a)
        model.add(x_end_vars[b] - x_vars[a] >= min_shared).only_enforce_if(b_top_a)

        model.add_bool_or([a_left_b, b_left_a, a_top_b, b_top_a])

    # 3. Multi-criteria objective function
    objective_terms = []

    # 3a. Reward South solar exposure on preferred rooms (living room, kitchen, bedrooms)
    for i, spec in enumerate(room_specs):
        if spec.prefer_south:
            objective_terms.append(15 * south_flags[i])
            objective_terms.append(4 * south_widths[i])

    # 3b. Penalize dispersion of wet rooms (compact plumbing core: EF/ECS + PVC drains)
    wet_indices = [i for i, spec in enumerate(room_specs) if spec.category == "wet"]
    if len(wet_indices) >= 2:
        # Use 2 * center coordinates (x + x_end, y + y_end) to stay in integer arithmetic
        cx2_vars = [x_vars[i] + x_end_vars[i] for i in wet_indices]
        cy2_vars = [y_vars[i] + y_end_vars[i] for i in wet_indices]

        min_wx = model.new_int_var(0, 2 * grid_w, "min_wet_x")
        max_wx = model.new_int_var(0, 2 * grid_w, "max_wet_x")
        min_wy = model.new_int_var(0, 2 * grid_h, "min_wet_y")
        max_wy = model.new_int_var(0, 2 * grid_h, "max_wet_y")

        model.add_min_equality(min_wx, cx2_vars)
        model.add_max_equality(max_wx, cx2_vars)
        model.add_min_equality(min_wy, cy2_vars)
        model.add_max_equality(max_wy, cy2_vars)

        wet_span = (max_wx - min_wx) + (max_wy - min_wy)
        objective_terms.append(-3 * wet_span)

    model.maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    status = solver.solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return []

    solved_rooms: list[SolvedRoom] = []
    for i, spec in enumerate(room_specs):
        rx1 = round(solver.value(x_vars[i]) * grid_step_m, 2)
        ry1 = round(solver.value(y_vars[i]) * grid_step_m, 2)
        rx2 = round(solver.value(x_end_vars[i]) * grid_step_m, 2)
        ry2 = round(solver.value(y_end_vars[i]) * grid_step_m, 2)
        solved_rooms.append(SolvedRoom(spec=spec, rect=Rect(rx1, ry1, rx2, ry2)))

    wet_centers = [r.rect.center for r in solved_rooms if r.spec.category == "wet"]
    span_m = 0.0
    if len(wet_centers) >= 2:
        span_m = round(
            (max(c[0] for c in wet_centers) - min(c[0] for c in wet_centers))
            + (max(c[1] for c in wet_centers) - min(c[1] for c in wet_centers)),
            2,
        )

    return [
        SolvedFloorplan(
            width_m=building_width_m,
            height_m=building_height_m,
            rooms=solved_rooms,
            objective_score=int(solver.objective_value),
            wet_cluster_span_m=span_m,
        )
    ]


def export_floorplan_svg(plan: SolvedFloorplan, output_path: str | Path, scale: int = 75) -> None:
    """Render a full-floor architectural zoning plan as SVG."""
    margin = 55
    svg_w = int(plan.width_m * scale + 2 * margin)
    svg_h = int(plan.height_m * scale + 2 * margin + 45)

    def px(val: float) -> float:
        return margin + val * scale

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="{margin}" y="28" font-family="sans-serif" font-size="16" font-weight="bold" fill="#0f172a">'
        f'PlanForge — Enveloppe {plan.width_m:.1f}m × {plan.height_m:.1f}m ({plan.width_m * plan.height_m:.0f} m²)</text>',
        f'<text x="{margin}" y="46" font-family="sans-serif" font-size="11" fill="#475569">'
        f'Score CP-SAT : {plan.objective_score} | Dispersion réseau eau : {plan.wet_cluster_span_m:.2f} m | Nord ↑ / Sud ↓</text>',
    ]

    for r in plan.rooms:
        b = r.rect
        lines.append(
            f'<rect x="{px(b.x1)}" y="{px(b.y1)}" width="{b.width * scale}" height="{b.height * scale}" '
            f'fill="{r.spec.color}" stroke="#1e293b" stroke-width="2.5"/>'
        )
        cx, cy = b.center
        lines.append(
            f'<text x="{px(cx)}" y="{px(cy) - 7}" font-family="sans-serif" font-size="12" font-weight="bold" '
            f'text-anchor="middle" fill="#0f172a">{r.spec.label}</text>'
        )
        lines.append(
            f'<text x="{px(cx)}" y="{px(cy) + 10}" font-family="sans-serif" font-size="10" '
            f'text-anchor="middle" fill="#334155">{r.area_m2:.1f} m² ({b.width:.1f}×{b.height:.1f}m)</text>'
        )

    # Outer load-bearing envelope
    lines.append(
        f'<rect x="{px(0)}" y="{px(0)}" width="{plan.width_m * scale}" height="{plan.height_m * scale}" '
        f'fill="none" stroke="#0f172a" stroke-width="5"/>'
    )
    lines.append("</svg>")
    Path(output_path).write_text("\n".join(lines), encoding="utf-8")