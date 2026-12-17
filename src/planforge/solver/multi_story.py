from __future__ import annotations

from dataclasses import dataclass, field
import time

from ortools.sat.python import cp_model

from ..core.geometry import Rect, euclidean_dist
from ..core.models import FloorSpec
from .floorplan_cpsat import (
    SolvedFloorplan,
    _FloorModelVars,
    _build_floor_cp_model,
    solve_floorplan_cpsat,
)


@dataclass
class SolvedHouse:
    floors: list[SolvedFloorplan] = field(default_factory=list)
    stair_rect: Rect | None = None
    wet_vertical_alignment_m: float = 0.0
    variant_id: str = "v1"

    @property
    def total_area_m2(self) -> float:
        return round(sum(r.area_m2 for fp in self.floors for r in fp.rooms), 2)

    @property
    def objective_score(self) -> int:
        return sum(fp.objective_score for fp in self.floors)


def _find_stair_room_id(floor: FloorSpec) -> str | None:
    for r in floor.room_specs:
        text = f"{r.id} {getattr(r, 'label', '')}".lower()
        if any(k in text for k in ("escalier", "stair", "tremie")):
            return r.id
    return None


def _solve_joint_multi_story(
    ordered: list[FloorSpec],
    grid_step_m: float,
    max_variants: int,
    max_time_seconds: float,
    exact_stair_match: bool,
    north_angle_deg: float = 0.0,
) -> list[SolvedHouse]:
    model = cp_model.CpModel()
    floor_models: list[_FloorModelVars] = []

    for fspec in ordered:
        fvars = _build_floor_cp_model(
            model=model,
            prefix=f"fl{fspec.floor_index}",
            building_width_m=fspec.footprint.width_m,
            building_height_m=fspec.footprint.height_m,
            room_specs=fspec.room_specs,
            adjacencies=fspec.adjacencies,
            grid_step_m=grid_step_m,
            void_rects=fspec.footprint.void_rects(grid_step_m=grid_step_m),
            floor_index=fspec.floor_index,
            north_angle_deg=north_angle_deg,
        )
        if fvars is None:
            return []
        floor_models.append(fvars)

    # 1. Stairwell vertical alignment between consecutive floors
    stair_ids = [_find_stair_room_id(fspec) for fspec in ordered]
    shaft_min_cells = max(2, round(2.0 / grid_step_m))

    for idx in range(len(ordered) - 1):
        sid_a = stair_ids[idx]
        sid_b = stair_ids[idx + 1]
        if not sid_a or not sid_b:
            continue
        fa = floor_models[idx]
        fb = floor_models[idx + 1]
        ia = fa.idx_by_id[sid_a]
        ib = fb.idx_by_id[sid_b]

        if exact_stair_match:
            model.add(fa.x_vars[ia] == fb.x_vars[ib])
            model.add(fa.y_vars[ia] == fb.y_vars[ib])
            model.add(fa.w_vars[ia] == fb.w_vars[ib])
            model.add(fa.h_vars[ia] == fb.h_vars[ib])
        else:
            model.add(fa.x_end_vars[ia] - fb.x_vars[ib] >= shaft_min_cells)
            model.add(fb.x_end_vars[ib] - fa.x_vars[ia] >= shaft_min_cells)
            model.add(fa.y_end_vars[ia] - fb.y_vars[ib] >= shaft_min_cells)
            model.add(fb.y_end_vars[ib] - fa.y_vars[ia] >= shaft_min_cells)

    # 2. Vertical wet core alignment bonus between ground and upper floors
    vertical_wet_terms: list[cp_model.LinearExprT] = []
    f0 = floor_models[0]
    wet0 = [i for i, s in enumerate(f0.room_specs) if s.category == "wet"]
    for fi in floor_models[1:]:
        weti = [i for i, s in enumerate(fi.room_specs) if s.category == "wet"]
        if wet0 and weti:
            ref0 = wet0[0]
            max_g = max(f0.grid_w, fi.grid_w, f0.grid_h, fi.grid_h) * 2
            for wi in weti:
                dx = model.new_int_var(0, max_g, f"vwx_{fi.floor_index}_{wi}")
                dy = model.new_int_var(0, max_g, f"vwy_{fi.floor_index}_{wi}")
                model.add_abs_equality(
                    dx, (f0.x_vars[ref0] + f0.x_end_vars[ref0]) - (fi.x_vars[wi] + fi.x_end_vars[wi])
                )
                model.add_abs_equality(
                    dy, (f0.y_vars[ref0] + f0.y_end_vars[ref0]) - (fi.y_vars[wi] + fi.y_end_vars[wi])
                )
                vertical_wet_terms.append(-2 * (dx + dy))

    # 3. Structural load-path hint: gentle bonus when major R+1 interior wall planes align with RDC walls
    major0 = [i for i, s in enumerate(f0.room_specs) if s.min_area_m2 >= 10.0][:3]
    for fi in floor_models[1:]:
        majori = [i for i, s in enumerate(fi.room_specs) if s.min_area_m2 >= 9.0][:3]
        for i0 in major0:
            for ii in majori:
                ax = model.new_bool_var(f"va_x_{fi.floor_index}_{i0}_{ii}")
                ay = model.new_bool_var(f"va_y_{fi.floor_index}_{i0}_{ii}")
                model.add(f0.x_end_vars[i0] == fi.x_end_vars[ii]).only_enforce_if(ax)
                model.add(f0.y_end_vars[i0] == fi.y_end_vars[ii]).only_enforce_if(ay)
                vertical_wet_terms.append(3 * (ax + ay))

    emphasis_modes = [(2, 2, 2, 1), (4, 1, 2, 1), (1, 4, 2, 1), (2, 2, 4, 2)]
    shift_2x_cells = max(2, round(1.5 / grid_step_m * 2))
    min_moved_rooms = max(1, min(2, len(f0.room_specs) // 2))

    houses: list[SolvedHouse] = []
    seen_sigs: set[tuple[tuple[int, tuple[tuple[str, float, float, float, float], ...]], ...]] = set()
    solver = cp_model.CpSolver()
    per_solve_time = max(1.5, max_time_seconds / max(1, min(max_variants, 3)))
    deadline = time.monotonic() + max_time_seconds

    for v_idx in range(max_variants * 2):
        if len(houses) >= max_variants:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0.15:
            break

        w_s, w_w, w_dn, w_t = emphasis_modes[v_idx % len(emphasis_modes)]
        obj_parts: list[cp_model.LinearExprT] = list(vertical_wet_terms)
        for fm in floor_models:
            obj_parts.extend(
                [
                    w_s * cp_model.LinearExpr.sum(fm.south_terms),
                    w_w * cp_model.LinearExpr.sum(fm.wet_terms),
                    w_dn * cp_model.LinearExpr.sum(fm.day_night_terms),
                    w_t * cp_model.LinearExpr.sum(fm.target_area_terms),
                    2 * cp_model.LinearExpr.sum(fm.orient_terms),
                    2 * cp_model.LinearExpr.sum(fm.preferred_adj_terms),
                ]
            )
        model.maximize(cp_model.LinearExpr.sum(obj_parts))
        solver.parameters.max_time_in_seconds = min(per_solve_time, remaining)
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break

        vid = f"v{len(houses) + 1}"
        floor_plans = [
            fm.extract(solver, variant_id=vid, obj_score=int(solver.objective_value))
            for fm in floor_models
        ]
        sig = tuple(
            (
                fp.floor_index,
                tuple(sorted((r.spec.id, r.rect.x1, r.rect.y1, r.rect.x2, r.rect.y2) for r in fp.rooms)),
            )
            for fp in floor_plans
        )
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            stair_rect: Rect | None = None
            if stair_ids[0]:
                sr0 = next((r.rect for r in floor_plans[0].rooms if r.spec.id == stair_ids[0]), None)
                stair_rect = sr0
                if sr0 and len(floor_plans) > 1 and stair_ids[1]:
                    sr1 = next((r.rect for r in floor_plans[1].rooms if r.spec.id == stair_ids[1]), None)
                    if sr1:
                        stair_rect = sr0.intersection(sr1) or sr0

            wet_g = [r.rect.center for r in floor_plans[0].rooms if r.spec.category == "wet"]
            wet_u = [
                r.rect.center for fp in floor_plans[1:] for r in fp.rooms if r.spec.category == "wet"
            ]
            v_align = 0.0
            if wet_g and wet_u:
                gx = sum(c[0] for c in wet_g) / len(wet_g)
                gy = sum(c[1] for c in wet_g) / len(wet_g)
                v_align = round(sum(euclidean_dist((gx, gy), u) for u in wet_u) / len(wet_u), 2)

            houses.append(
                SolvedHouse(
                    floors=floor_plans,
                    stair_rect=stair_rect,
                    wet_vertical_alignment_m=v_align,
                    variant_id=vid,
                )
            )

        if max_variants <= 1:
            break

        moved_bools: list[cp_model.IntVar] = []
        for i in range(len(f0.room_specs)):
            prev_cx2 = solver.value(f0.x_vars[i]) + solver.value(f0.x_end_vars[i])
            prev_cy2 = solver.value(f0.y_vars[i]) + solver.value(f0.y_end_vars[i])
            dx = model.new_int_var(0, 2 * f0.grid_w, f"mdvx_{v_idx}_{i}")
            dy = model.new_int_var(0, 2 * f0.grid_h, f"mdvy_{v_idx}_{i}")
            model.add_abs_equality(dx, (f0.x_vars[i] + f0.x_end_vars[i]) - prev_cx2)
            model.add_abs_equality(dy, (f0.y_vars[i] + f0.y_end_vars[i]) - prev_cy2)
            moved = model.new_bool_var(f"mmoved_{v_idx}_{i}")
            model.add(dx + dy >= shift_2x_cells).only_enforce_if(moved)
            model.add(dx + dy <= shift_2x_cells - 1).only_enforce_if(moved.negated())
            moved_bools.append(moved)

        if len(moved_bools) >= min_moved_rooms:
            model.add(sum(moved_bools) >= min_moved_rooms)
        else:
            break

    return houses


def solve_multi_story_house(
    floors: list[FloorSpec],
    grid_step_m: float = 0.50,
    max_variants: int = 4,
    max_time_seconds: float = 10.0,
    north_angle_deg: float = 0.0,
) -> list[SolvedHouse]:
    """Solve 1 or more stacked stories jointly with stairwell vertical alignment and wet core coupling."""
    if not floors:
        return []

    ordered = sorted(floors, key=lambda f: f.floor_index)
    if len(ordered) == 1:
        ground_spec = ordered[0]
        ground_plans = solve_floorplan_cpsat(
            building_width_m=ground_spec.footprint.width_m,
            building_height_m=ground_spec.footprint.height_m,
            room_specs=ground_spec.room_specs,
            adjacencies=ground_spec.adjacencies,
            grid_step_m=grid_step_m,
            max_time_seconds=max_time_seconds,
            void_rects=ground_spec.footprint.void_rects(grid_step_m=grid_step_m),
            max_variants=max_variants,
            floor_index=ground_spec.floor_index,
            north_angle_deg=north_angle_deg,
        )
        return [SolvedHouse(floors=[gp], variant_id=gp.variant_id) for gp in ground_plans]

    houses = _solve_joint_multi_story(
        ordered=ordered,
        grid_step_m=grid_step_m,
        max_variants=max_variants,
        max_time_seconds=max_time_seconds,
        exact_stair_match=True,
        north_angle_deg=north_angle_deg,
    )
    if not houses:
        houses = _solve_joint_multi_story(
            ordered=ordered,
            grid_step_m=grid_step_m,
            max_variants=max_variants,
            max_time_seconds=max_time_seconds,
            exact_stair_match=False,
            north_angle_deg=north_angle_deg,
        )
    return houses
