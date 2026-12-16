from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import TYPE_CHECKING

from ..core.geometry import Rect
from ..core.models import SiteSpec, WallSide

if TYPE_CHECKING:
    from ..solver.floorplan_cpsat import SolvedFloorplan

_LOCAL_WALL_AZIMUTH: dict[WallSide, float] = {
    "north": 0.0,
    "east": 90.0,
    "south": 180.0,
    "west": 270.0,
}


def wall_compass_azimuth_deg(wall: WallSide, north_angle_deg: float = 0.0) -> float:
    """Return true compass azimuth in [0, 360) for a local wall (0=N, 90=E, 180=S, 270=W)."""
    return (_LOCAL_WALL_AZIMUTH[wall] - north_angle_deg) % 360.0


def wall_solar_weights(north_angle_deg: float = 0.0) -> dict[WallSide, float]:
    """Return continuous [0..1] solar gain weights per local wall (1.0 = facing true South)."""
    weights: dict[WallSide, float] = {}
    for w in ("north", "east", "south", "west"):
        az = wall_compass_azimuth_deg(w, north_angle_deg)
        # 180 deg = South -> cos(180) = -1 -> weight = 1.0 ; 0 deg = North -> weight = 0.0
        southness = (1.0 - math.cos(math.radians(az))) / 2.0
        weights[w] = round(southness, 4)
    return weights


def wall_cardinal_weights(target: WallSide, north_angle_deg: float = 0.0) -> dict[WallSide, float]:
    """Return continuous [0..1] alignment with any true cardinal target ('north'|'south'|'east'|'west')."""
    target_az = _LOCAL_WALL_AZIMUTH[target]
    weights: dict[WallSide, float] = {}
    for w in ("north", "east", "south", "west"):
        az = wall_compass_azimuth_deg(w, north_angle_deg)
        weights[w] = round((1.0 + math.cos(math.radians(az - target_az))) / 2.0, 4)
    return weights


def effective_cardinal_wall(target: WallSide, north_angle_deg: float = 0.0) -> WallSide:
    """Return the local wall best aligned with the requested true cardinal direction."""
    weights = wall_cardinal_weights(target, north_angle_deg)
    return max(("north", "east", "south", "west"), key=lambda w: weights[w])


def compute_buildable_zone(site: SiteSpec) -> Rect:
    """Compute the buildable envelope on the plot after street and boundary setbacks."""
    def _setback(side: WallSide, explicit: float | None) -> float:
        if explicit is not None:
            return explicit
        return site.setback_street_m if site.street_side == side else 3.0

    sn = _setback("north", site.setback_north_m)
    ss = _setback("south", site.setback_south_m)
    sw = _setback("west", site.setback_west_m)
    se = _setback("east", site.setback_east_m)

    x1 = round(sw, 3)
    y1 = round(sn, 3)
    x2 = round(max(x1, site.plot_width_m - se), 3)
    y2 = round(max(y1, site.plot_depth_m - ss), 3)
    return Rect(x1, y1, x2, y2)


@dataclass
class PLUAudit:
    compliant: bool
    plot_area_m2: float
    buildable_box: Rect
    building_rect_on_plot: Rect
    footprint_area_m2: float
    footprint_fits_setbacks: bool
    ces_actual: float
    ces_max: float
    ces_ok: bool
    height_actual_m: float
    height_max_m: float
    height_ok: bool
    green_space_ratio: float
    min_green_space_ratio: float
    green_space_ok: bool
    score: float
    warnings: list[str] = field(default_factory=list)


def audit_site_plu(
    site: SiteSpec,
    floors: list[SolvedFloorplan],
    ceiling_height_m: float = 2.50,
    roof_height_m: float = 1.80,
) -> PLUAudit:
    """Audit French PLU compliance: setbacks (voirie + limites séparatives), CES, max height, green space."""
    plot_area = max(1.0, site.plot_width_m * site.plot_depth_m)
    buildable = compute_buildable_zone(site)
    ground = floors[0]
    ground_footprint = round(
        max(0.0, ground.width_m * ground.height_m - sum(v.area for v in ground.footprint_voids)),
        2,
    )

    if site.building_offset_x_m is not None:
        bx1 = site.building_offset_x_m
    else:
        bx1 = round(buildable.x1 + max(0.0, (buildable.width - ground.width_m) / 2.0), 3)
    if site.building_offset_y_m is not None:
        by1 = site.building_offset_y_m
    else:
        by1 = round(buildable.y1 + max(0.0, (buildable.height - ground.height_m) / 2.0), 3)

    b_rect = Rect(bx1, by1, round(bx1 + ground.width_m, 3), round(by1 + ground.height_m, 3))
    fits_setbacks = (
        buildable.width >= ground.width_m - 1e-4
        and buildable.height >= ground.height_m - 1e-4
        and buildable.contains_rect(b_rect, tol=1e-3)
    )

    ces_actual = round(ground_footprint / plot_area, 4)
    ces_ok = ces_actual <= site.max_ces + 1e-4

    # Estimate building ridge/acrotere height
    n_floors = len(floors)
    slab_stack = 0.25 * max(0, n_floors - 1)
    height_actual = round(n_floors * ceiling_height_m + slab_stack + roof_height_m, 2)
    height_ok = height_actual <= site.max_height_m + 1e-4

    # Assume driveway/terrace occupies ~8% of plot in addition to ground footprint
    impervious = min(plot_area, ground_footprint + plot_area * 0.08)
    green_ratio = round(max(0.0, (plot_area - impervious) / plot_area), 4)
    green_ok = green_ratio >= site.min_green_space_ratio - 1e-4

    warnings: list[str] = []
    if not fits_setbacks:
        warnings.append(
            f"PLU Retraits : emprise {ground.width_m:.1f}×{ground.height_m:.1f}m déborde de la zone constructible "
            f"({buildable.width:.1f}×{buildable.height:.1f}m)."
        )
    if not ces_ok:
        warnings.append(
            f"PLU CES dépassé : {ces_actual * 100:.1f}% > max autorisé {site.max_ces * 100:.1f}%."
        )
    if not height_ok:
        warnings.append(
            f"PLU Hauteur : {height_actual:.1f}m > plafond {site.max_height_m:.1f}m."
        )
    if not green_ok:
        warnings.append(
            f"PLU Pleine terre : {green_ratio * 100:.1f}% < min {site.min_green_space_ratio * 100:.1f}%."
        )

    score = 100.0
    if not fits_setbacks:
        score -= 32.0
    if not ces_ok:
        score -= min(35.0, (ces_actual - site.max_ces) * 200.0)
    if not height_ok:
        score -= min(25.0, (height_actual - site.max_height_m) * 12.0)
    if not green_ok:
        score -= min(20.0, (site.min_green_space_ratio - green_ratio) * 100.0)

    return PLUAudit(
        compliant=len(warnings) == 0,
        plot_area_m2=round(plot_area, 2),
        buildable_box=buildable,
        building_rect_on_plot=b_rect,
        footprint_area_m2=ground_footprint,
        footprint_fits_setbacks=fits_setbacks,
        ces_actual=ces_actual,
        ces_max=site.max_ces,
        ces_ok=ces_ok,
        height_actual_m=height_actual,
        height_max_m=site.max_height_m,
        height_ok=height_ok,
        green_space_ratio=green_ratio,
        min_green_space_ratio=site.min_green_space_ratio,
        green_space_ok=green_ok,
        score=round(max(0.0, min(100.0, score)), 1),
        warnings=warnings,
    )
