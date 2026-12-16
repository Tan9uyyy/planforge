from __future__ import annotations

from dataclasses import dataclass

from ..core.models import PlacedFixture, Room
from ..rules.nfc15100 import HouseElectricalSchedule
from ..rules.plumbing import HousePlumbingReport
from ..solver.floorplan_cpsat import SolvedFloorplan
from ..solver.openings import shared_wall_segment


@dataclass(frozen=True)
class CostParameters:
    structure_per_m2_eur: float = 680.0
    roof_per_m2_eur: float = 220.0
    facade_per_m2_eur: float = 240.0
    window_per_m2_eur: float = 650.0
    exterior_door_eur: float = 2200.0
    garage_door_eur: float = 2800.0
    interior_partition_per_m_eur: float = 160.0
    interior_door_eur: float = 480.0
    plumbing_base_eur: float = 2800.0
    plumbing_per_m_eur: float = 65.0
    elec_gtl_base_eur: float = 2400.0
    elec_per_circuit_eur: float = 190.0
    elec_per_point_eur: float = 75.0
    elec_per_cable_m_eur: float = 8.0
    finishes_per_m2_eur: float = 290.0
    staircase_eur: float = 5500.0
    shape_complexity_surcharge: float = 0.06  # +6% per cutout void


@dataclass(frozen=True)
class CostBreakdown:
    foundation_and_structure_eur: float
    roof_and_charpente_eur: float
    facade_and_insulation_eur: float
    exterior_joinery_eur: float
    interior_partitions_doors_eur: float
    plumbing_eur: float
    electrical_eur: float
    fixtures_eur: float
    finishes_eur: float
    staircase_eur: float
    total_eur: float
    total_area_m2: float
    cost_per_m2_eur: float

    def lot_summary(self) -> dict[str, float]:
        return {
            "Gros-œuvre & Fondations": self.foundation_and_structure_eur,
            "Toiture & Charpente": self.roof_and_charpente_eur,
            "Façades & Isolation": self.facade_and_insulation_eur,
            "Menuiseries extérieures": self.exterior_joinery_eur,
            "Cloisons & Portes int.": self.interior_partitions_doors_eur,
            "Plomberie & Réseaux": self.plumbing_eur,
            "Électricité NF C 15-100": self.electrical_eur,
            "Équipements / Mobilier": self.fixtures_eur,
            "Finitions sols & murs": self.finishes_eur,
            "Escalier": self.staircase_eur,
        }


def estimate_house_cost(
    floors: list[SolvedFloorplan],
    rooms_by_id: dict[str, Room],
    placements_by_room: dict[str, list[PlacedFixture]],
    elec_schedule: HouseElectricalSchedule | None = None,
    plumbing_report: HousePlumbingReport | None = None,
    params: CostParameters | None = None,
    ceiling_height_m: float = 2.50,
    structural_surcharge_eur: float = 0.0,
) -> CostBreakdown:
    """Parametric construction cost estimation broken down by trade lot."""
    cfg = params or CostParameters()

    total_area = sum(r.area_m2 for fp in floors for r in fp.rooms)
    total_voids = sum(len(fp.footprint_voids) for fp in floors)
    shape_factor = 1.0 + total_voids * cfg.shape_complexity_surcharge

    ground_fp = floors[0]
    ground_area = max(
        1.0, ground_fp.width_m * ground_fp.height_m - sum(v.area for v in ground_fp.footprint_voids)
    )
    top_fp = floors[-1]
    roof_area = max(
        1.0, top_fp.width_m * top_fp.height_m - sum(v.area for v in top_fp.footprint_voids)
    )

    ext_perim = sum(2.0 * (fp.width_m + fp.height_m) for fp in floors)
    facade_area = ext_perim * ceiling_height_m

    glazing_area = sum(
        op.glazing_area_m2 for r in rooms_by_id.values() for op in r.openings if op.is_window_like
    )
    ext_doors = sum(
        1 for r in rooms_by_id.values() for op in r.openings if op.kind == "door" and op.is_exterior
    )
    garage_doors = sum(
        1 for r in rooms_by_id.values() for op in r.openings if op.kind == "garage_door"
    )

    # Interior shared wall length counted once
    interior_wall_len = 0.0
    for fp in floors:
        for i in range(len(fp.rooms)):
            for j in range(i + 1, len(fp.rooms)):
                seg = shared_wall_segment(fp.rooms[i], fp.rooms[j])
                if seg:
                    interior_wall_len += seg[4]

    # Interior doors counted once (divide by 2 because paired on both rooms)
    interior_door_count = (
        sum(
            1
            for r in rooms_by_id.values()
            for op in r.openings
            if op.is_door_like and not op.is_exterior and op.kind != "archway"
        )
        / 2.0
    )

    struct_cost = (total_area * cfg.structure_per_m2_eur * 0.72 + ground_area * cfg.structure_per_m2_eur * 0.28) * shape_factor + structural_surcharge_eur
    roof_cost = roof_area * cfg.roof_per_m2_eur * shape_factor
    facade_cost = max(0.0, facade_area - glazing_area) * cfg.facade_per_m2_eur
    joinery_cost = (
        glazing_area * cfg.window_per_m2_eur
        + ext_doors * cfg.exterior_door_eur
        + garage_doors * cfg.garage_door_eur
    )
    partitions_cost = interior_wall_len * cfg.interior_partition_per_m_eur + interior_door_count * cfg.interior_door_eur

    if plumbing_report:
        plumb_len = plumbing_report.total_supply_m + plumbing_report.total_drain_m
    else:
        plumb_len = 15.0
    plumbing_cost = cfg.plumbing_base_eur + plumb_len * cfg.plumbing_per_m_eur

    if elec_schedule:
        elec_cost = (
            cfg.elec_gtl_base_eur
            + elec_schedule.total_circuits * cfg.elec_per_circuit_eur
            + elec_schedule.total_points * cfg.elec_per_point_eur
            + elec_schedule.total_cable_length_m * cfg.elec_per_cable_m_eur
        )
    else:
        elec_cost = cfg.elec_gtl_base_eur + total_area * 45.0

    fixtures_cost = sum(p.spec.cost_eur for plist in placements_by_room.values() for p in plist)
    finishes_cost = total_area * cfg.finishes_per_m2_eur
    stair_cost = cfg.staircase_eur * max(0, len(floors) - 1)

    total = (
        struct_cost
        + roof_cost
        + facade_cost
        + joinery_cost
        + partitions_cost
        + plumbing_cost
        + elec_cost
        + fixtures_cost
        + finishes_cost
        + stair_cost
    )

    return CostBreakdown(
        foundation_and_structure_eur=round(struct_cost, 0),
        roof_and_charpente_eur=round(roof_cost, 0),
        facade_and_insulation_eur=round(facade_cost, 0),
        exterior_joinery_eur=round(joinery_cost, 0),
        interior_partitions_doors_eur=round(partitions_cost, 0),
        plumbing_eur=round(plumbing_cost, 0),
        electrical_eur=round(elec_cost, 0),
        fixtures_eur=round(fixtures_cost, 0),
        finishes_eur=round(finishes_cost, 0),
        staircase_eur=round(stair_cost, 0),
        total_eur=round(total, 0),
        total_area_m2=round(total_area, 2),
        cost_per_m2_eur=round(total / max(1.0, total_area), 0),
    )
