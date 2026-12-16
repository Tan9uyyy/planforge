from __future__ import annotations

from collections import deque

from ..catalog.room_templates import infer_room_type
from ..core.geometry import Rect, euclidean_dist
from ..core.models import Opening, OpeningKind, Room, UtilityPoint, WallSide
from ..rules.plu import wall_solar_weights
from .floorplan_cpsat import AdjacencyRule, SolvedFloorplan, SolvedRoom


def shared_wall_segment(
    room_a: SolvedRoom,
    room_b: SolvedRoom,
) -> tuple[WallSide, float, WallSide, float, float] | None:
    """Find shared wall between room_a and room_b.

    Returns (wall_a, offset_a, wall_b, offset_b, shared_length) or None if non-adjacent.
    """
    a, b = room_a.rect, room_b.rect
    tol = 1e-4

    if abs(a.x2 - b.x1) <= tol:
        y_start = max(a.y1, b.y1)
        y_end = min(a.y2, b.y2)
        if y_end - y_start > tol:
            return (
                "east",
                round(y_start - a.y1, 3),
                "west",
                round(y_start - b.y1, 3),
                round(y_end - y_start, 3),
            )

    if abs(a.x1 - b.x2) <= tol:
        y_start = max(a.y1, b.y1)
        y_end = min(a.y2, b.y2)
        if y_end - y_start > tol:
            return (
                "west",
                round(y_start - a.y1, 3),
                "east",
                round(y_start - b.y1, 3),
                round(y_end - y_start, 3),
            )

    if abs(a.y2 - b.y1) <= tol:
        x_start = max(a.x1, b.x1)
        x_end = min(a.x2, b.x2)
        if x_end - x_start > tol:
            return (
                "south",
                round(x_start - a.x1, 3),
                "north",
                round(x_start - b.x1, 3),
                round(x_end - x_start, 3),
            )

    if abs(a.y1 - b.y2) <= tol:
        x_start = max(a.x1, b.x1)
        x_end = min(a.x2, b.x2)
        if x_end - x_start > tol:
            return (
                "north",
                round(x_start - a.x1, 3),
                "south",
                round(x_start - b.x1, 3),
                round(x_end - x_start, 3),
            )

    return None


def exterior_wall_segments(
    sr: SolvedRoom,
    building_w: float,
    building_h: float,
    void_rects: list[Rect] | None = None,
) -> list[tuple[WallSide, float, float]]:
    """Return exterior wall segments (wall_side, local_offset, seg_length) including void patio borders."""
    tol = 1e-4
    r = sr.rect
    voids = void_rects or []
    segments: list[tuple[WallSide, float, float]] = []

    if abs(r.y2 - building_h) <= tol:
        segments.append(("south", 0.0, round(r.width, 3)))
    if abs(r.y1 - 0.0) <= tol:
        segments.append(("north", 0.0, round(r.width, 3)))
    if abs(r.x1 - 0.0) <= tol:
        segments.append(("west", 0.0, round(r.height, 3)))
    if abs(r.x2 - building_w) <= tol:
        segments.append(("east", 0.0, round(r.height, 3)))

    for v in voids:
        # Room south touches void north
        if abs(r.y2 - v.y1) <= tol:
            xs, xe = max(r.x1, v.x1), min(r.x2, v.x2)
            if xe - xs > tol:
                segments.append(("south", round(xs - r.x1, 3), round(xe - xs, 3)))
        # Room north touches void south
        if abs(r.y1 - v.y2) <= tol:
            xs, xe = max(r.x1, v.x1), min(r.x2, v.x2)
            if xe - xs > tol:
                segments.append(("north", round(xs - r.x1, 3), round(xe - xs, 3)))
        # Room east touches void west
        if abs(r.x2 - v.x1) <= tol:
            ys, ye = max(r.y1, v.y1), min(r.y2, v.y2)
            if ye - ys > tol:
                segments.append(("east", round(ys - r.y1, 3), round(ye - ys, 3)))
        # Room west touches void east
        if abs(r.x1 - v.x2) <= tol:
            ys, ye = max(r.y1, v.y1), min(r.y2, v.y2)
            if ye - ys > tol:
                segments.append(("west", round(ys - r.y1, 3), round(ye - ys, 3)))

    return segments


def _add_door_pair(
    sr_a: SolvedRoom,
    sr_b: SolvedRoom,
    openings_map: dict[str, list[Opening]],
    kind: OpeningKind = "door",
    prefer_open_kitchen: bool = True,
    pmr_required: bool = False,
) -> bool:
    contact = shared_wall_segment(sr_a, sr_b)
    if not contact:
        return False
    wall_a, off_a, wall_b, off_b, shared_len = contact
    if shared_len < 0.80:
        return False

    is_kitchen_living = {sr_a.spec.id, sr_b.spec.id} == {"sejour", "cuisine"}
    if (kind == "archway" or (is_kitchen_living and prefer_open_kitchen)) and shared_len >= 1.80:
        door_kind: OpeningKind = "archway"
        door_w = min(2.20, round(shared_len - 0.20, 2))
        swing = "none"
    elif kind == "sliding" or (pmr_required and shared_len < 1.25):
        door_kind = "sliding_door"
        door_w = min(0.95, round(shared_len - 0.10, 2))
        swing = "sliding"
    else:
        door_kind = "door"
        nominal = 0.90 if pmr_required else 0.88
        door_w = min(nominal, round(shared_len - 0.10, 2))
        swing = "inward_left"

    margin = round((shared_len - door_w) / 2.0, 3)
    openings_map[sr_a.spec.id].append(
        Opening(
            kind=door_kind,
            wall=wall_a,
            offset=round(off_a + margin, 3),
            width=door_w,
            swing=swing,  # type: ignore[arg-type]
            target_room_id=sr_b.spec.id,
        )
    )
    openings_map[sr_b.spec.id].append(
        Opening(
            kind=door_kind,
            wall=wall_b,
            offset=round(off_b + margin, 3),
            width=door_w,
            swing="outward_left" if door_kind == "door" else swing,  # type: ignore[arg-type]
            target_room_id=sr_a.spec.id,
        )
    )
    return True


def build_rooms_with_openings(
    floorplan: SolvedFloorplan,
    adjacencies: list[AdjacencyRule],
    prefer_open_kitchen: bool = True,
    pmr_required: bool = False,
    north_angle_deg: float = 0.0,
) -> dict[str, Room]:
    """Convert solved floorplan into detailed Room objects with intelligent openings and utilities."""
    by_id = {sr.spec.id: sr for sr in floorplan.rooms}
    openings_map: dict[str, list[Opening]] = {sr.spec.id: [] for sr in floorplan.rooms}
    utilities_map: dict[str, list[UtilityPoint]] = {sr.spec.id: [] for sr in floorplan.rooms}
    connected_graph: dict[str, set[str]] = {sr.spec.id: set() for sr in floorplan.rooms}

    # 0. Open archways between segments of composite L/T corridors
    comp_groups = getattr(floorplan, "composite_groups", {}) or {}
    for parent_id, seg_ids in comp_groups.items():
        if len(seg_ids) < 2:
            continue
        root_sr = by_id.get(seg_ids[0])
        if not root_sr:
            continue
        for branch_id in seg_ids[1:]:
            branch_sr = by_id.get(branch_id)
            if not branch_sr:
                continue
            seg_contact = shared_wall_segment(root_sr, branch_sr)
            if seg_contact and seg_contact[4] >= 0.90:
                w_a, o_a, w_b, o_b, s_len = seg_contact
                arch_w = round(s_len - 0.10, 2)
                openings_map[root_sr.spec.id].append(
                    Opening(kind="archway", wall=w_a, offset=round(o_a + 0.05, 3), width=arch_w, swing="none", target_room_id=branch_sr.spec.id)
                )
                openings_map[branch_sr.spec.id].append(
                    Opening(kind="archway", wall=w_b, offset=round(o_b + 0.05, 3), width=arch_w, swing="none", target_room_id=root_sr.spec.id)
                )
                connected_graph[root_sr.spec.id].add(branch_sr.spec.id)
                connected_graph[branch_sr.spec.id].add(root_sr.spec.id)

    # 1. Place doors for required & preferred adjacencies (resolving composite corridor segments)
    for rule in adjacencies:
        if rule.relation == "forbidden" or rule.connection_kind == "none":
            continue
        segs_a = comp_groups.get(rule.room_a, [rule.room_a])
        segs_b = comp_groups.get(rule.room_b, [rule.room_b])
        kind_map: dict[str, OpeningKind] = {
            "archway": "archway",
            "sliding": "sliding_door",
            "door": "door",
            "acoustic_door": "door",
        }
        placed_pair = False
        for sa in segs_a:
            if placed_pair:
                break
            sr_a = by_id.get(sa)
            if not sr_a:
                continue
            for sb in segs_b:
                sr_b = by_id.get(sb)
                if not sr_b:
                    continue
                if sr_b.spec.id in connected_graph[sr_a.spec.id]:
                    placed_pair = True
                    break
                ok = _add_door_pair(
                    sr_a,
                    sr_b,
                    openings_map,
                    kind=kind_map.get(rule.connection_kind, "door"),
                    prefer_open_kitchen=prefer_open_kitchen,
                    pmr_required=pmr_required,
                )
                if ok:
                    connected_graph[sr_a.spec.id].add(sr_b.spec.id)
                    connected_graph[sr_b.spec.id].add(sr_a.spec.id)
                    placed_pair = True
                    break

    # 2. Ensure full house graph connectivity via BFS from entry / circulation / living
    if floorplan.rooms:
        root = next(
            (sr.spec.id for sr in floorplan.rooms if sr.spec.category == "circulation"),
            next(
                (sr.spec.id for sr in floorplan.rooms if sr.spec.category == "living"),
                floorplan.rooms[0].spec.id,
            ),
        )
        while True:
            visited: set[str] = {root}
            q: deque[str] = deque([root])
            while q:
                cur = q.popleft()
                for nxt in connected_graph[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        q.append(nxt)
            if len(visited) == len(floorplan.rooms):
                break
            # Find an unvisited room sharing a wall >= 0.85m with a visited room
            added = False
            for sr_u in floorplan.rooms:
                if sr_u.spec.id in visited:
                    continue
                for v_id in visited:
                    sr_v = by_id[v_id]
                    if _add_door_pair(
                        sr_v, sr_u, openings_map, kind="door", prefer_open_kitchen=prefer_open_kitchen, pmr_required=pmr_required
                    ):
                        connected_graph[sr_v.spec.id].add(sr_u.spec.id)
                        connected_graph[sr_u.spec.id].add(sr_v.spec.id)
                        added = True
                        break
                if added:
                    break
            if not added:
                break

    # 3. Exterior windows, bay windows & main entrance door (respecting L/U/T voids)
    ext_walls_by_room: dict[str, tuple[WallSide, ...]] = {}
    has_front_door = floorplan.floor_index > 0

    for sr in floorplan.rooms:
        ext_segs = exterior_wall_segments(
            sr, floorplan.width_m, floorplan.height_m, floorplan.footprint_voids
        )
        ext_walls_by_room[sr.spec.id] = tuple(dict.fromkeys(seg[0] for seg in ext_segs))
        if not ext_segs:
            continue

        rtype = sr.spec.room_type or infer_room_type(sr.spec.id, sr.spec.category, sr.spec.label)

        if not has_front_door and sr.spec.category == "circulation":
            # Front entrance door on circulation exterior wall (prefer north/west)
            entry_wall, entry_off, seg_len = max(
                ext_segs, key=lambda s: (s[0] in ("north", "west"), s[2])
            )
            door_w = 1.00
            if seg_len >= door_w + 0.20:
                off = round(entry_off + (seg_len - door_w) / 2.0, 3)
                openings_map[sr.spec.id].append(
                    Opening(
                        kind="door",
                        wall=entry_wall,
                        offset=off,
                        width=door_w,
                        swing="inward_left",
                        is_exterior=True,
                    )
                )
                has_front_door = True
                continue

        if rtype == "garage":
            gw_wall, gw_off, seg_len = max(ext_segs, key=lambda s: s[2])
            if seg_len >= 2.50:
                g_w = min(2.60, round(seg_len - 0.30, 2))
                openings_map[sr.spec.id].append(
                    Opening(
                        kind="garage_door",
                        wall=gw_wall,
                        offset=round(gw_off + (seg_len - g_w) / 2.0, 3),
                        width=g_w,
                        swing="none",
                        is_exterior=True,
                    )
                )
                continue

        if sr.spec.requires_exterior:
            # Best facade ranked by real solar azimuth (South > West/East > North)
            prio = wall_solar_weights(north_angle_deg)
            best_wall, best_off, best_len = max(ext_segs, key=lambda s: (prio[s[0]], s[2]))
            target_glazing = sr.area_m2 / 5.5  # Slightly above RE2020 1/6 rule
            if sr.spec.category == "living":
                win_w = round(min(max(2.0, target_glazing / 2.15), best_len * 0.65), 2)
                kind: OpeningKind = "bay_window" if win_w >= 1.75 else "window"
                sill = 0.0 if kind == "bay_window" else 0.90
            else:
                win_w = round(min(max(1.10, target_glazing / 1.25), best_len * 0.55), 2)
                kind = "window"
                sill = 1.00

            if best_len >= win_w + 0.15:
                openings_map[sr.spec.id].append(
                    Opening(
                        kind=kind,
                        wall=best_wall,
                        offset=round(best_off + (best_len - win_w) / 2.0, 3),
                        width=win_w,
                        sill_height=sill,
                        is_exterior=True,
                    )
                )

            # Secondary window on another facade for cross-ventilation & extra RE2020 glazing
            other_segs = [s for s in ext_segs if s[0] != best_wall and s[2] >= 1.40]
            if other_segs and sr.spec.category in ("living", "bedroom"):
                sec_wall, sec_off, sec_len = max(other_segs, key=lambda s: s[2])
                sec_w = round(min(1.20, sec_len * 0.45), 2)
                if sec_w >= 0.80:
                    openings_map[sr.spec.id].append(
                        Opening(
                            kind="window",
                            wall=sec_wall,
                            offset=round(sec_off + (sec_len - sec_w) / 2.0, 3),
                            width=sec_w,
                            sill_height=1.00,
                            is_exterior=True,
                        )
                    )

    # 4. Shared plumbing risers & drain stacks in wet rooms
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
            lx, ly = round(gx - sr.rect.x1, 3), round(gy - sr.rect.y1, 3)
            utilities_map[sr.spec.id].append(UtilityPoint(kind="water_riser", x=lx, y=ly, label="Nourrice EF/ECS"))
            utilities_map[sr.spec.id].append(UtilityPoint(kind="drain_stack", x=lx, y=ly, label="Chute PVC"))

    # 5. Main electrical panel (GTL) & VMC unit
    panel_host = next(
        (sr for sr in floorplan.rooms if sr.spec.category in ("circulation", "utility")),
        floorplan.rooms[0],
    )
    utilities_map[panel_host.spec.id].append(
        UtilityPoint(kind="electrical_panel", x=0.20, y=0.20, label="GTL")
    )
    vmc_host = next(
        (sr for sr in floorplan.rooms if sr.spec.category == "utility"),
        panel_host,
    )
    utilities_map[vmc_host.spec.id].append(
        UtilityPoint(kind="vmc_unit", x=round(vmc_host.rect.width - 0.25, 2), y=0.25, label="VMC")
    )

    rooms: dict[str, Room] = {}
    for sr in floorplan.rooms:
        rtype = sr.spec.room_type or infer_room_type(sr.spec.id, sr.spec.category, sr.spec.label)
        rooms[sr.spec.id] = Room(
            name=sr.spec.label,
            width=sr.rect.width,
            height=sr.rect.height,
            openings=openings_map[sr.spec.id],
            utilities=utilities_map[sr.spec.id],
            room_type=rtype,
            floor_index=floorplan.floor_index,
            exterior_walls=ext_walls_by_room.get(sr.spec.id, ()),
            north_angle_deg=north_angle_deg,
            id=sr.spec.id,
        )
    return rooms
