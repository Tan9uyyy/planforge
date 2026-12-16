from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.catalog import get_fixture
from planforge.core.geometry import Rect
from planforge.core.models import Opening, Room, UtilityPoint
from planforge.rules.accessibility import audit_house_accessibility, audit_room_accessibility
from planforge.rules.bioclimatic import audit_house_bioclimatic
from planforge.rules.ergonomics import audit_room_ergonomics
from planforge.rules.nfc15100 import (
    compile_house_electrical_panel,
    generate_kitchen_electrical_plan,
    generate_room_electrical_plan,
)
from planforge.rules.plumbing import compile_house_plumbing_plan, generate_room_plumbing_plan
from planforge.solver.floorplan_cpsat import RoomSpec, SolvedFloorplan, SolvedRoom
from planforge.solver.interior_solver import make_freestanding_placement, make_wall_placement


class TestRulesEngines(unittest.TestCase):
    def test_nfc15100_all_rooms_and_bathroom_volumes(self) -> None:
        # Kitchen
        kitchen = Room(
            name="Cuisine",
            width=3.6,
            height=3.0,
            openings=[Opening("window", "north", 1.2, 1.2, 1.0), Opening("door", "south", 0.3, 0.9)],
            utilities=[UtilityPoint("water_riser", 0.15, 0.15)],
            room_type="kitchen",
            id="cuisine",
        )
        k_places = [
            p
            for p in [
                make_wall_placement(kitchen, get_fixture("evier"), "north", 0.1),
                make_wall_placement(kitchen, get_fixture("plan_travail"), "north", 1.2),
                make_wall_placement(kitchen, get_fixture("cuisson"), "east", 0.3),
                make_wall_placement(kitchen, get_fixture("frigo"), "west", 0.3),
            ]
            if p is not None
        ]
        k_elec = generate_kitchen_electrical_plan(kitchen, k_places)
        self.assertTrue(k_elec.compliant)

        # Bathroom with Volume 2 exclusion around douche_90
        bath = Room(
            name="SDB",
            width=3.0,
            height=2.6,
            openings=[Opening("door", "south", 0.2, 0.85)],
            room_type="bathroom",
            id="sdb",
        )
        shower = make_wall_placement(bath, get_fixture("douche_90"), "north", 0.0)
        vasque = make_wall_placement(bath, get_fixture("vasque_simple"), "north", 1.8)
        assert shower is not None and vasque is not None
        b_elec = generate_room_electrical_plan(bath, [shower, vasque])
        vol2 = shower.body.expanded(0.60)
        for pt in b_elec.points:
            if pt.kind == "socket_16a":
                self.assertFalse(vol2.contains_point(pt.x, pt.y, tol=0.0))

        # Living & Garage IRVE + Panel compilation
        living = Room(
            name="Séjour",
            width=6.0,
            height=5.0,
            openings=[Opening("bay_window", "south", 1.5, 2.4, 0.0), Opening("door", "north", 0.3, 0.9)],
            room_type="living",
            id="sejour",
        )
        l_elec = generate_room_electrical_plan(living, [])
        self.assertGreaterEqual(len([p for p in l_elec.points if p.kind == "socket_16a"]), 5)

        garage = Room(
            name="Garage",
            width=3.5,
            height=5.5,
            openings=[Opening("garage_door", "north", 0.4, 2.5)],
            room_type="garage",
            id="garage",
        )
        irve = make_wall_placement(garage, get_fixture("borne_irve"), "west", 1.0)
        assert irve is not None
        g_elec = generate_room_electrical_plan(garage, [irve])
        self.assertTrue(any(p.kind == "irve_32a" for p in g_elec.points))

        sched = compile_house_electrical_panel({"cuisine": k_elec, "sdb": b_elec, "sejour": l_elec, "garage": g_elec})
        self.assertGreaterEqual(len(sched.rcd_groups), 2)
        self.assertTrue(all(len(g.circuits) <= 8 for g in sched.rcd_groups))

    def test_plumbing_slope_and_wait_time(self) -> None:
        wc_room = Room(
            name="WC Lointain",
            width=5.0,
            height=1.5,
            utilities=[UtilityPoint("drain_stack", 0.1, 0.1)],
            room_type="wc",
            id="wc",
        )
        wc_far = make_wall_placement(wc_room, get_fixture("wc_suspendu"), "north", 4.2)
        assert wc_far is not None
        p_plan = generate_room_plumbing_plan(wc_room, [wc_far])
        self.assertFalse(p_plan.compliant)
        self.assertGreater(len(p_plan.warnings), 0)

        house_plumb = compile_house_plumbing_plan({"wc": p_plan}, wet_cluster_span_m=3.0)
        self.assertFalse(house_plumb.compliant)

    def test_accessibility_pmr_audit(self) -> None:
        bedroom = Room(
            name="Chambre RDC",
            width=3.8,
            height=3.6,
            openings=[Opening("door", "north", 0.2, 0.90), Opening("window", "south", 1.2, 1.2, 1.0)],
            room_type="bedroom",
            floor_index=0,
            id="chambre_1",
        )
        bed = make_wall_placement(bedroom, get_fixture("lit_140"), "west", 1.0)
        assert bed is not None
        audit = audit_room_accessibility(bedroom, [bed], pmr_required=True)
        self.assertTrue(audit.has_turning_circle_150)
        self.assertGreaterEqual(audit.min_door_width_m, 0.90)

        house_pmr = audit_house_accessibility([(bedroom, [bed])], pmr_required=True)
        self.assertTrue(house_pmr.pmr_ground_bedroom_ok)
        self.assertFalse(house_pmr.pmr_ground_bath_ok)

    def test_bioclimatic_and_ergonomics_audits(self) -> None:
        sejour = Room(
            name="Séjour",
            width=6.0,
            height=5.0,
            openings=[
                Opening("bay_window", "south", 1.5, 2.8, 0.0, is_exterior=True),
                Opening("window", "east", 1.5, 1.4, 0.9, is_exterior=True),
            ],
            room_type="living",
            exterior_walls=("south", "east"),
            id="sejour",
        )
        tv = make_wall_placement(sejour, get_fixture("meuble_tv"), "north", 2.0)
        sofa = make_freestanding_placement(sejour, get_fixture("canape_3p"), 1.9, 2.6, rotation_deg=180)
        assert tv is not None and sofa is not None

        fp = SolvedFloorplan(
            width_m=6.0,
            height_m=5.0,
            rooms=[SolvedRoom(RoomSpec("sejour", "Séjour", "living", 25, 35, 4, 7), Rect(0, 0, 6, 5))],
        )
        bio = audit_house_bioclimatic([fp], {"sejour": sejour}, {"sejour": [tv, sofa]})
        self.assertTrue(bio.re2020_glazing_ok)
        self.assertEqual(bio.south_living_ratio, 1.0)
        self.assertEqual(bio.cross_ventilation_ratio, 1.0)

        ergo = audit_room_ergonomics(sejour, [tv, sofa])
        self.assertIsNotNone(ergo.tv_viewing_distance_m)
        self.assertGreater(ergo.score, 75.0)


if __name__ == "__main__":
    unittest.main()
