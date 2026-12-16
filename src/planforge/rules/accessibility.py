from __future__ import annotations

from dataclasses import dataclass, field

from ..core.geometry import OccupancyGrid, Point2D, Rect
from ..core.models import PlacedFixture, Room
from ..solver.interior_solver import check_room_circulation


@dataclass
class RoomAccessibilityAudit:
    room_id: str
    room_name: str
    room_type: str
    has_turning_circle_150: bool
    turning_circle_center: Point2D | None
    min_passage_m: float
    min_door_width_m: float
    lateral_transfer_ok: bool
    score: float
    compliant: bool
    issues: list[str] = field(default_factory=list)


@dataclass
class HouseAccessibilityAudit:
    room_audits: dict[str, RoomAccessibilityAudit] = field(default_factory=dict)
    overall_score: float = 100.0
    compliant: bool = True
    pmr_ground_bedroom_ok: bool = False
    pmr_ground_bath_ok: bool = False
    issues: list[str] = field(default_factory=list)


def _check_lateral_transfer(
    room: Room,
    placements: list[PlacedFixture],
    grid: OccupancyGrid,
) -> bool:
    """Verify 0.80m x 1.30m lateral transfer zone beside WC, shower, or ground-floor bed."""
    targets = [
        p
        for p in placements
        if p.spec.category in ("wc", "bath_shower", "bedroom_bed")
    ]
    if not targets:
        return True

    room_box = Rect(0.0, 0.0, room.width, room.height)
    for p in targets:
        b = p.body
        # Candidate lateral/front transfer zones 0.80m wide
        candidates = [
            Rect(b.x1 - 0.80, b.y1, b.x1, b.y1 + min(1.30, b.height + 0.40)),
            Rect(b.x2, b.y1, b.x2 + 0.80, b.y1 + min(1.30, b.height + 0.40)),
            Rect(b.x1, b.y2, b.x1 + min(1.30, b.width + 0.40), b.y2 + 0.80),
            Rect(b.x1, b.y1 - 0.80, b.x1 + min(1.30, b.width + 0.40), b.y1),
        ]
        ok_one = False
        for z in candidates:
            if not room_box.contains_rect(z):
                continue
            cells = grid.rect_cells(z)
            if cells and all(grid.grid[r][c] == 0 for r, c in cells):
                ok_one = True
                break
        if not ok_one:
            return False
    return True


def audit_room_accessibility(
    room: Room,
    placements: list[PlacedFixture],
    pmr_required: bool = False,
) -> RoomAccessibilityAudit:
    """Audit PMR accessibility (Ø 1.50m circle, >= 0.90m passage, doors, lateral transfers)."""
    circ_ok, min_passage, circle_center = check_room_circulation(room, placements, resolution_m=0.10)
    has_circle = circle_center is not None

    doors = [op for op in room.openings if op.is_door_like and op.kind != "garage_door"]
    min_door_w = min((d.width for d in doors), default=0.90)

    grid = OccupancyGrid(room.width, room.height, resolution_m=0.10)
    for p in placements:
        if p.spec.placement_mode != "ceiling":
            grid.mark_rect(p.body, value=1)

    lateral_ok = _check_lateral_transfer(room, placements, grid)
    issues: list[str] = []

    rtype = room.room_type or "generic"
    needs_circle = rtype in ("kitchen", "living", "bathroom", "bedroom", "circulation")
    if not circ_ok:
        issues.append(f"PMR {room.name}: Circulation bloquée vers un équipement ou une porte.")
    if needs_circle and not has_circle:
        issues.append(f"PMR {room.name}: Cercle de giration Ø 1.50m absent.")
    if min_passage < 0.85:
        issues.append(f"PMR {room.name}: Passage libre minimal {min_passage:.2f}m (< 0.85m).")
    if min_door_w < 0.83:
        issues.append(f"PMR {room.name}: Porte étroite {min_door_w:.2f}m (0.90m nominal recommandé).")
    if rtype in ("bathroom", "wc", "bedroom") and not lateral_ok:
        issues.append(f"PMR {room.name}: Espace d'usage latéral 0.80m manquant près WC/douche/lit.")

    score = 100.0
    if not circ_ok:
        score -= 50.0
    if needs_circle and not has_circle:
        score -= 28.0 if pmr_required else 14.0
    if min_passage < 0.90:
        score -= max(0.0, (0.90 - min_passage) * 60.0)
    if min_door_w < 0.85:
        score -= 12.0
    if rtype in ("bathroom", "wc", "bedroom") and not lateral_ok:
        score -= 15.0 if pmr_required else 8.0

    score = max(0.0, min(100.0, round(score, 1)))
    compliant = circ_ok and (not pmr_required or (not issues))

    return RoomAccessibilityAudit(
        room_id=room.id or room.name,
        room_name=room.name,
        room_type=rtype,
        has_turning_circle_150=has_circle,
        turning_circle_center=circle_center,
        min_passage_m=min_passage,
        min_door_width_m=round(min_door_w, 2),
        lateral_transfer_ok=lateral_ok,
        score=score,
        compliant=compliant,
        issues=issues,
    )


def audit_house_accessibility(
    rooms_with_placements: list[tuple[Room, list[PlacedFixture]]],
    pmr_required: bool = False,
) -> HouseAccessibilityAudit:
    """Audit PMR accessibility across all rooms in the house."""
    audits: dict[str, RoomAccessibilityAudit] = {}
    all_issues: list[str] = []

    for room, placements in rooms_with_placements:
        rid = room.id or room.name
        a = audit_room_accessibility(room, placements, pmr_required=pmr_required)
        audits[rid] = a
        all_issues.extend(a.issues)

    # Check ground-floor accessible unit (RDC bedroom + RDC bathroom/WC)
    ground_rooms = [a for a in audits.values() if any(
        r.id == a.room_id and r.floor_index == 0 for r, _ in rooms_with_placements
    )]
    ground_bed_ok = any(
        a.room_type in ("bedroom", "bedroom_child") and a.has_turning_circle_150
        for a in ground_rooms
    )
    ground_bath_ok = any(
        a.room_type == "bathroom" and a.has_turning_circle_150
        for a in ground_rooms
    )

    if pmr_required:
        if not ground_bed_ok:
            all_issues.append("PMR RDC: Aucune chambre accessible avec cercle 1.50m au rez-de-chaussée.")
        if not ground_bath_ok:
            all_issues.append("PMR RDC: Aucune salle d'eau accessible avec cercle 1.50m au rez-de-chaussée.")

    avg_score = sum(a.score for a in audits.values()) / len(audits) if audits else 100.0
    if pmr_required and (not ground_bed_ok or not ground_bath_ok):
        avg_score = max(0.0, avg_score - 15.0)

    return HouseAccessibilityAudit(
        room_audits=audits,
        overall_score=round(avg_score, 1),
        compliant=len(all_issues) == 0,
        pmr_ground_bedroom_ok=ground_bed_ok,
        pmr_ground_bath_ok=ground_bath_ok,
        issues=all_issues,
    )
