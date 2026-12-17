from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any, Literal

from ortools.sat.python import cp_model

from ..core.geometry import Rect
from ..core.models import WallSide
from ..rules.plu import effective_cardinal_wall, wall_solar_weights

RoomCategory = Literal["living", "bedroom", "wet", "circulation", "utility"]
AdjacencyRelation = Literal["required", "preferred", "forbidden"]
ConnectionKind = Literal["door", "archway", "sliding", "acoustic_door", "none"]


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
    preferred_orientations: tuple[WallSide, ...] = ()
    avoid_orientations: tuple[WallSide, ...] = ()
    max_aspect_ratio: float = 3.0
    zone: Literal["day", "night", "service", "circulation"] = "day"
    floor_index: int = 0
    target_area_m2: float | None = None
    room_type: str = ""
    corridor_segments: int = 1


@dataclass(frozen=True)
class AdjacencyRule:
    room_a: str
    room_b: str
    min_shared_wall_m: float = 1.0  # Enough for a standard 0.90m doorway
    relation: AdjacencyRelation = "required"
    weight: int = 10
    connection_kind: ConnectionKind = "door"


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
    footprint_voids: list[Rect] = field(default_factory=list)
    variant_id: str = "v1"
    floor_index: int = 0
    composite_groups: dict[str, list[str]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class _FloorModelVars:
    grid_w: int
    grid_h: int
    grid_step_m: float
    building_width_m: float
    building_height_m: float
    floor_index: int
    voids: list[Rect]
    room_specs: list[RoomSpec]
    idx_by_id: dict[str, int]
    x_vars: list[cp_model.IntVar]
    y_vars: list[cp_model.IntVar]
    w_vars: list[cp_model.IntVar]
    h_vars: list[cp_model.IntVar]
    x_end_vars: list[cp_model.IntVar]
    y_end_vars: list[cp_model.IntVar]
    area_vars: list[cp_model.IntVar]
    south_terms: list[cp_model.LinearExprT]
    wet_terms: list[cp_model.LinearExprT]
    day_night_terms: list[cp_model.LinearExprT]
    target_area_terms: list[cp_model.LinearExprT]
    orient_terms: list[cp_model.LinearExprT]
    preferred_adj_terms: list[cp_model.LinearExprT]
    composite_groups: dict[str, list[str]] = field(default_factory=dict)

    def extract(self, solver: cp_model.CpSolver, variant_id: str, obj_score: int) -> SolvedFloorplan:
        solved_rooms: list[SolvedRoom] = []
        for i, spec in enumerate(self.room_specs):
            rx1 = round(solver.value(self.x_vars[i]) * self.grid_step_m, 2)
            ry1 = round(solver.value(self.y_vars[i]) * self.grid_step_m, 2)
            rx2 = round(solver.value(self.x_end_vars[i]) * self.grid_step_m, 2)
            ry2 = round(solver.value(self.y_end_vars[i]) * self.grid_step_m, 2)
            solved_rooms.append(SolvedRoom(spec=spec, rect=Rect(rx1, ry1, rx2, ry2)))

        wet_centers = [r.rect.center for r in solved_rooms if r.spec.category == "wet"]
        span_m = 0.0
        if len(wet_centers) >= 2:
            span_m = round(
                (max(c[0] for c in wet_centers) - min(c[0] for c in wet_centers))
                + (max(c[1] for c in wet_centers) - min(c[1] for c in wet_centers)),
                2,
            )
        return SolvedFloorplan(
            width_m=self.building_width_m,
            height_m=self.building_height_m,
            rooms=solved_rooms,
            objective_score=obj_score,
            wet_cluster_span_m=span_m,
            footprint_voids=self.voids,
            variant_id=variant_id,
            floor_index=self.floor_index,
            composite_groups=dict(self.composite_groups),
        )


def _add_shared_wall_reification(
    model: cp_model.CpModel,
    tag: str,
    x_a: cp_model.IntVar,
    y_a: cp_model.IntVar,
    xe_a: cp_model.IntVar,
    ye_a: cp_model.IntVar,
    x_b: cp_model.IntVar,
    y_b: cp_model.IntVar,
    xe_b: cp_model.IntVar,
    ye_b: cp_model.IntVar,
    min_shared: int,
) -> list[cp_model.IntVar]:
    """Create 4 directional shared-wall bools for two rooms."""
    a_left_b = model.new_bool_var(f"{tag}_al_b")
    b_left_a = model.new_bool_var(f"{tag}_bl_a")
    a_top_b = model.new_bool_var(f"{tag}_at_b")
    b_top_a = model.new_bool_var(f"{tag}_bt_a")

    model.add(xe_a == x_b).only_enforce_if(a_left_b)
    model.add(ye_a - y_b >= min_shared).only_enforce_if(a_left_b)
    model.add(ye_b - y_a >= min_shared).only_enforce_if(a_left_b)

    model.add(xe_b == x_a).only_enforce_if(b_left_a)
    model.add(ye_a - y_b >= min_shared).only_enforce_if(b_left_a)
    model.add(ye_b - y_a >= min_shared).only_enforce_if(b_left_a)

    model.add(ye_a == y_b).only_enforce_if(a_top_b)
    model.add(xe_a - x_b >= min_shared).only_enforce_if(a_top_b)
    model.add(xe_b - x_a >= min_shared).only_enforce_if(a_top_b)

    model.add(ye_b == y_a).only_enforce_if(b_top_a)
    model.add(xe_a - x_b >= min_shared).only_enforce_if(b_top_a)
    model.add(xe_b - x_a >= min_shared).only_enforce_if(b_top_a)

    return [a_left_b, b_left_a, a_top_b, b_top_a]


def _forbid_shared_wall(
    model: cp_model.CpModel,
    tag: str,
    x_a: cp_model.IntVar,
    y_a: cp_model.IntVar,
    xe_a: cp_model.IntVar,
    ye_a: cp_model.IntVar,
    x_b: cp_model.IntVar,
    y_b: cp_model.IntVar,
    xe_b: cp_model.IntVar,
    ye_b: cp_model.IntVar,
    min_shared: int = 1,
) -> None:
    """Enforce that rooms A and B cannot share any wall segment >= min_shared."""
    sep_al = model.new_bool_var(f"{tag}_sep_al")
    sep_bl = model.new_bool_var(f"{tag}_sep_bl")
    sep_at = model.new_bool_var(f"{tag}_sep_at")
    sep_bt = model.new_bool_var(f"{tag}_sep_bt")

    model.add(xe_a <= x_b - 1).only_enforce_if(sep_al)
    model.add(xe_b <= x_a - 1).only_enforce_if(sep_bl)
    model.add(ye_a <= y_b - 1).only_enforce_if(sep_at)
    model.add(ye_b <= y_a - 1).only_enforce_if(sep_bt)

    corner_x1 = model.new_bool_var(f"{tag}_cx1")
    corner_x2 = model.new_bool_var(f"{tag}_cx2")
    model.add(ye_a <= y_b + min_shared - 1).only_enforce_if(corner_x1)
    model.add(ye_b <= y_a + min_shared - 1).only_enforce_if(corner_x2)

    corner_y1 = model.new_bool_var(f"{tag}_cy1")
    corner_y2 = model.new_bool_var(f"{tag}_cy2")
    model.add(xe_a <= x_b + min_shared - 1).only_enforce_if(corner_y1)
    model.add(xe_b <= x_a + min_shared - 1).only_enforce_if(corner_y2)

    no_x_touch = model.new_bool_var(f"{tag}_nxt")
    model.add_bool_or([sep_al, sep_bl, corner_x1, corner_x2]).only_enforce_if(no_x_touch)
    no_y_touch = model.new_bool_var(f"{tag}_nyt")
    model.add_bool_or([sep_at, sep_bt, corner_y1, corner_y2]).only_enforce_if(no_y_touch)
    model.add_bool_and([no_x_touch, no_y_touch])


def _build_floor_cp_model(
    model: cp_model.CpModel,
    prefix: str,
    building_width_m: float,
    building_height_m: float,
    room_specs: list[RoomSpec],
    adjacencies: list[AdjacencyRule],
    grid_step_m: float = 0.50,
    void_rects: list[Rect] | None = None,
    fixed_room_rects: dict[str, Rect] | None = None,
    floor_index: int = 0,
    wet_anchor_xy: tuple[float, float] | None = None,
    north_angle_deg: float = 0.0,
) -> _FloorModelVars | None:
    """Populate CP-SAT variables and constraints for one building floor."""
    grid_w = round(building_width_m / grid_step_m)
    grid_h = round(building_height_m / grid_step_m)
    total_cells = grid_w * grid_h
    cell_area_m2 = grid_step_m * grid_step_m

    voids = list(void_rects or [])
    void_grid_boxes: list[tuple[int, int, int, int, int, int]] = []
    void_cells = 0
    for vr in voids:
        vx1 = max(0, min(grid_w, round(vr.x1 / grid_step_m)))
        vy1 = max(0, min(grid_h, round(vr.y1 / grid_step_m)))
        vx2 = max(0, min(grid_w, round(vr.x2 / grid_step_m)))
        vy2 = max(0, min(grid_h, round(vr.y2 / grid_step_m)))
        vw = vx2 - vx1
        vh = vy2 - vy1
        if vw > 0 and vh > 0:
            void_grid_boxes.append((vx1, vy1, vw, vh, vx2, vy2))
            void_cells += vw * vh

    net_cells = total_cells - void_cells
    if net_cells <= 0 or not room_specs:
        return None

    from dataclasses import replace as _dc_replace

    expanded_specs: list[RoomSpec] = []
    composite_groups: dict[str, list[str]] = {}
    composite_area_bounds: dict[str, tuple[float, float]] = {}
    for spec in room_specs:
        segs = max(1, min(3, getattr(spec, "corridor_segments", 1)))
        if segs == 1:
            expanded_specs.append(spec)
        else:
            seg_ids: list[str] = []
            seg_min_side = max(1.0, min(spec.min_side_m, 1.4))
            seg_min_area = max(1.5, round(spec.min_area_m2 / (segs * 1.4), 2))
            for s_idx in range(segs):
                sid = spec.id if s_idx == 0 else f"{spec.id}__seg{s_idx + 1}"
                slabel = spec.label if s_idx == 0 else f"{spec.label} ({s_idx + 1})"
                seg_ids.append(sid)
                expanded_specs.append(
                    _dc_replace(
                        spec,
                        id=sid,
                        label=slabel,
                        min_area_m2=seg_min_area,
                        max_area_m2=spec.max_area_m2,
                        min_side_m=seg_min_side,
                        requires_exterior=spec.requires_exterior if s_idx == 0 else False,
                        max_aspect_ratio=max(4.5, spec.max_aspect_ratio),
                        target_area_m2=None,
                        corridor_segments=1,
                    )
                )
            composite_groups[spec.id] = seg_ids
            composite_area_bounds[spec.id] = (spec.min_area_m2, spec.max_area_m2)

    idx_by_id = {spec.id: i for i, spec in enumerate(expanded_specs)}
    x_vars, y_vars, w_vars, h_vars = [], [], [], []
    x_end_vars, y_end_vars, area_vars = [], [], []
    x_intervals, y_intervals = [], []
    north_flags, south_flags, west_flags, east_flags = [], [], [], []
    south_widths = []

    fixed_rects = fixed_room_rects or {}

    for i, spec in enumerate(expanded_specs):
        min_side = max(1, round(spec.min_side_m / grid_step_m))
        max_side_w = min(grid_w, round(spec.max_side_m / grid_step_m))
        max_side_h = min(grid_h, round(spec.max_side_m / grid_step_m))
        min_area = max(1, round(spec.min_area_m2 / cell_area_m2))
        max_area = max(min_area, round(spec.max_area_m2 / cell_area_m2))

        x = model.new_int_var(0, max(0, grid_w - min_side), f"{prefix}_x_{i}")
        y = model.new_int_var(0, max(0, grid_h - min_side), f"{prefix}_y_{i}")
        w = model.new_int_var(min_side, max(min_side, max_side_w), f"{prefix}_w_{i}")
        h = model.new_int_var(min_side, max(min_side, max_side_h), f"{prefix}_h_{i}")
        x_end = model.new_int_var(min_side, grid_w, f"{prefix}_xe_{i}")
        y_end = model.new_int_var(min_side, grid_h, f"{prefix}_ye_{i}")
        area = model.new_int_var(min_area, max_area, f"{prefix}_a_{i}")

        x_iv = model.new_interval_var(x, w, x_end, f"{prefix}_xiv_{i}")
        y_iv = model.new_interval_var(y, h, y_end, f"{prefix}_yiv_{i}")
        model.add_multiplication_equality(area, [w, h])

        if spec.id in fixed_rects:
            fr = fixed_rects[spec.id]
            model.add(x == round(fr.x1 / grid_step_m))
            model.add(y == round(fr.y1 / grid_step_m))
            model.add(w == max(1, round(fr.width / grid_step_m)))
            model.add(h == max(1, round(fr.height / grid_step_m)))

        ratio_num = max(2, round(spec.max_aspect_ratio * 2))
        model.add(2 * w <= ratio_num * h)
        model.add(2 * h <= ratio_num * w)

        is_north = model.new_bool_var(f"{prefix}_n_{i}")
        is_south = model.new_bool_var(f"{prefix}_s_{i}")
        is_west = model.new_bool_var(f"{prefix}_w_{i}")
        is_east = model.new_bool_var(f"{prefix}_e_{i}")

        north_sources: list[cp_model.IntVar] = []
        south_sources: list[cp_model.IntVar] = []
        west_sources: list[cp_model.IntVar] = []
        east_sources: list[cp_model.IntVar] = []

        on_b_n = model.new_bool_var(f"{prefix}_bn_{i}")
        model.add(y == 0).only_enforce_if(on_b_n)
        model.add(y != 0).only_enforce_if(on_b_n.negated())
        north_sources.append(on_b_n)

        on_b_s = model.new_bool_var(f"{prefix}_bs_{i}")
        model.add(y_end == grid_h).only_enforce_if(on_b_s)
        model.add(y_end != grid_h).only_enforce_if(on_b_s.negated())
        south_sources.append(on_b_s)

        on_b_w = model.new_bool_var(f"{prefix}_bw_{i}")
        model.add(x == 0).only_enforce_if(on_b_w)
        model.add(x != 0).only_enforce_if(on_b_w.negated())
        west_sources.append(on_b_w)

        on_b_e = model.new_bool_var(f"{prefix}_be_{i}")
        model.add(x_end == grid_w).only_enforce_if(on_b_e)
        model.add(x_end != grid_w).only_enforce_if(on_b_e.negated())
        east_sources.append(on_b_e)

        for v_idx, (vx1, vy1, vw, vh, vx2, vy2) in enumerate(void_grid_boxes):
            vn = model.new_bool_var(f"{prefix}_vn_{i}_{v_idx}")
            model.add(y == vy2).only_enforce_if(vn)
            model.add(x_end >= vx1 + 1).only_enforce_if(vn)
            model.add(vx2 >= x + 1).only_enforce_if(vn)
            north_sources.append(vn)

            vs = model.new_bool_var(f"{prefix}_vs_{i}_{v_idx}")
            model.add(y_end == vy1).only_enforce_if(vs)
            model.add(x_end >= vx1 + 1).only_enforce_if(vs)
            model.add(vx2 >= x + 1).only_enforce_if(vs)
            south_sources.append(vs)

            v_w = model.new_bool_var(f"{prefix}_vw_{i}_{v_idx}")
            model.add(x == vx2).only_enforce_if(v_w)
            model.add(y_end >= vy1 + 1).only_enforce_if(v_w)
            model.add(vy2 >= y + 1).only_enforce_if(v_w)
            west_sources.append(v_w)

            v_e = model.new_bool_var(f"{prefix}_ve_{i}_{v_idx}")
            model.add(x_end == vx1).only_enforce_if(v_e)
            model.add(y_end >= vy1 + 1).only_enforce_if(v_e)
            model.add(vy2 >= y + 1).only_enforce_if(v_e)
            east_sources.append(v_e)

        model.add_max_equality(is_north, north_sources)
        model.add_max_equality(is_south, south_sources)
        model.add_max_equality(is_west, west_sources)
        model.add_max_equality(is_east, east_sources)

        if spec.requires_exterior:
            model.add_bool_or([is_north, is_south, is_west, is_east])

        s_width = model.new_int_var(0, grid_w, f"{prefix}_sw_{i}")
        model.add(s_width == w).only_enforce_if(on_b_s)
        model.add(s_width == 0).only_enforce_if(on_b_s.negated())

        x_vars.append(x)
        y_vars.append(y)
        w_vars.append(w)
        h_vars.append(h)
        x_end_vars.append(x_end)
        y_end_vars.append(y_end)
        area_vars.append(area)
        x_intervals.append(x_iv)
        y_intervals.append(y_iv)
        north_flags.append(is_north)
        south_flags.append(is_south)
        west_flags.append(is_west)
        east_flags.append(is_east)
        south_widths.append(s_width)

    all_x_ivs = list(x_intervals)
    all_y_ivs = list(y_intervals)
    for v_idx, (vx1, vy1, vw, vh, vx2, vy2) in enumerate(void_grid_boxes):
        all_x_ivs.append(model.new_fixed_size_interval_var(vx1, vw, f"{prefix}_vx_{v_idx}"))
        all_y_ivs.append(model.new_fixed_size_interval_var(vy1, vh, f"{prefix}_vy_{v_idx}"))

    model.add_no_overlap_2d(all_x_ivs, all_y_ivs)
    model.add(sum(area_vars) == net_cells)

    for parent_id, seg_ids in composite_groups.items():
        seg_indices = [idx_by_id[sid] for sid in seg_ids]
        min_a, max_a = composite_area_bounds[parent_id]
        min_c = max(1, round(min_a / cell_area_m2))
        max_c = max(min_c, round(max_a / cell_area_m2))
        model.add(sum(area_vars[si] for si in seg_indices) >= min_c)
        model.add(sum(area_vars[si] for si in seg_indices) <= max_c)
        min_conn = max(2, round(1.0 / grid_step_m))
        root_i = seg_indices[0]
        for branch_i in seg_indices[1:]:
            cdirs = _add_shared_wall_reification(
                model,
                f"{prefix}_comp_{parent_id}_{branch_i}",
                x_vars[root_i],
                y_vars[root_i],
                x_end_vars[root_i],
                y_end_vars[root_i],
                x_vars[branch_i],
                y_vars[branch_i],
                x_end_vars[branch_i],
                y_end_vars[branch_i],
                min_shared=min_conn,
            )
            model.add_bool_or(cdirs)

    preferred_adj_terms: list[cp_model.LinearExprT] = []
    for idx, rule in enumerate(adjacencies):
        segs_a = composite_groups.get(rule.room_a, [rule.room_a])
        segs_b = composite_groups.get(rule.room_b, [rule.room_b])
        if not all(sa in idx_by_id for sa in segs_a) or not all(sb in idx_by_id for sb in segs_b):
            continue
        min_shared = max(1, round(rule.min_shared_wall_m / grid_step_m))

        if rule.relation == "forbidden":
            for sa in segs_a:
                for sb in segs_b:
                    a, b = idx_by_id[sa], idx_by_id[sb]
                    _forbid_shared_wall(
                        model,
                        f"{prefix}_forbid_{idx}_{a}_{b}",
                        x_vars[a],
                        y_vars[a],
                        x_end_vars[a],
                        y_end_vars[a],
                        x_vars[b],
                        y_vars[b],
                        x_end_vars[b],
                        y_end_vars[b],
                        min_shared=1,
                    )
        else:
            all_dirs: list[cp_model.IntVar] = []
            for sa in segs_a:
                for sb in segs_b:
                    a, b = idx_by_id[sa], idx_by_id[sb]
                    all_dirs.extend(
                        _add_shared_wall_reification(
                            model,
                            f"{prefix}_adj_{idx}_{a}_{b}",
                            x_vars[a],
                            y_vars[a],
                            x_end_vars[a],
                            y_end_vars[a],
                            x_vars[b],
                            y_vars[b],
                            x_end_vars[b],
                            y_end_vars[b],
                            min_shared=min_shared,
                        )
                    )
            if rule.relation == "required":
                model.add_bool_or(all_dirs)
            else:
                is_adj = model.new_bool_var(f"{prefix}_padj_{idx}")
                model.add_bool_or([*all_dirs, is_adj.negated()])
                preferred_adj_terms.append(rule.weight * is_adj)

    south_terms: list[cp_model.LinearExprT] = []
    orient_terms: list[cp_model.LinearExprT] = []
    target_area_terms: list[cp_model.LinearExprT] = []
    side_flag_map: dict[WallSide, list[cp_model.IntVar]] = {
        "north": north_flags,
        "south": south_flags,
        "west": west_flags,
        "east": east_flags,
    }
    solar_weights = wall_solar_weights(north_angle_deg)
    for i, spec in enumerate(expanded_specs):
        if spec.prefer_south:
            for w_side, sol_w in solar_weights.items():
                if sol_w <= 0.10:
                    continue
                f_score = int(round(15 * sol_w))
                l_score = int(round(4 * sol_w))
                flag = side_flag_map[w_side][i]
                south_terms.append(f_score * flag)
                len_var = w_vars[i] if w_side in ("north", "south") else h_vars[i]
                max_len_g = grid_w if w_side in ("north", "south") else grid_h
                exposed_len = model.new_int_var(0, max_len_g, f"{prefix}_sol_{w_side}_{i}")
                model.add(exposed_len == len_var).only_enforce_if(flag)
                model.add(exposed_len == 0).only_enforce_if(flag.negated())
                south_terms.append(l_score * exposed_len)
        for ori in spec.preferred_orientations:
            eff_ori = effective_cardinal_wall(ori, north_angle_deg)
            orient_terms.append(10 * side_flag_map[eff_ori][i])
        for ori in spec.avoid_orientations:
            eff_ori = effective_cardinal_wall(ori, north_angle_deg)
            orient_terms.append(-10 * side_flag_map[eff_ori][i])
        if spec.target_area_m2 is not None:
            t_cells = round(spec.target_area_m2 / cell_area_m2)
            diff = model.new_int_var(0, net_cells, f"{prefix}_tdiff_{i}")
            model.add_abs_equality(diff, area_vars[i] - t_cells)
            target_area_terms.append(-2 * diff)

    wet_terms: list[cp_model.LinearExprT] = []
    wet_indices = [i for i, spec in enumerate(expanded_specs) if spec.category == "wet"]
    if len(wet_indices) >= 2:
        cx2_vars = [x_vars[i] + x_end_vars[i] for i in wet_indices]
        cy2_vars = [y_vars[i] + y_end_vars[i] for i in wet_indices]
        min_wx = model.new_int_var(0, 2 * grid_w, f"{prefix}_mwx")
        max_wx = model.new_int_var(0, 2 * grid_w, f"{prefix}_xwx")
        min_wy = model.new_int_var(0, 2 * grid_h, f"{prefix}_mwy")
        max_wy = model.new_int_var(0, 2 * grid_h, f"{prefix}_xwy")
        model.add_min_equality(min_wx, cx2_vars)
        model.add_max_equality(max_wx, cx2_vars)
        model.add_min_equality(min_wy, cy2_vars)
        model.add_max_equality(max_wy, cy2_vars)
        wet_terms.append(-3 * ((max_wx - min_wx) + (max_wy - min_wy)))

    if wet_anchor_xy is not None and wet_indices:
        ax2 = round(wet_anchor_xy[0] / grid_step_m * 2)
        ay2 = round(wet_anchor_xy[1] / grid_step_m * 2)
        for wi in wet_indices:
            dx = model.new_int_var(0, 2 * grid_w, f"{prefix}_wax_{wi}")
            dy = model.new_int_var(0, 2 * grid_h, f"{prefix}_way_{wi}")
            model.add_abs_equality(dx, (x_vars[wi] + x_end_vars[wi]) - ax2)
            model.add_abs_equality(dy, (y_vars[wi] + y_end_vars[wi]) - ay2)
            wet_terms.append(-1 * (dx + dy))

    day_night_terms: list[cp_model.LinearExprT] = []
    day_indices = [i for i, s in enumerate(expanded_specs) if s.zone == "day" and s.category == "living"]
    night_indices = [i for i, s in enumerate(expanded_specs) if s.zone == "night" or s.category == "bedroom"]
    if day_indices and night_indices:
        d_ref = day_indices[0]
        for ni in night_indices:
            dx = model.new_int_var(0, 2 * grid_w, f"{prefix}_dnx_{ni}")
            dy = model.new_int_var(0, 2 * grid_h, f"{prefix}_dny_{ni}")
            model.add_abs_equality(dx, (x_vars[d_ref] + x_end_vars[d_ref]) - (x_vars[ni] + x_end_vars[ni]))
            model.add_abs_equality(dy, (y_vars[d_ref] + y_end_vars[d_ref]) - (y_vars[ni] + y_end_vars[ni]))
            day_night_terms.append(1 * (dx + dy))

    return _FloorModelVars(
        grid_w=grid_w,
        grid_h=grid_h,
        grid_step_m=grid_step_m,
        building_width_m=building_width_m,
        building_height_m=building_height_m,
        floor_index=floor_index,
        voids=voids,
        room_specs=expanded_specs,
        idx_by_id=idx_by_id,
        x_vars=x_vars,
        y_vars=y_vars,
        w_vars=w_vars,
        h_vars=h_vars,
        x_end_vars=x_end_vars,
        y_end_vars=y_end_vars,
        area_vars=area_vars,
        south_terms=south_terms,
        wet_terms=wet_terms,
        day_night_terms=day_night_terms,
        target_area_terms=target_area_terms,
        orient_terms=orient_terms,
        preferred_adj_terms=preferred_adj_terms,
        composite_groups=composite_groups,
    )


def solve_floorplan_cpsat(
    building_width_m: float,
    building_height_m: float,
    room_specs: list[RoomSpec],
    adjacencies: list[AdjacencyRule],
    grid_step_m: float = 0.50,
    max_time_seconds: float = 10.0,
    void_rects: list[Rect] | None = None,
    max_variants: int = 1,
    diversity_min_shift_m: float = 1.5,
    fixed_room_rects: dict[str, Rect] | None = None,
    floor_index: int = 0,
    wet_anchor_xy: tuple[float, float] | None = None,
    north_angle_deg: float = 0.0,
) -> list[SolvedFloorplan]:
    """Partition a rectangular or L/U/T building footprint into rooms using OR-Tools CP-SAT."""
    model = cp_model.CpModel()
    fvars = _build_floor_cp_model(
        model=model,
        prefix=f"f{floor_index}",
        building_width_m=building_width_m,
        building_height_m=building_height_m,
        room_specs=room_specs,
        adjacencies=adjacencies,
        grid_step_m=grid_step_m,
        void_rects=void_rects,
        fixed_room_rects=fixed_room_rects,
        floor_index=floor_index,
        wet_anchor_xy=wet_anchor_xy,
        north_angle_deg=north_angle_deg,
    )
    if fvars is None:
        return []

    emphasis_modes = [
        (2, 2, 2, 1),
        (4, 1, 2, 1),
        (1, 4, 2, 1),
        (2, 2, 4, 2),
        (2, 2, 1, 3),
    ]
    shift_2x_cells = max(2, round(diversity_min_shift_m / grid_step_m * 2))
    min_moved_rooms = max(1, min(2, len(fvars.room_specs) // 2))
    fixed_rects = fixed_room_rects or {}

    plans: list[SolvedFloorplan] = []
    seen_rects_sigs: set[tuple[tuple[str, float, float, float, float], ...]] = set()
    solver = cp_model.CpSolver()
    per_solve_time = max(1.0, max_time_seconds / max(1, min(max_variants, 4)))
    deadline = time.monotonic() + max_time_seconds

    for v_idx in range(max_variants * 2):
        if len(plans) >= max_variants:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0.15:
            break

        w_s, w_w, w_dn, w_t = emphasis_modes[v_idx % len(emphasis_modes)]
        obj_expr = (
            w_s * cp_model.LinearExpr.sum(fvars.south_terms)
            + w_w * cp_model.LinearExpr.sum(fvars.wet_terms)
            + w_dn * cp_model.LinearExpr.sum(fvars.day_night_terms)
            + w_t * cp_model.LinearExpr.sum(fvars.target_area_terms)
            + 2 * cp_model.LinearExpr.sum(fvars.orient_terms)
            + 2 * cp_model.LinearExpr.sum(fvars.preferred_adj_terms)
        )
        model.maximize(obj_expr)
        solver.parameters.max_time_in_seconds = min(per_solve_time, remaining)
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break

        plan = fvars.extract(solver, variant_id=f"v{len(plans) + 1}", obj_score=int(solver.objective_value))
        sig = tuple(sorted((r.spec.id, r.rect.x1, r.rect.y1, r.rect.x2, r.rect.y2) for r in plan.rooms))
        if sig not in seen_rects_sigs:
            seen_rects_sigs.add(sig)
            plans.append(plan)

        if max_variants <= 1:
            break

        moved_bools: list[cp_model.IntVar] = []
        for i, spec in enumerate(fvars.room_specs):
            if spec.id in fixed_rects:
                continue
            prev_cx2 = solver.value(fvars.x_vars[i]) + solver.value(fvars.x_end_vars[i])
            prev_cy2 = solver.value(fvars.y_vars[i]) + solver.value(fvars.y_end_vars[i])
            dx = model.new_int_var(0, 2 * fvars.grid_w, f"dvx_{v_idx}_{i}")
            dy = model.new_int_var(0, 2 * fvars.grid_h, f"dvy_{v_idx}_{i}")
            model.add_abs_equality(dx, (fvars.x_vars[i] + fvars.x_end_vars[i]) - prev_cx2)
            model.add_abs_equality(dy, (fvars.y_vars[i] + fvars.y_end_vars[i]) - prev_cy2)
            moved = model.new_bool_var(f"moved_{v_idx}_{i}")
            model.add(dx + dy >= shift_2x_cells).only_enforce_if(moved)
            model.add(dx + dy <= shift_2x_cells - 1).only_enforce_if(moved.negated())
            moved_bools.append(moved)

        if len(moved_bools) >= min_moved_rooms:
            model.add(sum(moved_bools) >= min_moved_rooms)
        else:
            break

    return plans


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
        f'PlanForge — Enveloppe {plan.width_m:.1f}m × {plan.height_m:.1f}m ({plan.variant_id})</text>',
        f'<text x="{margin}" y="46" font-family="sans-serif" font-size="11" fill="#475569">'
        f'Score CP-SAT : {plan.objective_score} | Dispersion réseau eau : {plan.wet_cluster_span_m:.2f} m | Nord ↑ / Sud ↓</text>',
    ]

    for vr in plan.footprint_voids:
        lines.append(
            f'<rect x="{px(vr.x1)}" y="{px(vr.y1)}" width="{vr.width * scale}" height="{vr.height * scale}" '
            f'fill="#e2e8f0" fill-opacity="0.4" stroke="#94a3b8" stroke-dasharray="6,4"/>'
        )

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

    if not plan.footprint_voids:
        lines.append(
            f'<rect x="{px(0)}" y="{px(0)}" width="{plan.width_m * scale}" height="{plan.height_m * scale}" '
            f'fill="none" stroke="#0f172a" stroke-width="5"/>'
        )
    lines.append("</svg>")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
