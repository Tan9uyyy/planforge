from __future__ import annotations

from dataclasses import dataclass, field
import math

from ..core.models import Room
from ..solver.floorplan_cpsat import SolvedFloorplan
from .plu import wall_compass_azimuth_deg

_MONTH_NAMES = ["Jan", "Fév", "Mar", "Avr", "Mai", "Jun", "Jul", "Aoû", "Sep", "Oct", "Nov", "Déc"]
_MONTH_HOURS = [744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744]

# Monthly mean outdoor air temp (°C) and South/East-West/North vertical irradiation (kWh/m²/month)
_CLIMATE_PRESETS: dict[str, dict[str, list[float]]] = {
    "H1": {
        "t_ext": [2.8, 3.8, 7.2, 10.4, 14.5, 17.8, 20.0, 19.6, 15.8, 11.4, 6.4, 3.4],
        "irr_s": [38.0, 52.0, 82.0, 96.0, 105.0, 104.0, 112.0, 110.0, 96.0, 74.0, 44.0, 32.0],
        "irr_ew": [19.0, 30.0, 56.0, 78.0, 98.0, 106.0, 110.0, 95.0, 68.0, 43.0, 22.0, 15.0],
        "irr_n": [9.0, 14.0, 24.0, 36.0, 48.0, 54.0, 52.0, 42.0, 29.0, 19.0, 11.0, 8.0],
    },
    "H2": {
        "t_ext": [5.2, 6.1, 9.2, 11.9, 15.6, 18.9, 21.4, 21.2, 17.9, 13.7, 8.8, 5.9],
        "irr_s": [48.0, 64.0, 95.0, 105.0, 112.0, 110.0, 118.0, 118.0, 106.0, 86.0, 54.0, 42.0],
        "irr_ew": [24.0, 36.0, 64.0, 88.0, 108.0, 118.0, 124.0, 106.0, 76.0, 50.0, 28.0, 20.0],
        "irr_n": [11.0, 16.0, 27.0, 39.0, 52.0, 58.0, 56.0, 45.0, 32.0, 22.0, 13.0, 9.0],
    },
    "H3": {
        "t_ext": [7.8, 8.6, 11.6, 14.4, 18.4, 22.4, 25.2, 24.9, 21.2, 16.8, 11.4, 8.4],
        "irr_s": [74.0, 86.0, 114.0, 116.0, 116.0, 112.0, 122.0, 126.0, 120.0, 106.0, 78.0, 68.0],
        "irr_ew": [34.0, 48.0, 80.0, 104.0, 124.0, 136.0, 142.0, 122.0, 90.0, 64.0, 38.0, 30.0],
        "irr_n": [14.0, 20.0, 32.0, 44.0, 56.0, 64.0, 62.0, 50.0, 36.0, 26.0, 16.0, 12.0],
    },
}


@dataclass
class MonthlyThermalPoint:
    month: str
    t_ext_c: float
    heat_loss_kwh: float
    solar_gain_kwh: float
    heating_need_kwh: float


@dataclass
class ThermalRE2020Audit:
    climate_zone: str
    heated_area_m2: float
    envelope_loss_area_m2: float
    ubat_w_m2k: float
    ht_w_k: float
    hvent_w_k: float
    annual_heating_kwh: float
    heating_kwh_m2: float
    annual_solar_gain_kwh: float
    cep_heating_ep_kwh_m2: float
    bbio_pts: float
    bbio_max_pts: float
    bbio_compliant: bool
    summer_discomfort_dh: float
    dh_compliant: bool
    annual_heating_bill_eur: float
    glazing_by_cardinal_m2: dict[str, float] = field(default_factory=dict)
    monthly: list[MonthlyThermalPoint] = field(default_factory=list)
    ubat_score: float = 0.0
    summer_comfort_score: float = 0.0
    overall_score: float = 0.0


def _solar_irradiance_for_azimuth(azimuth_deg: float, m: int, preset: dict[str, list[float]]) -> float:
    """Interpolate monthly vertical solar irradiance (kWh/m²) from compass azimuth (0=N, 90=E, 180=S, 270=W)."""
    rad = math.radians(azimuth_deg % 360.0)
    south_proj = max(0.0, -math.cos(rad))
    north_proj = max(0.0, math.cos(rad))
    ew_proj = abs(math.sin(rad))
    total = south_proj + north_proj + ew_proj
    if total <= 1e-6:
        return preset["irr_ew"][m]
    return (
        south_proj * preset["irr_s"][m]
        + north_proj * preset["irr_n"][m]
        + ew_proj * preset["irr_ew"][m]
    ) / total


def audit_house_thermal_re2020(
    floors: list[SolvedFloorplan],
    rooms_by_id: dict[str, Room],
    climate_zone: str = "H2",
    north_angle_deg: float = 0.0,
    ceiling_height_m: float = 2.50,
    vmc_efficiency: float = 0.85,
) -> ThermalRE2020Audit:
    """Compute simplified RE2020 thermal balance (Ubat, 12-month heating vs solar, Bbio, and summer DH)."""
    zone = climate_zone.upper() if climate_zone.upper() in _CLIMATE_PRESETS else "H2"
    preset = _CLIMATE_PRESETS[zone]

    heated_area = max(1.0, sum(fp.width_m * fp.height_m - sum(v.area for v in fp.footprint_voids) for fp in floors))
    total_volume = heated_area * ceiling_height_m

    wall_perim_sum = 0.0
    for fp in floors:
        outer_p = 2.0 * (fp.width_m + fp.height_m)
        extra_p = 0.0
        for v in fp.footprint_voids:
            on_w = abs(v.x1) < 1e-4 or abs(v.x2 - fp.width_m) < 1e-4
            on_h = abs(v.y1) < 1e-4 or abs(v.y2 - fp.height_m) < 1e-4
            if not (on_w and on_h):
                extra_p += (2.0 * (v.height if on_w else v.width)) if (on_w or on_h) else v.perimeter
        wall_perim_sum += outer_p + extra_p

    gross_wall_area = wall_perim_sum * ceiling_height_m
    ground_slab_area = max(1.0, floors[0].width_m * floors[0].height_m - sum(v.area for v in floors[0].footprint_voids))
    roof_area = max(1.0, floors[-1].width_m * floors[-1].height_m - sum(v.area for v in floors[-1].footprint_voids))

    # Collect glazing area and compass azimuth per exterior window/glazed door
    win_entries: list[tuple[float, float]] = []  # (area_m2, azimuth_deg)
    glazing_by_cardinal = {"north": 0.0, "east": 0.0, "south": 0.0, "west": 0.0}
    cross_vent_rooms = 0
    for r in rooms_by_id.values():
        if len(set(r.exterior_walls)) >= 2:
            cross_vent_rooms += 1
        for op in r.openings:
            if not op.is_window_like:
                continue
            area = max(0.0, op.glazing_area_m2)
            az = wall_compass_azimuth_deg(op.wall, north_angle_deg)
            win_entries.append((area, az))
            # Classify nearest cardinal quadrant
            az_mod = az % 360.0
            if az_mod < 45.0 or az_mod >= 315.0:
                glazing_by_cardinal["north"] += area
            elif az_mod < 135.0:
                glazing_by_cardinal["east"] += area
            elif az_mod < 225.0:
                glazing_by_cardinal["south"] += area
            else:
                glazing_by_cardinal["west"] += area

    glazing_area = sum(a for a, _ in win_entries)
    opaque_wall_area = max(0.0, gross_wall_area - glazing_area)
    envelope_loss_area = round(gross_wall_area + ground_slab_area + roof_area, 2)

    # U-values matching modern RE2020 insulated construction [W/(m²·K)]
    u_wall = 0.16
    u_roof = 0.12
    u_floor = 0.18 * 0.70  # soil reduction factor b=0.70
    u_win = 1.25
    psi_linear = 0.14 * wall_perim_sum  # thermal bridges W/K

    ht_w_k = opaque_wall_area * u_wall + roof_area * u_roof + ground_slab_area * u_floor + glazing_area * u_win + psi_linear
    ubat = round(ht_w_k / max(1.0, envelope_loss_area), 3)

    # Double-flow VMC heat loss + infiltration [W/K]
    hvent_w_k = 0.34 * ((0.35 * total_volume * (1.0 - vmc_efficiency)) + 0.08 * total_volume)
    h_tot = ht_w_k + hvent_w_k

    # Thermal time constant tau ~ heat capacity / H_tot (~50 Wh/(m²·K))
    tau_h = (55.0 * heated_area) / max(1.0, h_tot)
    a_param = 1.0 + tau_h / 15.0

    monthly: list[MonthlyThermalPoint] = []
    tot_heating_kwh = 0.0
    tot_solar_kwh = 0.0

    for m_idx in range(12):
        hrs = _MONTH_HOURS[m_idx]
        t_ext = preset["t_ext"][m_idx]
        delta_t = max(0.0, 19.0 - t_ext)
        loss_kwh = (h_tot * delta_t * hrs) / 1000.0

        # Solar gains with Sw=0.48, frame factor=0.78, movable summer shading on warm months
        shading = 0.55 if m_idx in (5, 6, 7, 8) else 0.90
        solar_kwh = 0.0
        for g_area, az in win_entries:
            irr = _solar_irradiance_for_azimuth(az, m_idx, preset)
            solar_kwh += g_area * 0.78 * 0.48 * shading * irr

        internal_kwh = (3.8 * heated_area * hrs) / 1000.0
        tot_gains = solar_kwh + internal_kwh
        if loss_kwh > 1e-3:
            gamma = tot_gains / loss_kwh
            if abs(gamma - 1.0) < 1e-4:
                eta = a_param / (a_param + 1.0)
            else:
                eta = (1.0 - gamma ** a_param) / (1.0 - gamma ** (a_param + 1.0))
            need_kwh = max(0.0, loss_kwh - eta * tot_gains)
        else:
            need_kwh = 0.0

        tot_heating_kwh += need_kwh
        tot_solar_kwh += solar_kwh
        monthly.append(
            MonthlyThermalPoint(
                month=_MONTH_NAMES[m_idx],
                t_ext_c=t_ext,
                heat_loss_kwh=round(loss_kwh, 1),
                solar_gain_kwh=round(solar_kwh, 1),
                heating_need_kwh=round(need_kwh, 1),
            )
        )

    heating_kwh_m2 = round(tot_heating_kwh / heated_area, 1)
    # Heat pump SCOP 3.6 + RE2020 electricity primary energy factor 2.3
    cep_ep = round((heating_kwh_m2 / 3.6) * 2.3, 1)
    annual_bill = round((tot_heating_kwh / 3.6) * 0.21, 0)

    # Summer discomfort degree-hours DH [°C·h] (threshold <= 1250, warning <= 350)
    cross_ratio = cross_vent_rooms / max(1, len(rooms_by_id))
    west_ratio = glazing_by_cardinal["west"] / heated_area
    south_ratio = glazing_by_cardinal["south"] / heated_area
    avg_summer_t = sum(preset["t_ext"][m] for m in (5, 6, 7, 8)) / 4.0
    summer_solar_load = sum(monthly[m].solar_gain_kwh for m in (5, 6, 7, 8)) / heated_area
    dh_raw = (
        110.0
        + max(0.0, avg_summer_t - 18.0) * 62.0
        + summer_solar_load * 5.2
        + west_ratio * 1950.0
        + max(0.0, south_ratio - 0.14) * 900.0
        - cross_ratio * 240.0
    )
    dh = round(max(60.0, dh_raw), 0)
    dh_ok = dh <= 1250.0

    # Bbio simplified proxy (RE2020 Mi Bbio_max ~ 63 pts * zone coeff)
    zone_bbio_max = {"H1": 65.0, "H2": 63.0, "H3": 58.0}[zone]
    lighting_pts = max(4.0, 14.0 - (glazing_area / heated_area) * 45.0)
    cooling_pts = max(0.0, (dh - 300.0) * 0.015)
    bbio = round(heating_kwh_m2 * 1.15 + lighting_pts + cooling_pts, 1)
    bbio_ok = bbio <= zone_bbio_max

    ubat_score = round(max(0.0, min(100.0, 128.0 - (ubat - 0.25) * 165.0)), 1)
    summer_score = round(max(0.0, min(100.0, 108.0 - max(0.0, dh - 200.0) / 14.5)), 1)
    overall = round(0.55 * ubat_score + 0.45 * summer_score, 1)

    return ThermalRE2020Audit(
        climate_zone=zone,
        heated_area_m2=round(heated_area, 2),
        envelope_loss_area_m2=envelope_loss_area,
        ubat_w_m2k=ubat,
        ht_w_k=round(ht_w_k, 1),
        hvent_w_k=round(hvent_w_k, 1),
        annual_heating_kwh=round(tot_heating_kwh, 0),
        heating_kwh_m2=heating_kwh_m2,
        annual_solar_gain_kwh=round(tot_solar_kwh, 0),
        cep_heating_ep_kwh_m2=cep_ep,
        bbio_pts=bbio,
        bbio_max_pts=zone_bbio_max,
        bbio_compliant=bbio_ok,
        summer_discomfort_dh=dh,
        dh_compliant=dh_ok,
        annual_heating_bill_eur=annual_bill,
        glazing_by_cardinal_m2={k: round(v, 2) for k, v in glazing_by_cardinal.items()},
        monthly=monthly,
        ubat_score=ubat_score,
        summer_comfort_score=summer_score,
        overall_score=overall,
    )
