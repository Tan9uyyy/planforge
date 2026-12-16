from __future__ import annotations

from dataclasses import dataclass, field

from ..core.geometry import euclidean_dist, line_of_sight_clear
from ..core.models import PlacedFixture, Room


@dataclass
class RoomErgonomicsAudit:
    room_id: str
    score: float
    kitchen_triangle_m: float | None = None
    tv_viewing_distance_m: float | None = None
    bed_bilateral_access: bool | None = None
    privacy_ok: bool = True
    dead_crevices_count: int = 0
    occupancy_ratio: float = 0.0
    storage_linear_m: float = 0.0
    issues: list[str] = field(default_factory=list)


def audit_room_ergonomics(
    room: Room,
    placements: list[PlacedFixture],
) -> RoomErgonomicsAudit:
    """Detailed room-level ergonomic audit (triangles, TV sightline, bed access, privacy, crevices, storage)."""
    by_id = {p.spec.id: p for p in placements}
    issues: list[str] = []

    # 1. Kitchen triangle (evier - cuisson - frigo)
    tri_m: float | None = None
    sink = by_id.get("evier") or by_id.get("evier_double")
    hob = by_id.get("cuisson") or by_id.get("cuisson_piano")
    fridge = by_id.get("frigo") or by_id.get("frigo_americain")
    if sink and hob and fridge:
        tri_m = round(
            euclidean_dist(sink.body.center, hob.body.center)
            + euclidean_dist(hob.body.center, fridge.body.center)
            + euclidean_dist(fridge.body.center, sink.body.center),
            2,
        )
        if tri_m > 7.0:
            issues.append(f"Cuisine: Triangle d'activité étiré ({tri_m:.1f}m > 7.0m).")

    # 2. Living TV-sofa viewing distance & clear sightline
    tv_dist: float | None = None
    tv = by_id.get("meuble_tv")
    sofa = by_id.get("canape_3p") or by_id.get("canape_angle")
    if tv and sofa:
        tv_dist = round(euclidean_dist(tv.body.center, sofa.body.center), 2)
        if tv_dist < 1.8 or tv_dist > 5.0:
            issues.append(f"Séjour: Distance TV-canapé sous-optimale ({tv_dist:.1f}m).")
        obstacles = [
            p.body
            for p in placements
            if p.spec.id not in (tv.spec.id, sofa.spec.id) and p.spec.height > 0.70
        ]
        if not line_of_sight_clear(sofa.body.center, tv.body.center, obstacles):
            issues.append("Séjour: Ligne de vue canapé → TV obstruée par un meuble haut.")

    # 3. Double bed bilateral access (>= 0.50m free on both sides)
    bed_bilat: bool | None = None
    double_bed = by_id.get("lit_140") or by_id.get("lit_160") or by_id.get("lit_180")
    if double_bed:
        bed_bilat = len(double_bed.side_clearances) >= 2
        if not bed_bilat:
            issues.append("Chambre: Accès bilatéral au lit double manquant.")

    # 4. Privacy check: avoid direct sightline from door to WC or bed head if possible
    privacy_ok = True
    doors = [op for op in room.openings if op.is_door_like]
    wc = by_id.get("wc_suspendu")
    if wc and doors:
        for d in doors:
            dc = (
                (d.offset + d.width / 2.0, 0.0)
                if d.wall == "north"
                else (d.offset + d.width / 2.0, room.height)
                if d.wall == "south"
                else (0.0, d.offset + d.width / 2.0)
                if d.wall == "west"
                else (room.width, d.offset + d.width / 2.0)
            )
            if euclidean_dist(dc, wc.body.center) < 1.1:
                privacy_ok = False
                issues.append("Intimité: WC placé directement face à l'entrée (< 1.1m).")

    # 5. Dead crevices (0.04m - 0.28m unusable gaps)
    crevices = 0
    for i, p in enumerate(placements):
        if p.spec.placement_mode == "ceiling":
            continue
        b = p.body
        if p.spec.placement_mode == "wall":
            for gap in (b.x1, room.width - b.x2, b.y1, room.height - b.y2):
                if 0.04 < gap < 0.25:
                    crevices += 1
        for j in range(i + 1, len(placements)):
            if placements[j].spec.placement_mode == "ceiling":
                continue
            d = b.distance_to_rect(placements[j].body)
            if 0.04 < d < 0.28:
                crevices += 1

    room_area = max(0.5, room.width * room.height)
    occ_area = sum(p.body.area for p in placements if p.spec.placement_mode != "ceiling")
    occ_ratio = round(occ_area / room_area, 3)

    storage_m = round(
        sum(
            max(p.body.width, p.body.height)
            for p in placements
            if "storage" in p.spec.tags
        ),
        2,
    )

    score = 92.0
    if tri_m is not None:
        score -= max(0.0, abs(tri_m - 4.5) - 0.8) * 10.0
    if tv_dist is not None and (tv_dist < 2.0 or tv_dist > 4.5):
        score -= 10.0
    if bed_bilat is False:
        score -= 12.0
    if not privacy_ok:
        score -= 10.0
    score -= crevices * 7.0
    if occ_ratio > 0.65:
        score -= (occ_ratio - 0.65) * 60.0

    return RoomErgonomicsAudit(
        room_id=room.id or room.name,
        score=round(max(0.0, min(100.0, score)), 1),
        kitchen_triangle_m=tri_m,
        tv_viewing_distance_m=tv_dist,
        bed_bilateral_access=bed_bilat,
        privacy_ok=privacy_ok,
        dead_crevices_count=crevices,
        occupancy_ratio=occ_ratio,
        storage_linear_m=storage_m,
        issues=issues,
    )
