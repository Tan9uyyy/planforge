from __future__ import annotations

from dataclasses import replace
import math
import time
from typing import Callable, Literal

from ortools.sat.python import cp_model

from ..core.geometry import OccupancyGrid, Point2D, Rect, euclidean_dist, manhattan_dist
from ..core.models import (
    FixtureSpec,
    PlacedFixture,
    Room,
    ScoredLayout,
    WallSide,
)

SolverMode = Literal["fast", "balanced", "exhaustive"]

_WALL_FACING: dict[WallSide, tuple[int, Point2D]] = {
    "north": (0, (0.0, 1.0)),
    "south": (180, (0.0, -1.0)),
    "west": (270, (1.0, 0.0)),
    "east": (90, (-1.0, 0.0)),
}

_ROT_FACING: dict[int, Point2D] = {
    0: (0.0, 1.0),
    90: (-1.0, 0.0),
    180: (0.0, -1.0),
    270: (1.0, 0.0),
}


def make_wall_placement(
    room: Room,
    spec: FixtureSpec,
    wall: WallSide,
    offset: float,
) -> PlacedFixture | None:
    """Create a wall-mounted PlacedFixture with front and side clearances."""
    w, d, c = spec.width, spec.depth, spec.clearance
    sl, sr, rr = spec.side_clearance_left, spec.side_clearance_right, spec.rear_clearance
    side_rects: list[Rect] = []

    if wall in ("north", "south"):
        if offset < -1e-4 or offset + w > room.width + 1e-4:
            return None
        if wall == "north":
            y1 = rr
            body = Rect(offset, y1, offset + w, y1 + d)
            clear = Rect(offset, y1 + d, offset + w, y1 + d + c)
            if sl > 1e-4:
                side_rects.append(Rect(offset - sl, y1, offset, y1 + d))
            if sr > 1e-4:
                side_rects.append(Rect(offset + w, y1, offset + w + sr, y1 + d))
        else:
            y2 = room.height - rr
            body = Rect(offset, y2 - d, offset + w, y2)
            clear = Rect(offset, y2 - d - c, offset + w, y2 - d)
            if sl > 1e-4:
                side_rects.append(Rect(offset + w, y2 - d, offset + w + sl, y2))
            if sr > 1e-4:
                side_rects.append(Rect(offset - sr, y2 - d, offset, y2))
    else:
        if offset < -1e-4 or offset + w > room.height + 1e-4:
            return None
        if wall == "west":
            x1 = rr
            body = Rect(x1, offset, x1 + d, offset + w)
            clear = Rect(x1 + d, offset, x1 + d + c, offset + w)
            if sl > 1e-4:
                side_rects.append(Rect(x1, offset + w, x1 + d, offset + w + sl))
            if sr > 1e-4:
                side_rects.append(Rect(x1, offset - sr, x1 + d, offset))
        else:
            x2 = room.width - rr
            body = Rect(x2 - d, offset, x2, offset + w)
            clear = Rect(x2 - d - c, offset, x2 - d, offset + w)
            if sl > 1e-4:
                side_rects.append(Rect(x2 - d, offset - sl, x2, offset))
            if sr > 1e-4:
                side_rects.append(Rect(x2 - d, offset + w, x2, offset + w + sr))

    room_box = Rect(0.0, 0.0, room.width, room.height)
    if not room_box.contains_rect(body) or not room_box.contains_rect(clear):
        return None
    for sc in side_rects:
        if not room_box.contains_rect(sc):
            return None

    rot, facing = _WALL_FACING[wall]
    return PlacedFixture(
        spec=spec,
        wall=wall,
        offset=round(offset, 3),
        body=body,
        clearance_zone=clear,
        rotation_deg=rot,
        side_clearances=tuple(side_rects),
        facing_dir=facing,
    )


def make_freestanding_placement(
    room: Room,
    spec: FixtureSpec,
    x: float,
    y: float,
    rotation_deg: int = 0,
) -> PlacedFixture | None:
    """Create a freestanding/island/ceiling PlacedFixture at (x, y) with given rotation."""
    rot = rotation_deg % 360
    if rot in (0, 180):
        bw, bh = spec.width, spec.depth
    else:
        bw, bh = spec.depth, spec.width

    body = Rect(round(x, 3), round(y, 3), round(x + bw, 3), round(y + bh, 3))
    c = spec.clearance
    sl, sr, rr = spec.side_clearance_left, spec.side_clearance_right, spec.rear_clearance
    side_rects: list[Rect] = []

    if rot == 0:
        clear = Rect(body.x1, body.y2, body.x2, body.y2 + c)
        if sl > 1e-4:
            side_rects.append(Rect(body.x1 - sl, body.y1, body.x1, body.y2))
        if sr > 1e-4:
            side_rects.append(Rect(body.x2, body.y1, body.x2 + sr, body.y2))
        if rr > 1e-4:
            side_rects.append(Rect(body.x1, body.y1 - rr, body.x2, body.y1))
        wall: WallSide = "north"
    elif rot == 180:
        clear = Rect(body.x1, body.y1 - c, body.x2, body.y1)
        if sl > 1e-4:
            side_rects.append(Rect(body.x2, body.y1, body.x2 + sl, body.y2))
        if sr > 1e-4:
            side_rects.append(Rect(body.x1 - sr, body.y1, body.x1, body.y2))
        if rr > 1e-4:
            side_rects.append(Rect(body.x1, body.y2, body.x2, body.y2 + rr))
        wall = "south"
    elif rot == 90:
        clear = Rect(body.x1 - c, body.y1, body.x1, body.y2)
        if sl > 1e-4:
            side_rects.append(Rect(body.x1, body.y1 - sl, body.x2, body.y1))
        if sr > 1e-4:
            side_rects.append(Rect(body.x1, body.y2, body.x2, body.y2 + sr))
        if rr > 1e-4:
            side_rects.append(Rect(body.x2, body.y1, body.x2 + rr, body.y2))
        wall = "east"
    else:  # 270
        clear = Rect(body.x2, body.y1, body.x2 + c, body.y2)
        if sl > 1e-4:
            side_rects.append(Rect(body.x1, body.y2, body.x2, body.y2 + sl))
        if sr > 1e-4:
            side_rects.append(Rect(body.x1, body.y1 - sr, body.x2, body.y1))
        if rr > 1e-4:
            side_rects.append(Rect(body.x1 - rr, body.y1, body.x1, body.y2))
        wall = "west"

    room_box = Rect(0.0, 0.0, room.width, room.height)
    if not room_box.contains_rect(body):
        return None
    if spec.placement_mode != "ceiling":
        if not room_box.contains_rect(clear):
            return None
        for sc in side_rects:
            if not room_box.contains_rect(sc):
                return None

    offset = body.x1 if wall in ("north", "south") else body.y1
    return PlacedFixture(
        spec=spec,
        wall=wall,
        offset=round(offset, 3),
        body=body,
        clearance_zone=clear,
        rotation_deg=rot,
        side_clearances=tuple(side_rects),
        facing_dir=_ROT_FACING.get(rot, (0.0, 1.0)),
    )


def _corner_candidates(room: Room, spec: FixtureSpec) -> list[PlacedFixture]:
    """Generate valid corner placements (4 corners x 2 orientations)."""
    candidates: list[PlacedFixture] = []
    # Each corner allows two wall alignments
    trials: list[tuple[WallSide, float]] = [
        ("north", 0.0),
        ("north", round(room.width - spec.width, 3)),
        ("south", 0.0),
        ("south", round(room.width - spec.width, 3)),
        ("west", 0.0),
        ("west", round(room.height - spec.width, 3)),
        ("east", 0.0),
        ("east", round(room.height - spec.width, 3)),
    ]
    seen_bodies: set[tuple[float, float, float, float, int]] = set()
    for wall, offset in trials:
        p = make_wall_placement(room, spec, wall, offset)
        if p is not None:
            key = (
                round(p.body.x1, 2),
                round(p.body.y1, 2),
                round(p.body.x2, 2),
                round(p.body.y2, 2),
                p.rotation_deg,
            )
            if key not in seen_bodies:
                seen_bodies.add(key)
                candidates.append(p)
    return candidates


def _can_overlap(a: FixtureSpec, b: FixtureSpec) -> bool:
    if a.placement_mode == "ceiling" or b.placement_mode == "ceiling":
        return True
    if any(t in b.tags for t in a.can_overlap_tags):
        return True
    if any(t in a.tags for t in b.can_overlap_tags):
        return True
    return False


def validate_placement_in_room(
    room: Room,
    candidate: PlacedFixture,
    placed: list[PlacedFixture],
) -> bool:
    """Check openings, clearances, sill heights and collisions against already-placed fixtures."""
    if candidate.spec.placement_mode == "ceiling":
        return True

    # 1. Opening conflicts (doors & windows)
    for op in room.openings:
        door_box = op.clearance_rect(room.width, room.height)
        if door_box and candidate.body.overlaps(door_box):
            return False

        if op.is_window_like and candidate.spec.height > op.sill_height + 1e-4:
            # Check if fixture sits against or right in front of the window
            if op.wall == "north":
                win_strip = Rect(op.offset, 0.0, op.offset + op.width, 0.25)
            elif op.wall == "south":
                win_strip = Rect(op.offset, room.height - 0.25, op.offset + op.width, room.height)
            elif op.wall == "west":
                win_strip = Rect(0.0, op.offset, 0.25, op.offset + op.width)
            else:
                win_strip = Rect(room.width - 0.25, op.offset, room.width, op.offset + op.width)
            if candidate.body.overlaps(win_strip):
                return False

    # 2. Collisions & clearance blocking with other fixtures
    cand_clearances = candidate.all_clearances()
    for other in placed:
        if _can_overlap(candidate.spec, other.spec):
            continue
        if candidate.body.overlaps(other.body):
            return False
        for oc in other.all_clearances():
            if candidate.body.overlaps(oc):
                return False
        for cc in cand_clearances:
            if cc.overlaps(other.body):
                return False

    return True


def check_room_circulation(
    room: Room,
    placements: list[PlacedFixture],
    resolution_m: float = 0.10,
) -> tuple[bool, float, Point2D | None]:
    """Verify full BFS walkability from doors to all fixtures and compute clearance & PMR circle."""
    grid = OccupancyGrid(room.width, room.height, resolution_m=resolution_m)
    for p in placements:
        if p.spec.placement_mode != "ceiling":
            grid.mark_rect(p.body, value=1)

    doors = [op for op in room.openings if op.is_door_like]
    door_entry_rects: list[Rect] = []
    for d in doors:
        if d.wall == "north":
            door_entry_rects.append(Rect(d.offset + 0.05, 0.05, d.offset + d.width - 0.05, 0.45))
        elif d.wall == "south":
            door_entry_rects.append(
                Rect(d.offset + 0.05, max(0.0, room.height - 0.45), d.offset + d.width - 0.05, room.height - 0.05)
            )
        elif d.wall == "west":
            door_entry_rects.append(Rect(0.05, d.offset + 0.05, 0.45, d.offset + d.width - 0.05))
        else:
            door_entry_rects.append(
                Rect(max(0.0, room.width - 0.45), d.offset + 0.05, room.width - 0.05, d.offset + d.width - 0.05)
            )

    if door_entry_rects:
        start_cells = grid.rect_cells(door_entry_rects[0])
        if not start_cells:
            start_cells = [grid.cell_for_point(*door_entry_rects[0].center)]
        reachable = grid.reachable_cells(start_cells)

        # Every door must connect to the first door
        for dr in door_entry_rects[1:]:
            d_cells = grid.rect_cells(dr)
            if not any(c in reachable for c in d_cells):
                return (False, 0.0, None)

        # Every fixture clearance zone must be reachable from doorway
        for p in placements:
            if p.spec.placement_mode == "ceiling":
                continue
            target_cells = grid.rect_cells(p.clearance_zone)
            if not target_cells:
                target_cells = [grid.cell_for_point(*p.clearance_zone.center)]
            if not any(c in reachable for c in target_cells):
                return (False, 0.0, None)

    # Measure real walkable passage width via widest-path bottleneck from doorway to each fixture
    dist_map = grid.clearance_transform(include_walls=True)
    solid = [p.body for p in placements if p.spec.placement_mode != "ceiling"]

    def _widest_clearance_to_targets(
        starts: list[tuple[int, int]], targets: set[tuple[int, int]]
    ) -> float:
        import heapq as _hq

        best_c: dict[tuple[int, int], float] = {}
        heap: list[tuple[float, int, int]] = []
        for sr, sc in starts:
            if grid.grid[sr][sc] == 1:
                continue
            val = dist_map[sr][sc]
            best_c[(sr, sc)] = val
            _hq.heappush(heap, (-val, sr, sc))
        while heap:
            neg_c, rr, cc = _hq.heappop(heap)
            cur = -neg_c
            if (rr, cc) in targets:
                return cur
            if cur < best_c.get((rr, cc), -1.0):
                continue
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = rr + dr, cc + dc
                if 0 <= nr < grid.rows and 0 <= nc < grid.cols and grid.grid[nr][nc] == 0:
                    nc_val = min(cur, dist_map[nr][nc])
                    if nc_val > best_c.get((nr, nc), -1.0):
                        best_c[(nr, nc)] = nc_val
                        _hq.heappush(heap, (-nc_val, nr, nc))
        return 0.0

    if door_entry_rects and solid:
        start_cells = grid.rect_cells(door_entry_rects[0]) or [
            grid.cell_for_point(*door_entry_rects[0].center)
        ]
        # Exclude wall-touching edge cells inside start_cells by taking inner cells if available
        inner_starts = [
            (r, c)
            for r, c in start_cells
            if 0 < r < grid.rows - 1 and 0 < c < grid.cols - 1
        ] or start_cells

        bottlenecks: list[float] = []
        for p in placements:
            if p.spec.placement_mode == "ceiling":
                continue
            cz_cells = set(grid.rect_cells(p.clearance_zone))
            if not cz_cells:
                cz_cells = {grid.cell_for_point(*p.clearance_zone.center)}
            # Prefer clearance center cells so we measure reaching the usable zone
            center_cell = grid.cell_for_point(*p.clearance_zone.center)
            if grid.grid[center_cell[0]][center_cell[1]] == 0:
                cz_cells.add(center_cell)
            bn = _widest_clearance_to_targets(inner_starts, cz_cells)
            if bn > 0:
                bottlenecks.append(round(bn * 2.0, 2))
        min_passage = min(bottlenecks) if bottlenecks else round(min(room.width, room.height), 2)
    else:
        free_radii = [
            dist_map[r][c]
            for r in range(grid.rows)
            for c in range(grid.cols)
            if grid.grid[r][c] == 0
        ]
        min_passage = round(max(free_radii) * 2.0, 2) if free_radii else 0.0

    _, pmr_center = grid.has_turning_circle(1.50)
    return (True, min_passage, pmr_center)


def generate_fixture_candidates(
    room: Room,
    spec: FixtureSpec,
    step_m: float = 0.20,
    max_candidates: int = 0,
) -> list[PlacedFixture]:
    """Generate all valid single-fixture placements in a room according to placement_mode."""
    options: list[PlacedFixture] = []

    if spec.placement_mode == "wall":
        walls: list[WallSide] = ["north", "south", "west", "east"]
        for wall in walls:
            max_len = room.width if wall in ("north", "south") else room.height
            pos = 0.0
            while pos + spec.width <= max_len + 1e-4:
                p = make_wall_placement(room, spec, wall, round(pos, 3))
                if p is not None and validate_placement_in_room(room, p, []):
                    options.append(p)
                pos += step_m
            # Also explicitly try flush to end of wall so tight walls aren't missed
            end_pos = round(max_len - spec.width, 3)
            if end_pos > 0:
                p_end = make_wall_placement(room, spec, wall, end_pos)
                if p_end is not None and validate_placement_in_room(room, p_end, []):
                    if not any(abs(o.offset - end_pos) < 0.02 and o.wall == wall for o in options):
                        options.append(p_end)

    elif spec.placement_mode == "corner":
        for p in _corner_candidates(room, spec):
            if validate_placement_in_room(room, p, []):
                options.append(p)

    elif spec.placement_mode in ("freestanding", "island"):
        if max_candidates > 0:
            eff_w = max(0.5, room.width - min(spec.width, spec.depth))
            eff_h = max(0.5, room.height - min(spec.width, spec.depth))
            n_rots = max(1, len(spec.allowed_rotations))
            auto_step = math.sqrt((eff_w * eff_h * n_rots) / max(8, max_candidates))
            free_step = max(step_m, 0.35, round(auto_step, 2))
        else:
            free_step = max(step_m, 0.35)
        for rot in spec.allowed_rotations:
            bw, bh = (spec.width, spec.depth) if rot in (0, 180) else (spec.depth, spec.width)
            y = 0.20 if spec.placement_mode == "island" else 0.0
            while y + bh <= room.height + 1e-4:
                x = 0.20 if spec.placement_mode == "island" else 0.0
                while x + bw <= room.width + 1e-4:
                    p = make_freestanding_placement(room, spec, round(x, 3), round(y, 3), rot)
                    if p is not None and validate_placement_in_room(room, p, []):
                        options.append(p)
                    x += free_step
                y += free_step

    elif spec.placement_mode == "ceiling":
        cx = max(0.0, round((room.width - spec.width) / 2.0, 3))
        cy = max(0.0, round((room.height - spec.depth) / 2.0, 3))
        p = make_freestanding_placement(room, spec, cx, cy, 0)
        if p is not None:
            options.append(p)

    if max_candidates > 0 and len(options) > max_candidates:
        step_idx = [round(k * (len(options) - 1) / (max_candidates - 1)) for k in range(max_candidates)]
        dedup_idx = list(dict.fromkeys(step_idx))
        options = [options[k] for k in dedup_idx]

    return options


def _layout_signature(placements: list[PlacedFixture]) -> tuple[tuple[str, int, float, float, float], ...]:
    return tuple(
        sorted(
            (
                p.spec.id,
                p.rotation_deg,
                round(p.body.x1, 2),
                round(p.body.y1, 2),
                round(p.body.width, 2),
            )
            for p in placements
        )
    )


def _topology_signature(placements: list[PlacedFixture]) -> tuple[tuple[str, str, int, int], ...]:
    """Coarse signature grouping layouts with identical walls and 0.60m zones."""
    return tuple(
        sorted(
            (
                p.spec.id,
                p.wall if p.spec.placement_mode in ("wall", "corner") else f"rot{p.rotation_deg}",
                int(p.body.center[0] / 0.60),
                int(p.body.center[1] / 0.60),
            )
            for p in placements
        )
    )


def solve_room_layouts_cpsat(
    room: Room,
    fixtures: list[FixtureSpec],
    step_m: float = 0.15,
    max_solutions: int = 8,
    max_time_seconds: float = 3.0,
    max_candidates_per_fixture: int = 48,
) -> list[list[PlacedFixture]]:
    """Use OR-Tools CP-SAT over discrete valid placements to find diverse top room layouts."""
    mandatory = [f for f in fixtures if not f.optional]
    optional = [f for f in fixtures if f.optional]
    active_list = mandatory + optional

    cands_per_fix: list[list[PlacedFixture]] = []
    included_specs: list[FixtureSpec] = []
    for spec in active_list:
        cands = generate_fixture_candidates(
            room,
            spec,
            step_m=step_m,
            max_candidates=max_candidates_per_fixture,
        )
        if not cands:
            if spec.optional:
                continue
            return []
        cands_per_fix.append(cands)
        included_specs.append(spec)

    if not included_specs:
        return [[]]

    # Pre-check pairwise compatibility for fast CP-SAT conflict encoding
    model = cp_model.CpModel()
    choice_vars: list[list[cp_model.IntVar]] = []
    active_vars: list[cp_model.IntVar] = []

    for i, (spec, cands) in enumerate(zip(included_specs, cands_per_fix)):
        bvars = [model.new_bool_var(f"f{i}_c{j}") for j in range(len(cands))]
        choice_vars.append(bvars)
        if spec.optional:
            is_used = model.new_bool_var(f"f{i}_used")
            model.add(sum(bvars) == is_used)
            active_vars.append(is_used)
        else:
            model.add_exactly_one(bvars)
            active_vars.append(model.new_constant(1))

    # Pre-compute combined AABB (body + clearances) for fast conflict pre-filtering
    aabbs_per_fix: list[list[tuple[float, float, float, float]]] = []
    for cands in cands_per_fix:
        boxes: list[tuple[float, float, float, float]] = []
        for cand in cands:
            all_r = [cand.body, *cand.all_clearances()]
            boxes.append((
                min(r.x1 for r in all_r),
                min(r.y1 for r in all_r),
                max(r.x2 for r in all_r),
                max(r.y2 for r in all_r),
            ))
        aabbs_per_fix.append(boxes)

    # Pairwise conflict constraints
    n_fix = len(included_specs)
    for i in range(n_fix):
        for j in range(i + 1, n_fix):
            if _can_overlap(included_specs[i], included_specs[j]):
                continue
            ci_list = cands_per_fix[i]
            cj_list = cands_per_fix[j]
            bi_boxes = aabbs_per_fix[i]
            bj_boxes = aabbs_per_fix[j]
            for a_idx, pa in enumerate(ci_list):
                ax1, ay1, ax2, ay2 = bi_boxes[a_idx]
                ca_zones = pa.all_clearances()
                for b_idx, pb in enumerate(cj_list):
                    bx1, by1, bx2, by2 = bj_boxes[b_idx]
                    if ax2 <= bx1 + 1e-5 or bx2 <= ax1 + 1e-5 or ay2 <= by1 + 1e-5 or by2 <= ay1 + 1e-5:
                        continue
                    conflict = pa.body.overlaps(pb.body)
                    if not conflict:
                        for cb in pb.all_clearances():
                            if pa.body.overlaps(cb):
                                conflict = True
                                break
                    if not conflict:
                        for ca in ca_zones:
                            if ca.overlaps(pb.body):
                                conflict = True
                                break
                    if conflict:
                        model.add_bool_or(
                            [choice_vars[i][a_idx].negated(), choice_vars[j][b_idx].negated()]
                        )

    # Objective: reward optional items, plumbing proximity, window daylight, and wall flushness
    obj_terms: list[cp_model.LinearExprT] = []
    water_risers = [u for u in room.utilities if u.kind in ("water_riser", "drain_stack")]
    windows = [op for op in room.openings if op.is_window_like]
    win_centers = [
        (
            (op.offset + op.width / 2.0, 0.0)
            if op.wall == "north"
            else (op.offset + op.width / 2.0, room.height)
            if op.wall == "south"
            else (0.0, op.offset + op.width / 2.0)
            if op.wall == "west"
            else (room.width, op.offset + op.width / 2.0)
        )
        for op in windows
    ]

    for i, (spec, cands) in enumerate(zip(included_specs, cands_per_fix)):
        if spec.optional:
            obj_terms.append(35 * active_vars[i])
        for j, cand in enumerate(cands):
            score_c = 0
            if spec.requires_water and water_risers:
                d_w = min(manhattan_dist(cand.body.center, (u.x, u.y)) for u in water_risers)
                score_c += max(0, int(round(30 - d_w * 7)))
            if "work_surface" in spec.tags and win_centers:
                d_l = min(euclidean_dist(cand.body.center, wc) for wc in win_centers)
                score_c += max(0, int(round(20 - d_l * 5)))
            if score_c != 0:
                obj_terms.append(score_c * choice_vars[i][j])

    # Bounded functional adjacency bonus in CP-SAT (sink<->dishwasher/cooktop, sofa<->TV, bed<->nightstand)
    idx_by_spec_id = {sp.id: k for k, sp in enumerate(included_specs)}
    functional_pairs = (
        ("evier", "lave_vaisselle"),
        ("evier", "cuisson"),
        ("canape", "meuble_tv"),
        ("lit_double", "table_chevet"),
    )
    for id_a, id_b in functional_pairs:
        if id_a not in idx_by_spec_id or id_b not in idx_by_spec_id:
            continue
        ia, ib = idx_by_spec_id[id_a], idx_by_spec_id[id_b]
        ci, cj = cands_per_fix[ia], cands_per_fix[ib]
        if len(ci) * len(cj) > 220:
            continue
        added = 0
        for a_idx, pa in enumerate(ci):
            for b_idx, pb in enumerate(cj):
                if euclidean_dist(pa.body.center, pb.body.center) <= 1.8:
                    near = model.new_bool_var(f"fn_{ia}_{ib}_{a_idx}_{b_idx}")
                    model.add(near <= choice_vars[ia][a_idx])
                    model.add(near <= choice_vars[ib][b_idx])
                    obj_terms.append(12 * near)
                    added += 1
                    if added >= 80:
                        break
            if added >= 80:
                break

    if obj_terms:
        model.maximize(cp_model.LinearExpr.sum(obj_terms))

    solutions: list[list[PlacedFixture]] = []
    seen_topologies: set[tuple[tuple[str, str, int, int], ...]] = set()
    solver = cp_model.CpSolver()
    total_choice_vars = sum(len(c) for c in cands_per_fix)
    if total_choice_vars <= 400:
        solver.parameters.num_search_workers = 1
    deadline = time.monotonic() + max_time_seconds

    for _ in range(max_solutions * 3):
        if len(solutions) >= max_solutions:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            break
        solver.parameters.max_time_in_seconds = remaining
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break

        chosen: list[PlacedFixture] = []
        chosen_indices: list[tuple[int, int]] = []
        for i in range(n_fix):
            for j, bvar in enumerate(choice_vars[i]):
                if solver.value(bvar) == 1:
                    chosen.append(cands_per_fix[i][j])
                    chosen_indices.append((i, j))
                    break

        topo = _topology_signature(chosen)
        if topo not in seen_topologies:
            seen_topologies.add(topo)
            solutions.append(chosen)

        # No-good cut forcing at least one fixture to move >= 0.45m or change wall/rotation
        cut_literals: list[cp_model.LiteralT] = []
        for i, j_sel in chosen_indices:
            p_sel = cands_per_fix[i][j_sel]
            # Ban all candidates in the exact same close neighborhood on the same wall/rotation
            near_vars = [
                choice_vars[i][k]
                for k, p_other in enumerate(cands_per_fix[i])
                if p_other.wall == p_sel.wall
                and p_other.rotation_deg == p_sel.rotation_deg
                and euclidean_dist(p_other.body.center, p_sel.body.center) < 0.45
            ]
            if near_vars:
                # At least one fixture must NOT pick any of its near_vars
                all_near = model.new_bool_var(f"cut_{len(solutions)}_{i}_{j_sel}")
                model.add(sum(near_vars) >= 1).only_enforce_if(all_near)
                model.add(sum(near_vars) == 0).only_enforce_if(all_near.negated())
                cut_literals.append(all_near.negated())
        if cut_literals:
            model.add_bool_or(cut_literals)
        else:
            break

    return solutions


def explore_room_combinations(
    room: Room,
    fixtures: list[FixtureSpec],
    step_m: float = 0.25,
    max_layouts: int = 400,
    allow_skip_optional: bool = True,
) -> list[list[PlacedFixture]]:
    """MRV branch-and-bound exploration across all placement modes and spacing options."""
    cands_map: list[tuple[FixtureSpec, list[PlacedFixture]]] = []
    for spec in fixtures:
        opts = generate_fixture_candidates(room, spec, step_m=step_m)
        if not opts and not spec.optional:
            return []
        cands_map.append((spec, opts))

    # MRV ordering: mandatory fewest options first, optional at the end
    cands_map.sort(key=lambda pair: (pair[0].optional, len(pair[1])))

    results: list[list[PlacedFixture]] = []

    def backtrack(idx: int, current: list[PlacedFixture]) -> None:
        if len(results) >= max_layouts:
            return
        if idx == len(cands_map):
            results.append(list(current))
            return

        spec, opts = cands_map[idx]
        for cand in opts:
            if len(results) >= max_layouts:
                return
            if validate_placement_in_room(room, cand, current):
                current.append(cand)
                backtrack(idx + 1, current)
                current.pop()

        if spec.optional and allow_skip_optional and len(results) < max_layouts:
            backtrack(idx + 1, current)

    backtrack(0, [])
    return results


def _stretch_fixture(
    room: Room,
    idx: int,
    placements: list[PlacedFixture],
    fine_step_m: float = 0.05,
) -> PlacedFixture:
    """Expand a stretchable fixture (e.g. worktop, wardrobe) up to stretchable_max_width."""
    p = placements[idx]
    max_w = p.spec.stretchable_max_width
    if max_w is None or max_w <= p.spec.width + 1e-4 or p.spec.placement_mode != "wall":
        return p

    others = [placements[j] for j in range(len(placements)) if j != idx]
    best = p
    max_len = room.width if p.wall in ("north", "south") else room.height

    w = round(p.spec.width + fine_step_m, 3)
    while w <= max_w + 1e-4:
        # Try growing right/down, then shifting left/up if needed
        for off in (p.offset, round(max(0.0, p.offset - (w - p.spec.width)), 3)):
            if off + w > max_len + 1e-4:
                continue
            grown_spec = replace(p.spec, width=w)
            cand = make_wall_placement(room, grown_spec, p.wall, off)
            if cand is not None and validate_placement_in_room(room, cand, others):
                best = cand
                break
        w = round(w + fine_step_m, 3)
    return best


def optimize_spacing_combinations(
    room: Room,
    seed_layouts: list[list[PlacedFixture]],
    fine_step_m: float = 0.05,
    max_variants_per_seed: int = 12,
) -> list[list[PlacedFixture]]:
    """Explore fine spacing variations (sliding, centering, packing flush, stretching) on seed topologies."""
    seen: set[tuple[tuple[str, int, float, float, float], ...]] = set()
    expanded: list[list[PlacedFixture]] = []

    def add_if_new(layout: list[PlacedFixture]) -> None:
        sig = _layout_signature(layout)
        if sig not in seen:
            seen.add(sig)
            expanded.append(layout)

    windows = [op for op in room.openings if op.is_window_like]

    for seed in seed_layouts:
        add_if_new(seed)
        produced = 0

        # 1. Stretchable furniture expansion pass
        stretched = list(seed)
        changed_stretch = False
        for idx, p in enumerate(seed):
            if p.spec.stretchable_max_width:
                sp = _stretch_fixture(room, idx, stretched, fine_step_m=fine_step_m)
                if sp != stretched[idx]:
                    stretched[idx] = sp
                    changed_stretch = True
        if changed_stretch:
            add_if_new(stretched)
            produced += 1

        # 2. Pack flush / zero-crevice alignment & fine sliding along walls / axes
        for idx, p in enumerate(seed):
            if produced >= max_variants_per_seed:
                break
            others = [seed[j] for j in range(len(seed)) if j != idx]

            if p.spec.placement_mode == "wall":
                max_len = room.width if p.wall in ("north", "south") else room.height
                candidate_offsets: list[float] = []
                # Fine local shifts
                for delta in (-0.30, -0.15, -0.05, 0.05, 0.15, 0.30):
                    candidate_offsets.append(round(p.offset + delta, 3))
                # Center on wall
                candidate_offsets.append(round((max_len - p.spec.width) / 2.0, 3))
                # Center under window on same wall
                for win in windows:
                    if win.wall == p.wall:
                        candidate_offsets.append(round(win.offset + (win.width - p.spec.width) / 2.0, 3))
                # Flush against neighbors on same wall (eliminates dead crevices)
                for other in others:
                    if other.wall == p.wall:
                        candidate_offsets.append(round(other.offset + other.spec.width, 3))
                        candidate_offsets.append(round(other.offset - p.spec.width, 3))

                for off in candidate_offsets:
                    if off < -1e-4 or off + p.spec.width > max_len + 1e-4:
                        continue
                    cand = make_wall_placement(room, p.spec, p.wall, off)
                    if cand is not None and validate_placement_in_room(room, cand, others):
                        variant = list(seed)
                        variant[idx] = cand
                        add_if_new(variant)
                        produced += 1
                        if produced >= max_variants_per_seed:
                            break

            elif p.spec.placement_mode in ("freestanding", "island"):
                # Try centering in room and small 2D spacing shifts
                shifts = [
                    (0.0, 0.0),
                    (-0.20, 0.0),
                    (0.20, 0.0),
                    (0.0, -0.20),
                    (0.0, 0.20),
                ]
                cx = max(0.0, round((room.width - p.body.width) / 2.0, 3))
                cy = max(0.0, round((room.height - p.body.height) / 2.0, 3))
                trial_pts: list[tuple[float, float]] = [(cx, cy)] + [
                    (round(p.body.x1 + dx, 3), round(p.body.y1 + dy, 3)) for dx, dy in shifts
                ]
                for tx, ty in trial_pts:
                    cand = make_freestanding_placement(room, p.spec, tx, ty, p.rotation_deg)
                    if cand is not None and validate_placement_in_room(room, cand, others):
                        variant = list(seed)
                        variant[idx] = cand
                        add_if_new(variant)
                        produced += 1
                        if produced >= max_variants_per_seed:
                            break

    return expanded


def default_score_room_layout(
    room: Room,
    placements: list[PlacedFixture],
    check_circ: bool = True,
) -> ScoredLayout:
    """Generic multi-criteria room scoring supporting all room types and spacing quality."""
    if check_circ:
        circ_ok, min_passage, pmr_center = check_room_circulation(room, placements)
    else:
        circ_ok, min_passage, pmr_center = (True, 1.0, None)

    by_id = {p.spec.id: p for p in placements}

    # 1. Functional pairs & kitchen triangle
    pair_scores: list[float] = []
    if {"evier", "cuisson", "frigo"}.issubset(by_id.keys()):
        p1, p2, p3 = by_id["evier"].body.center, by_id["cuisson"].body.center, by_id["frigo"].body.center
        perim = euclidean_dist(p1, p2) + euclidean_dist(p2, p3) + euclidean_dist(p3, p1)
        pair_scores.append(max(0.0, 100.0 - abs(perim - 4.5) * 20.0))

    for p in placements:
        for rel, target_id, target_dist in p.spec.functional_pairs:
            if rel == "near" and target_id in by_id:
                d = euclidean_dist(p.body.center, by_id[target_id].body.center)
                excess = max(0.0, d - target_dist)
                pair_scores.append(max(0.0, 100.0 - excess * 30.0))
            elif rel == "facing" and target_id in by_id:
                other = by_id[target_id]
                d = euclidean_dist(p.body.center, other.body.center)
                # Check facing dot product towards other center
                dx = other.body.center[0] - p.body.center[0]
                dy = other.body.center[1] - p.body.center[1]
                norm = max(1e-6, math.hypot(dx, dy))
                dot = (dx / norm) * p.facing_dir[0] + (dy / norm) * p.facing_dir[1]
                orient_score = max(0.0, (dot + 0.2) / 1.2 * 100.0)
                dist_score = max(0.0, 100.0 - abs(d - target_dist) * 25.0)
                pair_scores.append(0.6 * orient_score + 0.4 * dist_score)
            elif rel == "avoid_sightline" and target_id == "door":
                doors = [op for op in room.openings if op.is_door_like]
                if doors:
                    d_centers = [
                        (op.offset + op.width / 2.0, 0.0)
                        if op.wall == "north"
                        else (op.offset + op.width / 2.0, room.height)
                        if op.wall == "south"
                        else (0.0, op.offset + op.width / 2.0)
                        if op.wall == "west"
                        else (room.width, op.offset + op.width / 2.0)
                        for op in doors
                    ]
                    min_d = min(euclidean_dist(p.body.center, dc) for dc in d_centers)
                    pair_scores.append(min(100.0, 40.0 + min_d * 25.0))

    score_func = sum(pair_scores) / len(pair_scores) if pair_scores else 78.0

    # 2. Plumbing proximity
    water_risers = [u for u in room.utilities if u.kind in ("water_riser", "drain_stack")]
    wet_items = [p for p in placements if p.spec.requires_water or p.spec.requires_drain]
    if water_risers and wet_items:
        avg_w_dist = sum(
            min(manhattan_dist(p.body.center, (u.x, u.y)) for u in water_risers)
            for p in wet_items
        ) / len(wet_items)
        score_plumbing = max(0.0, 100.0 - avg_w_dist * 18.0)
    else:
        score_plumbing = 85.0 if not wet_items else 60.0

    # 3. Daylight on work surfaces
    windows = [op for op in room.openings if op.is_window_like]
    work_items = [p for p in placements if "work_surface" in p.spec.tags]
    if windows and work_items:
        win_pts = [
            (op.offset + op.width / 2.0, 0.0)
            if op.wall == "north"
            else (op.offset + op.width / 2.0, room.height)
            if op.wall == "south"
            else (0.0, op.offset + op.width / 2.0)
            if op.wall == "west"
            else (room.width, op.offset + op.width / 2.0)
            for op in windows
        ]
        best_dist = min(
            euclidean_dist(p.body.center, wp) for p in work_items for wp in win_pts
        )
        score_light = max(0.0, 100.0 - best_dist * 20.0)
    else:
        score_light = 75.0 if windows else 50.0

    # 4. Spacing quality: crevice penalty (0.05m-0.28m unusable gaps) & circulation
    crevices = 0
    for i in range(len(placements)):
        b1 = placements[i].body
        # Gap to room walls
        for gap in (b1.x1, room.width - b1.x2, b1.y1, room.height - b1.y2):
            if 0.04 < gap < 0.25 and placements[i].spec.placement_mode == "wall":
                crevices += 1
        for j in range(i + 1, len(placements)):
            d = b1.distance_to_rect(placements[j].body)
            if 0.04 < d < 0.28:
                crevices += 1

    if not circ_ok:
        score_circ = 0.0
    else:
        score_circ = min(100.0, 45.0 + min_passage * 45.0)
        if pmr_center is not None:
            score_circ = min(100.0, score_circ + 10.0)

    score_spacing = max(0.0, 100.0 - crevices * 12.0)

    # Bonus for fitting stretchable / optional items
    total_storage_w = sum(
        p.body.width if p.rotation_deg in (0, 180) else p.body.height
        for p in placements
        if "storage" in p.spec.tags or "prep" in p.spec.tags
    )
    score_ergo = min(100.0, 70.0 + total_storage_w * 8.0)

    breakdown = {
        "ergonomie_fonc": round(score_func, 1),
        "circulation": round(score_circ, 1),
        "espacement": round(score_spacing, 1),
        "reseau_plomberie": round(score_plumbing, 1),
        "lumiere_naturelle": round(score_light, 1),
        "ergonomie_prep": round(score_ergo, 1),
    }
    weights = {
        "ergonomie_fonc": 0.28,
        "circulation": 0.24,
        "espacement": 0.16,
        "reseau_plomberie": 0.14,
        "lumiere_naturelle": 0.10,
        "ergonomie_prep": 0.08,
    }
    total = sum(breakdown[k] * weights[k] for k in weights)
    if not circ_ok:
        total *= 0.35

    return ScoredLayout(
        placements=placements,
        total_score=round(total, 1),
        breakdown=breakdown,
        circulation_ok=circ_ok,
        min_passage_m=min_passage,
        pmr_circle_center=pmr_center,
    )


def optimize_room(
    room: Room,
    fixtures: list[FixtureSpec],
    mode: SolverMode = "balanced",
    step_m: float = 0.20,
    top_k: int = 5,
    score_fn: Callable[[Room, list[PlacedFixture]], ScoredLayout] | None = None,
) -> list[ScoredLayout]:
    """Unified multi-strategy interior optimizer combining CP-SAT, MRV search, and fine spacing."""
    if not fixtures:
        circ_ok, min_p, pmr = check_room_circulation(room, [])
        return [
            ScoredLayout(
                placements=[],
                total_score=100.0,
                breakdown={"circulation": 100.0},
                circulation_ok=circ_ok,
                min_passage_m=min_p,
                pmr_circle_center=pmr,
            )
        ]

    if mode == "fast":
        seeds = solve_room_layouts_cpsat(
            room,
            fixtures,
            step_m=max(step_m, 0.20),
            max_solutions=4,
            max_time_seconds=1.0,
            max_candidates_per_fixture=32,
        )
        if not seeds:
            seeds = explore_room_combinations(room, fixtures, step_m=max(step_m, 0.30), max_layouts=80)
        candidates = optimize_spacing_combinations(room, seeds[:3], fine_step_m=0.10, max_variants_per_seed=5)
    elif mode == "exhaustive":
        cpsat_seeds = solve_room_layouts_cpsat(
            room,
            fixtures,
            step_m=min(step_m, 0.15),
            max_solutions=10,
            max_time_seconds=3.5,
            max_candidates_per_fixture=72,
        )
        mrv_seeds = explore_room_combinations(room, fixtures, step_m=step_m, max_layouts=500)
        merged_seeds = cpsat_seeds + mrv_seeds[:15]
        candidates = optimize_spacing_combinations(room, merged_seeds, fine_step_m=0.05, max_variants_per_seed=12)
    else:  # balanced
        cpsat_seeds = solve_room_layouts_cpsat(
            room,
            fixtures,
            step_m=step_m,
            max_solutions=6,
            max_time_seconds=2.0,
            max_candidates_per_fixture=48,
        )
        mrv_seeds = explore_room_combinations(room, fixtures, step_m=max(step_m, 0.25), max_layouts=180)
        merged_seeds = cpsat_seeds + mrv_seeds[:8]
        candidates = optimize_spacing_combinations(room, merged_seeds, fine_step_m=0.05, max_variants_per_seed=8)

    scorer = score_fn or default_score_room_layout
    seen_sigs: set[tuple[tuple[str, int, float, float, float], ...]] = set()
    scored_list: list[ScoredLayout] = []
    for layout in candidates:
        sig = _layout_signature(layout)
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        scored = scorer(room, layout)
        scored_list.append(scored)

    # Prefer circulation-valid layouts first, then highest score
    scored_list.sort(key=lambda s: (s.circulation_ok, s.total_score), reverse=True)
    return scored_list[:top_k]
