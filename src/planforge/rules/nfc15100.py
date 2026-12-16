from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal
from ..core.geometry import manhattan_dist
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
    kind: Literal["socket_16a", "socket_32a", "hood_socket", "switch", "dcl_ceiling"]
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
        if p.spec.id in ("evier", "cuisson"):
            start = p.offset - 0.05
            end = p.offset + p.spec.width + 0.05
            if start <= offset <= end:
                return True
    return False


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

    # 1. Ceiling DCL lighting point (room center)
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

    # 2. Entry switch + mandatory accessible 16A socket (0.90m - 1.30m height)
    doors = [op for op in room.openings if op.kind == "door"]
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

    # 3. Specialized appliances (32A hob, hood socket >= 1.80m, 20A fridge/dishwasher/oven)
    for p in placements:
        mid = p.offset + p.spec.width / 2.0
        fx, fy = _wall_point(room, p.wall, mid)

        if p.spec.id == "cuisson":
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
            # Dedicated extractor hood socket allowed above hob at z >= 1.80m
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
        elif p.spec.id in ("frigo", "lave_vaisselle", "four"):
            cid = f"C_SPEC_{p.spec.id.upper()}"
            circuits.append(CircuitBreaker(cid, f"Dedicated {p.spec.label}", 20, 2.5, "AC"))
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

    # 4. Worktop 16A sockets (at least 4 above worktop for kitchens > 4 m2, outside sink/hob)
    worktops = [p for p in placements if p.spec.id == "plan_travail"]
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

    # 5. Complete up to min_general_sockets (6 total) along free wall segments
    general_sockets = [pt for pt in points if pt.circuit_id == "C_SOCK_K1"]
    walls: list[WallSide] = ["north", "east", "south", "west"]
    for wall in walls:
        if len(general_sockets) >= min_general_sockets:
            break
        max_len = room.width if wall in ("north", "south") else room.height
        candidate_pos = 0.25
        while candidate_pos <= max_len - 0.25 and len(general_sockets) < min_general_sockets:
            if not _is_forbidden_zone(wall, candidate_pos, placements):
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

    # 6. Compliance audit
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

    # 7. Estimate ICTA conduit length from electrical panel (or room origin)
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