from __future__ import annotations

from dataclasses import dataclass, field

from ..core.geometry import Rect, euclidean_dist
from ..core.models import PlacedFixture, Room
from ..solver.floorplan_cpsat import SolvedFloorplan
from .plu import wall_cardinal_weights


@dataclass
class BioclimaticAudit:
    total_floor_area_m2: float
    total_glazing_m2: float
    glazing_ratio: float
    re2020_glazing_ok: bool
    south_living_ratio: float
    east_bedroom_ratio: float
    north_buffer_ratio: float
    envelope_compactness_sv: float
    cross_ventilation_ratio: float
    glare_issues: list[str] = field(default_factory=list)
    score: float = 0.0
    details: dict[str, float] = field(default_factory=dict)


def _exterior_envelope_area(floors: list[SolvedFloorplan], ceiling_height_m: float) -> tuple[float, float]:
    """Compute exterior thermal loss area S (walls + roof + ground slab) and heated volume V."""
    total_wall_len = 0.0
    total_slab_area = 0.0
    total_volume = 0.0

    for fp in floors:
        voids = fp.footprint_voids
        net_area = fp.width_m * fp.height_m - sum(v.area for v in voids)
        total_slab_area += max(0.0, net_area)
        total_volume += max(0.0, net_area) * ceiling_height_m

        # Outer bounding perimeter + cutout inner perimeter approximates exterior walls accurately
        outer_perim = 2.0 * (fp.width_m + fp.height_m)
        # For corner/patio voids, perimeter length stays equal or adds 2 edges for U/T cutouts
        extra_perim = 0.0
        for v in voids:
            on_w = abs(v.x1) < 1e-4 or abs(v.x2 - fp.width_m) < 1e-4
            on_h = abs(v.y1) < 1e-4 or abs(v.y2 - fp.height_m) < 1e-4
            if on_w and on_h:
                extra_perim += 0.0  # L-shape corner cutout preserves perimeter
            elif on_w or on_h:
                extra_perim += 2.0 * (v.height if on_w else v.width)  # U-shape adds 2 inner edges
            else:
                extra_perim += v.perimeter
        total_wall_len += outer_perim + extra_perim

    wall_area = total_wall_len * ceiling_height_m
    # Ground slab (top floor roof + ground floor slab)
    roof_and_slab = (floors[0].width_m * floors[0].height_m - sum(v.area for v in floors[0].footprint_voids))
    top_slab = floors[-1].width_m * floors[-1].height_m - sum(v.area for v in floors[-1].footprint_voids)
    total_surface = wall_area + roof_and_slab + top_slab
    return (round(total_surface, 2), round(max(1.0, total_volume), 2))


def audit_house_bioclimatic(
    floors: list[SolvedFloorplan],
    rooms_by_id: dict[str, Room],
    placements_by_room: dict[str, list[PlacedFixture]],
    ceiling_height_m: float = 2.50,
) -> BioclimaticAudit:
    """Audit RE2020 daylighting, solar orientation, envelope compactness, cross-ventilation, and glare."""
    total_area = sum(r.width * r.height for r in rooms_by_id.values())
    total_glazing = sum(
        op.glazing_area_m2
        for r in rooms_by_id.values()
        for op in r.openings
        if op.is_window_like
    )
    glazing_ratio = round(total_glazing / max(1.0, total_area), 4)
    re2020_ok = glazing_ratio >= (1.0 / 6.0 - 1e-3)

    living_rooms = [r for r in rooms_by_id.values() if r.room_type in ("living", "kitchen")]
    south_living = sum(
        max((wall_cardinal_weights("south", r.north_angle_deg)[w] for w in r.exterior_walls), default=0.0)
        for r in living_rooms
    )
    south_living_ratio = south_living / len(living_rooms) if living_rooms else 0.5

    bedrooms = [r for r in rooms_by_id.values() if r.room_type in ("bedroom", "bedroom_child", "office")]
    east_bedrooms = sum(
        max(
            (
                max(
                    wall_cardinal_weights("east", r.north_angle_deg)[w],
                    wall_cardinal_weights("south", r.north_angle_deg)[w],
                )
                for w in r.exterior_walls
            ),
            default=0.0,
        )
        for r in bedrooms
    )
    east_bedroom_ratio = east_bedrooms / len(bedrooms) if bedrooms else 0.5

    buffers = [r for r in rooms_by_id.values() if r.room_type in ("utility", "garage", "wc", "circulation")]
    north_buffers = sum(
        max((wall_cardinal_weights("north", r.north_angle_deg)[w] for w in r.exterior_walls), default=0.0)
        for r in buffers
    )
    north_buffer_ratio = north_buffers / len(buffers) if buffers else 0.5

    # Cross ventilation: main rooms with windows on >= 2 distinct walls
    main_rooms = [r for r in rooms_by_id.values() if r.room_type in ("living", "kitchen", "bedroom")]
    cross_rooms = sum(
        1
        for r in main_rooms
        if len({op.wall for op in r.openings if op.is_window_like}) >= 2
    )
    cross_vent_ratio = cross_rooms / len(main_rooms) if main_rooms else 0.0

    # Glare detection on TV / office screens directly facing or backed up to large windows
    glare_issues: list[str] = []
    for rid, r in rooms_by_id.items():
        windows = [op for op in r.openings if op.is_window_like]
        for p in placements_by_room.get(rid, []):
            if "screen" not in p.spec.tags:
                continue
            for w in windows:
                w_pt = (
                    (w.offset + w.width / 2.0, 0.0)
                    if w.wall == "north"
                    else (w.offset + w.width / 2.0, r.height)
                    if w.wall == "south"
                    else (0.0, w.offset + w.width / 2.0)
                    if w.wall == "west"
                    else (r.width, w.offset + w.width / 2.0)
                )
                # Screen facing window directly across room or backed on south bay window
                if w.wall == p.wall and w.sill_height < 0.85:
                    glare_issues.append(f"Éblouissement potentiel ({r.name}): {p.spec.label} devant baie {w.wall}.")
                elif (
                    (w.wall == "south" and p.wall == "north")
                    or (w.wall == "north" and p.wall == "south")
                ) and euclidean_dist(p.body.center, w_pt) < 4.0 and w.width >= 1.8:
                    glare_issues.append(f"Reflet direct ({r.name}): {p.spec.label} face à grande baie {w.wall}.")

    surf, vol = _exterior_envelope_area(floors, ceiling_height_m)
    sv_ratio = round(surf / vol, 3)

    # Individual subscores [0, 100]
    s_glazing = min(100.0, (glazing_ratio / (1.0 / 6.0)) * 90.0) if glazing_ratio < 0.25 else max(65.0, 100.0 - (glazing_ratio - 0.25) * 120.0)
    s_south = south_living_ratio * 100.0
    s_east = east_bedroom_ratio * 100.0
    s_north = north_buffer_ratio * 100.0
    s_compact = max(20.0, min(100.0, 130.0 - sv_ratio * 55.0))
    s_vent = min(100.0, 40.0 + cross_vent_ratio * 60.0)
    s_glare = max(0.0, 100.0 - len(glare_issues) * 20.0)

    total = (
        0.24 * s_glazing
        + 0.28 * s_south
        + 0.12 * s_east
        + 0.10 * s_north
        + 0.12 * s_compact
        + 0.08 * s_vent
        + 0.06 * s_glare
    )

    return BioclimaticAudit(
        total_floor_area_m2=round(total_area, 2),
        total_glazing_m2=round(total_glazing, 2),
        glazing_ratio=glazing_ratio,
        re2020_glazing_ok=re2020_ok,
        south_living_ratio=round(south_living_ratio, 3),
        east_bedroom_ratio=round(east_bedroom_ratio, 3),
        north_buffer_ratio=round(north_buffer_ratio, 3),
        envelope_compactness_sv=sv_ratio,
        cross_ventilation_ratio=round(cross_vent_ratio, 3),
        glare_issues=glare_issues,
        score=round(total, 1),
        details={
            "s_glazing": round(s_glazing, 1),
            "s_south": round(s_south, 1),
            "s_east": round(s_east, 1),
            "s_north": round(s_north, 1),
            "s_compact": round(s_compact, 1),
            "s_vent": round(s_vent, 1),
            "s_glare": round(s_glare, 1),
        },
    )
