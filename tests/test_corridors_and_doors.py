from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.catalog import get_fixture
from planforge.scoring.criteria import evaluate_room_layout
from planforge.solver.door_optimizer import optimize_doors_with_furniture
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec, solve_floorplan_cpsat
from planforge.solver.interior_solver import optimize_room
from planforge.solver.openings import build_rooms_with_openings, shared_wall_segment


class TestCorridorsAndDoorOptimizer(unittest.TestCase):
    def test_l_shaped_corridor_and_archway(self) -> None:
        specs = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 38.0, 4.5, 7.5, True, True, "#fef3c7"),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 3.0, 4.5, True, True, "#fde68a"),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 12.0, 16.0, 3.0, 4.5, True, True, "#dbeafe", zone="night"),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.5, 14.0, 3.0, 4.0, True, False, "#e0e7ff", zone="night"),
            RoomSpec("chambre_3", "Chambre 3", "bedroom", 10.5, 14.0, 3.0, 4.0, True, False, "#e0e7ff", zone="night"),
            RoomSpec("sdb", "SDB", "wet", 6.0, 9.0, 2.0, 3.5, True, False, "#bae6fd", zone="service"),
            RoomSpec("buanderie", "Buanderie", "wet", 5.0, 8.0, 2.0, 3.5, False, False, "#cbd5e1", zone="service"),
            RoomSpec("degagement", "Dégagement en L", "circulation", 8.0, 15.0, 1.5, 6.0, True, False, "#f1f5f9", corridor_segments=2),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("cuisine", "buanderie", 1.0),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "chambre_2", 1.0),
            AdjacencyRule("degagement", "chambre_3", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        plans = solve_floorplan_cpsat(12.0, 9.0, specs, adjs, max_variants=1)
        self.assertEqual(len(plans), 1)
        fp = plans[0]
        self.assertIn("degagement", fp.composite_groups)
        seg_ids = fp.composite_groups["degagement"]
        self.assertEqual(len(seg_ids), 2)

        seg_rooms = [r for r in fp.rooms if r.spec.id in seg_ids]
        total_hall_area = sum(r.area_m2 for r in seg_rooms)
        self.assertGreaterEqual(total_hall_area, 8.0)
        self.assertLessEqual(total_hall_area, 15.0)
        self.assertIsNotNone(shared_wall_segment(seg_rooms[0], seg_rooms[1]))

        rooms = build_rooms_with_openings(fp, adjs)
        self.assertTrue(any(op.kind == "archway" and op.target_room_id == seg_ids[1] for op in rooms[seg_ids[0]].openings))

    def test_joint_door_furniture_optimizer(self) -> None:
        specs = [
            RoomSpec("sejour", "Séjour", "living", 24.0, 32.0, 4.0, 6.5, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 2.5, 4.5, True, True),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 11.0, 15.0, 3.0, 4.5, True, True),
            RoomSpec("sdb", "SDB", "wet", 5.0, 8.5, 2.0, 3.5, True, False),
            RoomSpec("degagement", "Entrée / Couloir", "circulation", 5.0, 10.0, 1.5, 5.0, True, False),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        plans = solve_floorplan_cpsat(10.0, 6.5, specs, adjs, max_variants=1)
        self.assertEqual(len(plans), 1)
        fp = plans[0]
        rooms = build_rooms_with_openings(fp, adjs)

        fixtures_map = {
            "cuisine": [get_fixture("frigo"), get_fixture("evier"), get_fixture("cuisson"), get_fixture("plan_travail")],
            "chambre_1": [get_fixture("lit_140"), get_fixture("armoire_150")],
            "sdb": [get_fixture("douche_90"), get_fixture("vasque_simple"), get_fixture("wc_suspendu")],
            "sejour": [get_fixture("canape_3p"), get_fixture("meuble_tv"), get_fixture("table_manger_6")],
            "degagement": [get_fixture("placard_entree")],
        }
        layouts = {
            rid: optimize_room(rm, fixtures_map[rid], mode="fast", step_m=0.25, top_k=2, score_fn=evaluate_room_layout)
            for rid, rm in rooms.items()
        }
        before_sum = sum(lays[0].total_score for lays in layouts.values() if lays)
        opt_rooms, opt_layouts, notes = optimize_doors_with_furniture(
            fp, rooms, fixtures_map, layouts, mode="fast", interior_step_m=0.25, room_top_k=2
        )
        after_sum = sum(lays[0].total_score for lays in opt_layouts.values() if lays)
        self.assertGreaterEqual(after_sum, before_sum - 0.1)
        self.assertEqual(len(opt_rooms), len(rooms))
        self.assertIsInstance(notes, list)


if __name__ == "__main__":
    unittest.main()
