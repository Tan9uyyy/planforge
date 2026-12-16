from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Literal

from ..core.geometry import Rect, manhattan_dist
from ..core.models import PlacedFixture, Room, WallSide


@dataclass(frozen=True)
class CircuitBreaker:
    id: str
    label: str
    rating_amps: int
    wire_section_mm2: float
    rcd_type: Literal["A", "AC"] = "AC"


@dataclass(frozen=True)
class ElectricalPoint:
    id: str
    kind: Literal[
        "socket_16a",
        "socket_32a",
        "hood_socket",
        "switch",
        "dcl_ceiling",
        "rj45",
        "tv_outlet",
        "irve_32a",
    ]
    x: float
    y: float
    z: float  # Mounting height from finished floor (m)
    circuit_id: str
    label: str
    wall: WallSide | None = None


@dataclass
class ElectricalPlan:
    room_name: str
    circuits: list[CircuitBreaker] = field(default_factory=list)
    points: list[ElectricalPoint] = field(default_factory=list)
    estimated_cable_length_m: float = 0.0
    compliant: bool = True
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RCDGroup:
    id: str
    rcd_type: Literal["A", "AC"]
    rating_amps: int
    circuits: list[CircuitBreaker]


@dataclass
class HouseElectricalSchedule:
    room_plans: dict[str, ElectricalPlan] = field(default_factory=dict)
    rcd_groups: list[RCDGroup] = field(default_factory=list)
    total_circuits: int = 0
    total_points: int = 0
    total_cable_length_m: float = 0.0
    compliant: bool = True
    compliance_score: float = 100.0
    warnings: list[str] = field(default_factory=list)


def _wall_point(room: Room, wall: WallSide, offset: float, inset: float = 0.05) -> tuple[float, float]:
    """Compute (x, y) coordinates slightly inside the wall face for CAD readability."""
    if wall == "north":
        return (round(offset, 3), inset)
    if wall == "south":
        return (round(offset, 3), round(room.height - inset, 3))
    if wall == "west":
        return (inset, round(offset, 3))
    return (round(room.width - inset, 3), round(offset, 3))


def _is_forbidden_zone(wall: WallSide, offset: float, placements: list[PlacedFixture]) -> bool:
    """NF C 15-100: forbid standard sockets above sink basins and cooking hobs."""
    for p in placements:
        if p.wall != wall:
            continue
        if p.spec.id in ("evier", "evier_double", "cuisson", "cuisson_piano"):
            start = p.offset - 0.05
            end = p.offset + p.spec.width + 0.05
            if start <= offset <= end:
                return True
    return False


def _overlaps_opening(room: Room, wall: WallSide, offset: float, margin: float = 0.12) -> bool:
    for op in room.openings:
        if op.wall == wall and op.offset - margin <= offset <= op.offset + op.width + margin:
            return True
    return False


def _place_entry_switch(
    room: Room,
    circuit_id: str,
    prefix: str = "",
) -> tuple[ElectricalPoint | None, tuple[WallSide, float] | None]:
    doors = [op for op in room.openings if op.is_door_like]
    if not doors:
        sx, sy = _wall_point(room, "north", min(0.25, room.width / 2.0))
        return (
            ElectricalPoint(
                id=f"{prefix}SW_1",
                kind="switch",
                x=sx,
                y=sy,
                z=1.10,
                circuit_id=circuit_id,
                label="Interrupteur",
                wall="north",
            ),
            ("north", min(0.25, room.width / 2.0)),
        )
    door = doors[0]
    max_wall_len = room.width if door.wall in ("north", "south") else room.height
    switch_offset = (
        door.offset + door.width + 0.15
        if door.offset + door.width + 0.25 <= max_wall_len
        else max(0.15, door.offset - 0.15)
    )
    sx, sy = _wall_point(room, door.wall, switch_offset)
    return (
        ElectricalPoint(
            id=f"{prefix}SW_1",
            kind="switch",
            x=sx,
            y=sy,
            z=1.10,
            circuit_id=circuit_id,
            label="Interrupteur entrée",
            wall=door.wall,
        ),
        (door.wall, switch_offset),
    )


def _distribute_wall_sockets(
    room: Room,
    target_count: int,
    circuit_id: str,
    existing_points: list[ElectricalPoint],
    forbidden_rects: list[Rect] | None = None,
    z: float = 0.30,
    id_prefix: str = "PC",
    kind: Literal["socket_16a", "rj45", "tv_outlet"] = "socket_16a",
) -> list[ElectricalPoint]:
    added: list[ElectricalPoint] = []
    forbidden = forbidden_rects or []
    walls: list[WallSide] = ["north", "east", "south", "west"]
    all_pts = list(existing_points)

    for wall in walls:
        if len(added) >= target_count:
            break
        max_len = room.width if wall in ("north", "south") else room.height
        pos = 0.35
        while pos <= max_len - 0.25 and len(added) < target_count:
            if not _overlaps_opening(room, wall, pos, margin=0.10):
                cx, cy = _wall_point(room, wall, pos)
                in_forbidden = any(fr.contains_point(cx, cy, tol=0.01) for fr in forbidden)
                too_close = any(manhattan_dist((cx, cy), (pt.x, pt.y)) < 0.35 for pt in all_pts)
                if not in_forbidden and not too_close:
                    idx = len(added) + 1
                    pt = ElectricalPoint(
                        id=f"{id_prefix}_{idx}",
                        kind=kind,
                        x=cx,
                        y=cy,
                        z=z,
                        circuit_id=circuit_id,
                        label=f"{kind.upper()} #{idx}",
                        wall=wall,
                    )
                    added.append(pt)
                    all_pts.append(pt)
            pos += 0.70
    return added


def generate_kitchen_electrical_plan(
    room: Room,
    placements: list[PlacedFixture],
) -> ElectricalPlan:
    """Generate an NF C 15-100 compliant electrical layout for a kitchen."""
    area = room.width * room.height
    min_general_sockets = 3 if area <= 4.0 else 6
    min_worktop_sockets = 2 if area <= 4.0 else 4

    circuits: list[CircuitBreaker] = [
        CircuitBreaker("C_LIGHT_1", "Kitchen Ceiling Lighting (DCL)", 16, 1.5, "AC"),
        CircuitBreaker("C_SOCK_K1", "Kitchen Dedicated 16A Sockets", 20, 2.5, "AC"),
        CircuitBreaker("C_HOB_32A", "Cooking Hob Dedicated Circuit", 32, 6.0, "A"),
    ]

    points: list[ElectricalPoint] = []
    warnings: list[str] = []

    points.append(
        ElectricalPoint(
            id="DCL_1",
            kind="dcl_ceiling",
            x=round(room.width / 2.0, 3),
            y=round(room.height / 2.0, 3),
            z=2.50,
            circuit_id="C_LIGHT_1",
            label="DCL Ceiling Light",
        )
    )

    doors = [op for op in room.openings if op.is_door_like]
    if doors:
        door = doors[0]
        max_wall_len = room.width if door.wall in ("north", "south") else room.height
        switch_offset = (
            door.offset + door.width + 0.15
            if door.offset + door.width + 0.25 <= max_wall_len
            else max(0.15, door.offset - 0.15)
        )
        sx, sy = _wall_point(room, door.wall, switch_offset)
        points.append(
            ElectricalPoint(
                id="SW_1",
                kind="switch",
                x=sx,
                y=sy,
                z=1.10,
                circuit_id="C_LIGHT_1",
                label="Light Switch",
                wall=door.wall,
            )
        )
        sock_offset = min(max_wall_len - 0.10, switch_offset + 0.12)
        px, py = _wall_point(room, door.wall, sock_offset)
        points.append(
            ElectricalPoint(
                id="PC_ENTRY",
                kind="socket_16a",
                x=px,
                y=py,
                z=1.10,
                circuit_id="C_SOCK_K1",
                label="16A Socket (Entry/PMR)",
                wall=door.wall,
            )
        )

    for p in placements:
        mid = p.offset + p.spec.width / 2.0
        fx, fy = _wall_point(room, p.wall, mid)

        if p.spec.id in ("cuisson", "cuisson_piano"):
            points.append(
                ElectricalPoint(
                    id="PC_32A_HOB",
                    kind="socket_32a",
                    x=fx,
                    y=fy,
                    z=0.30,
                    circuit_id="C_HOB_32A",
                    label="32A Hob Outlet (6mm2)",
                    wall=p.wall,
                )
            )
            hx, hy = _wall_point(room, p.wall, min(mid + 0.15, p.offset + p.spec.width - 0.05))
            c_hood = CircuitBreaker("C_HOOD", "Extractor Hood", 20, 2.5, "AC")
            circuits.append(c_hood)
            points.append(
                ElectricalPoint(
                    id="PC_HOOD",
                    kind="hood_socket",
                    x=hx,
                    y=hy,
                    z=1.85,
                    circuit_id=c_hood.id,
                    label="16A Hood Socket (1.85m)",
                    wall=p.wall,
                )
            )
        elif p.spec.id in ("frigo", "frigo_americain", "lave_vaisselle", "four", "four_colonne"):
            cid = f"C_SPEC_{p.spec.id.upper()}"
            rcd_t: Literal["A", "AC"] = "A" if p.spec.id == "lave_vaisselle" else "AC"
            circuits.append(CircuitBreaker(cid, f"Dedicated {p.spec.label}", 20, 2.5, rcd_t))
            points.append(
                ElectricalPoint(
                    id=f"PC_{p.spec.id.upper()}",
                    kind="socket_16a",
                    x=fx,
                    y=fy,
                    z=0.30,
                    circuit_id=cid,
                    label=f"16A {p.spec.label}",
                    wall=p.wall,
                )
            )

    worktops = [p for p in placements if p.spec.id in ("plan_travail", "plan_travail_grand")]
    worktop_sockets_placed = 0

    for wt in worktops:
        slots = [wt.offset + wt.spec.width * frac for frac in (0.20, 0.40, 0.60, 0.80)]
        for pos in slots:
            if worktop_sockets_placed >= min_worktop_sockets:
                break
            if not _is_forbidden_zone(wt.wall, pos, placements):
                wx, wy = _wall_point(room, wt.wall, pos)
                worktop_sockets_placed += 1
                points.append(
                    ElectricalPoint(
                        id=f"PC_WT_{worktop_sockets_placed}",
                        kind="socket_16a",
                        x=wx,
                        y=wy,
                        z=1.10,
                        circuit_id="C_SOCK_K1",
                        label=f"16A Worktop #{worktop_sockets_placed}",
                        wall=wt.wall,
                    )
                )

    general_sockets = [pt for pt in points if pt.circuit_id == "C_SOCK_K1"]
    walls: list[WallSide] = ["north", "east", "south", "west"]
    for wall in walls:
        if len(general_sockets) >= min_general_sockets:
            break
        max_len = room.width if wall in ("north", "south") else room.height
        candidate_pos = 0.25
        while candidate_pos <= max_len - 0.25 and len(general_sockets) < min_general_sockets:
            if not _is_forbidden_zone(wall, candidate_pos, placements) and not _overlaps_opening(
                room, wall, candidate_pos
            ):
                cx, cy = _wall_point(room, wall, candidate_pos)
                too_close = any(manhattan_dist((cx, cy), (g.x, g.y)) < 0.35 for g in general_sockets)
                if not too_close:
                    idx = len(general_sockets) + 1
                    pt = ElectricalPoint(
                        id=f"PC_GEN_{idx}",
                        kind="socket_16a",
                        x=cx,
                        y=cy,
                        z=0.30,
                        circuit_id="C_SOCK_K1",
                        label=f"16A General #{idx}",
                        wall=wall,
                    )
                    points.append(pt)
                    general_sockets.append(pt)
            candidate_pos += 0.60

    if worktop_sockets_placed < min_worktop_sockets:
        warnings.append(
            f"NF C 15-100: Only {worktop_sockets_placed}/{min_worktop_sockets} worktop sockets placed."
        )
    if len(general_sockets) < min_general_sockets:
        warnings.append(
            f"NF C 15-100: Only {len(general_sockets)}/{min_general_sockets} general sockets placed."
        )
    if len(general_sockets) > 6:
        warnings.append("NF C 15-100: Max 6 sockets per 20A kitchen circuit exceeded; split circuit.")

    panels = [u for u in room.utilities if u.kind == "electrical_panel"]
    panel_xy = (panels[0].x, panels[0].y) if panels else (0.0, 0.0)
    total_cable = sum(
        manhattan_dist(panel_xy, (pt.x, pt.y)) + abs(2.50 - pt.z) + 1.20
        for pt in points
    )

    return ElectricalPlan(
        room_name=room.name,
        circuits=circuits,
        points=points,
        estimated_cable_length_m=round(total_cable, 2),
        compliant=len(warnings) == 0,
        warnings=warnings,
    )


def generate_room_electrical_plan(
    room: Room,
    placements: list[PlacedFixture],
    panel_distance_m: float = 0.0,
) -> ElectricalPlan:
    """Generate an NF C 15-100 compliant electrical plan for any residential room type."""
    rtype = room.room_type or "generic"
    if rtype == "kitchen":
        plan = generate_kitchen_electrical_plan(room, placements)
        if panel_distance_m > 0:
            plan.estimated_cable_length_m = round(
                plan.estimated_cable_length_m + panel_distance_m * len(plan.circuits), 2
            )
        return plan

    area = room.width * room.height
    tag = (room.id or rtype).upper()[:8]
    c_light = CircuitBreaker(f"C_L_{tag}", f"Éclairage {room.name}", 16, 1.5, "AC")
    c_sock = CircuitBreaker(f"C_P_{tag}", f"Prises 16A {room.name}", 20, 2.5, "AC")
    circuits: list[CircuitBreaker] = [c_light, c_sock]
    points: list[ElectricalPoint] = [
        ElectricalPoint(
            id=f"{tag}_DCL",
            kind="dcl_ceiling",
            x=round(room.width / 2.0, 3),
            y=round(room.height / 2.0, 3),
            z=2.50,
            circuit_id=c_light.id,
            label="DCL Plafond",
        )
    ]
    warnings: list[str] = []

    # Wet volumes for bathroom NF C 15-100 Volume 0/1/2 checks
    vol1_boxes: list[Rect] = []
    vol2_boxes: list[Rect] = []
    if rtype == "bathroom":
        for p in placements:
            if "bath_volume" in p.spec.tags:
                vol1_boxes.append(p.body)
                vol2_boxes.append(p.body.expanded(0.60))

    sw_pt, sw_info = _place_entry_switch(room, c_light.id, prefix=f"{tag}_")
    if sw_pt is not None:
        if rtype == "bathroom" and any(v2.contains_point(sw_pt.x, sw_pt.y) for v2 in vol2_boxes):
            # Move switch outside Volume 2 along doorway or free wall
            safe_pts = _distribute_wall_sockets(
                room, 1, c_light.id, points, forbidden_rects=vol2_boxes, z=1.10, id_prefix=f"{tag}_SW"
            )
            if safe_pts:
                points.append(
                    ElectricalPoint(
                        id=f"{tag}_SW_1",
                        kind="switch",
                        x=safe_pts[0].x,
                        y=safe_pts[0].y,
                        z=1.10,
                        circuit_id=c_light.id,
                        label="Interrupteur hors Vol.2",
                        wall=safe_pts[0].wall,
                    )
                )
            else:
                warnings.append("NF C 15-100 SDB: Impossible de placer l'interrupteur hors Volume 2.")
        else:
            points.append(sw_pt)

    # Room-specific socket quotas & RJ45 / dedicated circuits
    if rtype == "living":
        req_sockets = max(5, math.ceil(area / 4.0))
        c_rj = CircuitBreaker(f"C_RJ_{tag}", "Réseau Communication RJ45", 16, 1.5, "AC")
        circuits.append(c_rj)
        points.extend(_distribute_wall_sockets(room, req_sockets, c_sock.id, points, id_prefix=f"{tag}_PC"))
        points.extend(_distribute_wall_sockets(room, 2, c_rj.id, points, z=0.30, id_prefix=f"{tag}_RJ", kind="rj45"))
        tv = next((p for p in placements if "tv" in p.spec.tags), None)
        if tv:
            tx, ty = _wall_point(room, tv.wall, tv.offset + tv.spec.width / 2.0)
            points.append(
                ElectricalPoint(f"{tag}_TV", "tv_outlet", tx, ty, 0.30, c_rj.id, "Prise TV/Coax", tv.wall)
            )
        if len([pt for pt in points if pt.kind == "socket_16a"]) < req_sockets:
            warnings.append(f"NF C 15-100 Séjour: Moins de {req_sockets} prises 16A placées.")

    elif rtype in ("bedroom", "bedroom_child"):
        req_sockets = 3
        c_rj = CircuitBreaker(f"C_RJ_{tag}", f"RJ45 {room.name}", 16, 1.5, "AC")
        circuits.append(c_rj)
        points.extend(_distribute_wall_sockets(room, req_sockets, c_sock.id, points, id_prefix=f"{tag}_PC"))
        points.extend(_distribute_wall_sockets(room, 1, c_rj.id, points, id_prefix=f"{tag}_RJ", kind="rj45"))
        if len([pt for pt in points if pt.kind == "socket_16a"]) < req_sockets:
            warnings.append(f"NF C 15-100 {room.name}: Moins de {req_sockets} prises 16A placées.")

    elif rtype == "office":
        req_sockets = 4
        c_rj = CircuitBreaker(f"C_RJ_{tag}", f"RJ45 {room.name}", 16, 1.5, "AC")
        circuits.append(c_rj)
        points.extend(_distribute_wall_sockets(room, req_sockets, c_sock.id, points, id_prefix=f"{tag}_PC"))
        points.extend(_distribute_wall_sockets(room, 2, c_rj.id, points, id_prefix=f"{tag}_RJ", kind="rj45"))

    elif rtype == "bathroom":
        # Vasque socket MUST be outside Volume 2
        vasque = next((p for p in placements if p.spec.category == "bath_sink"), None)
        placed_bath_sock = False
        if vasque:
            vx, vy = _wall_point(room, vasque.wall, vasque.offset + vasque.spec.width / 2.0)
            if not any(v2.contains_point(vx, vy) for v2 in vol2_boxes):
                points.append(
                    ElectricalPoint(
                        f"{tag}_PC_VASQ", "socket_16a", vx, vy, 1.10, c_sock.id, "Prise 16A Vasque (hors Vol.2)", vasque.wall
                    )
                )
                placed_bath_sock = True
        if not placed_bath_sock:
            extra = _distribute_wall_sockets(
                room, 1, c_sock.id, points, forbidden_rects=vol2_boxes, z=1.10, id_prefix=f"{tag}_PC"
            )
            points.extend(extra)
            if not extra:
                warnings.append("NF C 15-100 SDB: Aucune prise 16A plaçable hors Volume 2 (60cm douche/baignoire).")

        towel = next((p for p in placements if p.spec.id == "seche_serviettes"), None)
        if towel:
            c_rad = CircuitBreaker(f"C_RAD_{tag}", "Sèche-serviettes dédié", 16, 1.5, "AC")
            circuits.append(c_rad)
            rx, ry = _wall_point(room, towel.wall, towel.offset + towel.spec.width / 2.0)
            if any(v1.contains_point(rx, ry) for v1 in vol1_boxes):
                warnings.append("NF C 15-100 SDB: Sèche-serviettes trop proche (Volume 1 interdit).")
            points.append(
                ElectricalPoint(f"{tag}_RAD", "socket_16a", rx, ry, 1.20, c_rad.id, "Sortie câble Radiateur", towel.wall)
            )

    elif rtype == "utility":
        points.extend(_distribute_wall_sockets(room, 2, c_sock.id, points, id_prefix=f"{tag}_PC"))
        for p in placements:
            if p.spec.requires_dedicated_circuit:
                cid = f"C_{p.spec.id.upper()}"
                rcd_t = "A" if p.spec.id == "lave_linge" else "AC"
                circuits.append(CircuitBreaker(cid, f"Dédié {p.spec.label}", 20, 2.5, rcd_t))
                px, py = _wall_point(room, p.wall, p.offset + p.spec.width / 2.0)
                points.append(
                    ElectricalPoint(f"{tag}_{p.spec.id.upper()}", "socket_16a", px, py, 0.40, cid, p.spec.label, p.wall)
                )

    elif rtype == "garage":
        points.extend(_distribute_wall_sockets(room, 2, c_sock.id, points, z=1.10, id_prefix=f"{tag}_PC"))
        irve = next((p for p in placements if p.spec.id == "borne_irve"), None)
        if irve:
            c_irve = CircuitBreaker("C_IRVE_32A", "Borne recharge VE 7.4kW", 32, 10.0, "A")
            circuits.append(c_irve)
            ix, iy = _wall_point(room, irve.wall, irve.offset + irve.spec.width / 2.0)
            points.append(
                ElectricalPoint(f"{tag}_IRVE", "irve_32a", ix, iy, 1.20, c_irve.id, "Borne IRVE 32A", irve.wall)
            )

    else:  # wc / circulation / generic
        if rtype == "circulation":
            points.extend(_distribute_wall_sockets(room, 1, c_sock.id, points, z=1.10, id_prefix=f"{tag}_PC"))

    panels = [u for u in room.utilities if u.kind == "electrical_panel"]
    panel_xy = (panels[0].x, panels[0].y) if panels else (0.0, 0.0)
    local_cable = sum(
        manhattan_dist(panel_xy, (pt.x, pt.y)) + abs(2.50 - pt.z) + 1.0
        for pt in points
    )
    total_cable = local_cable + panel_distance_m * max(1, len(circuits))

    return ElectricalPlan(
        room_name=room.name,
        circuits=circuits,
        points=points,
        estimated_cable_length_m=round(total_cable, 2),
        compliant=len(warnings) == 0,
        warnings=warnings,
    )


def compile_house_electrical_panel(
    room_plans: dict[str, ElectricalPlan],
) -> HouseElectricalSchedule:
    """Group all room circuits onto NF C 15-100 30mA Type A/AC RCDs (max 8 breakers per RCD)."""
    type_a: list[CircuitBreaker] = []
    type_ac: list[CircuitBreaker] = []
    warnings: list[str] = []

    for rid, plan in room_plans.items():
        warnings.extend(plan.warnings)
        for c in plan.circuits:
            if c.rcd_type == "A":
                type_a.append(c)
            else:
                type_ac.append(c)

    rcd_groups: list[RCDGroup] = []
    for idx in range(0, max(1, len(type_a)), 8):
        chunk = type_a[idx : idx + 8]
        if chunk:
            rcd_groups.append(RCDGroup(f"ID_A_{len(rcd_groups) + 1}", "A", 63, chunk))
    for idx in range(0, max(1, len(type_ac)), 8):
        chunk = type_ac[idx : idx + 8]
        if chunk:
            rcd_groups.append(RCDGroup(f"ID_AC_{len(rcd_groups) + 1}", "AC", 40, chunk))

    total_circuits = len(type_a) + len(type_ac)
    total_points = sum(len(p.points) for p in room_plans.values())
    total_cable = round(sum(p.estimated_cable_length_m for p in room_plans.values()), 2)
    score = max(0.0, 100.0 - len(warnings) * 18.0)

    return HouseElectricalSchedule(
        room_plans=room_plans,
        rcd_groups=rcd_groups,
        total_circuits=total_circuits,
        total_points=total_points,
        total_cable_length_m=total_cable,
        compliant=len(warnings) == 0,
        compliance_score=round(score, 1),
        warnings=warnings,
    )
