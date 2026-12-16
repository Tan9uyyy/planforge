from __future__ import annotations

from collections import deque
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.core.models import FloorSpec, FootprintSpec
from planforge.solver.floorplan_cpsat import (
    AdjacencyRule,
    RoomSpec,
    solve_floorplan_cpsat,
)
from planforge.solver.multi_story import solve_multi_story_house
from planforge.solver.openings import build_rooms_with_openings, shared_wall_segment


def _sample_specs_108m2() -> tuple[list[RoomSpec], list[AdjacencyRule]]:
    specs = [
        RoomSpec("sejour", "Séjour / Salon", "living", 28.0, 36.0, 4.5, 7.5, True, True, "#fef3c7"),
        RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 3.0, 4.5, True, True, "#fde68a"),
        RoomSpec("chambre_1", "Chambre Parentale", "bedroom", 12.0, 15.0, 3.0, 4.5, True, True, "#dbeafe", zone="night"),
        RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff", zone="night"),
        RoomSpec("chambre_3", "Chambre 3", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff", zone="night"),
        RoomSpec("sdb", "Salle d'eau / WC", "wet", 6.0, 8.5, 2.0, 3.5, True, False, "#bae6fd", zone="service"),
        RoomSpec("buanderie", "Buanderie", "wet", 5.0, 7.5, 2.0, 3.0, False, False, "#cbd5e1", zone="service"),
        RoomSpec("degagement", "Entrée / Dégagement", "circulation", 6.0, 12.0, 1.5, 6.0, True, False, "#f1f5f9", zone="circulation"),
    ]
    adjs = [
        AdjacencyRule("sejour", "cuisine", 2.0, relation="required", connection_kind="archway"),
        AdjacencyRule("cuisine", "buanderie", 1.0),
        AdjacencyRule("sejour", "degagement", 1.0),
        AdjacencyRule("degagement", "chambre_1", 1.0),
        AdjacencyRule("degagement", "chambre_2", 1.0),
        AdjacencyRule("degagement", "chambre_3", 1.0),
        AdjacencyRule("degagement", "sdb", 1.0),
        AdjacencyRule("chambre_1", "buanderie", 0.0, relation="forbidden", connection_kind="none"),
    ]
    return specs, adjs


class TestFloorplanSolver(unittest.TestCase):
    def test_topk_diverse_variants_and_forbidden_rule(self) -> None:
        specs, adjs = _sample_specs_108m2()
        plans = solve_floorplan_cpsat(
            12.0, 9.0, specs, adjs, grid_step_m=0.50, max_variants=4, max_time_seconds=8.0
        )
        self.assertGreaterEqual(len(plans), 2)
        for p in plans:
            by_id = {r.spec.id: r for r in p.rooms}
            self.assertIsNone(shared_wall_segment(by_id["chambre_1"], by_id["buanderie"]))

            rooms = build_rooms_with_openings(p, adjs)
            # Check full door graph connectivity
            adj_map: dict[str, set[str]] = {rid: set() for rid in rooms}
            for rid, rm in rooms.items():
                for op in rm.openings:
                    if op.target_room_id:
                        adj_map[rid].add(op.target_room_id)
            visited = {"degagement"}
            q = deque(["degagement"])
            while q:
                cur = q.popleft()
                for nxt in adj_map[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        q.append(nxt)
            self.assertEqual(len(visited), len(rooms))

    def test_l_shape_and_u_shape_footprints(self) -> None:
        l_fp = FootprintSpec(
            shape="l_shape", width_m=12.0, height_m=10.0, cutout_width_m=4.0, cutout_height_m=4.0, cutout_corner="se"
        )
        voids = l_fp.void_rects(0.50)
        specs = [
            RoomSpec("sejour", "Séjour", "living", 30.0, 42.0, 4.0, 8.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 2.5, 5.0, True, True),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.0, 16.0, 3.0, 5.0, True, False),
            RoomSpec("sdb", "SDB", "wet", 6.0, 10.0, 2.0, 4.0, True, False),
            RoomSpec("degagement", "Entrée / Couloir", "circulation", 6.0, 14.0, 1.5, 6.0, True, False),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "chambre_2", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        plans = solve_floorplan_cpsat(
            l_fp.width_m, l_fp.height_m, specs, adjs, grid_step_m=0.50, void_rects=voids, max_variants=2
        )
        self.assertGreaterEqual(len(plans), 1)
        plan = plans[0]
        self.assertAlmostEqual(sum(r.area_m2 for r in plan.rooms), l_fp.net_area_m2, places=1)
        for r in plan.rooms:
            for v in voids:
                self.assertFalse(r.rect.overlaps(v))

        # U-shape test
        u_fp = FootprintSpec(
            shape="u_shape", width_m=12.0, height_m=10.0, cutout_width_m=4.0, cutout_height_m=4.0, patio_side="south"
        )
        u_voids = u_fp.void_rects(0.50)
        u_plans = solve_floorplan_cpsat(
            u_fp.width_m, u_fp.height_m, specs, adjs, grid_step_m=0.50, void_rects=u_voids, max_variants=1
        )
        self.assertGreaterEqual(len(u_plans), 1)
        self.assertAlmostEqual(sum(r.area_m2 for r in u_plans[0].rooms), u_fp.net_area_m2, places=1)

    def test_multi_story_r1_stair_alignment(self) -> None:
        fp_ground = FootprintSpec("rectangle", 9.0, 8.0)  # 72 m2
        fp_upper = FootprintSpec("rectangle", 9.0, 8.0)   # 72 m2
        ground_rooms = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 38.0, 4.0, 7.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 2.5, 5.0, True, True),
            RoomSpec("escalier", "Escalier / Entrée", "circulation", 8.0, 14.0, 2.0, 5.0, True, False),
            RoomSpec("wc_rdc", "WC / Buanderie", "wet", 4.0, 9.0, 1.5, 4.0, False, False),
            RoomSpec("bureau", "Bureau", "bedroom", 8.0, 14.0, 2.5, 4.5, True, False),
        ]
        ground_adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "escalier", 1.0),
            AdjacencyRule("escalier", "wc_rdc", 1.0),
            AdjacencyRule("escalier", "bureau", 1.0),
        ]
        upper_rooms = [
            RoomSpec("escalier", "Palier / Escalier", "circulation", 8.0, 14.0, 2.0, 5.0, False, False),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 14.0, 22.0, 3.0, 5.5, True, True),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False),
            RoomSpec("chambre_3", "Chambre 3", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False),
            RoomSpec("sdb", "SDB Étage", "wet", 7.0, 14.0, 2.0, 4.5, True, False),
        ]
        upper_adjs = [
            AdjacencyRule("escalier", "chambre_1", 1.0),
            AdjacencyRule("escalier", "chambre_2", 1.0),
            AdjacencyRule("escalier", "chambre_3", 1.0),
            AdjacencyRule("escalier", "sdb", 1.0),
        ]
        houses = solve_multi_story_house(
            [
                FloorSpec(0, "RDC", fp_ground, ground_rooms, ground_adjs),
                FloorSpec(1, "Étage 1", fp_upper, upper_rooms, upper_adjs),
            ],
            grid_step_m=0.50,
            max_variants=2,
        )
        self.assertGreaterEqual(len(houses), 1)
        h = houses[0]
        self.assertEqual(len(h.floors), 2)
        stair_g = next(r for r in h.floors[0].rooms if r.spec.id == "escalier")
        stair_u = next(r for r in h.floors[1].rooms if r.spec.id == "escalier")
        overlap = stair_g.rect.intersection(stair_u.rect)
        self.assertIsNotNone(overlap)
        assert overlap is not None
        self.assertGreaterEqual(overlap.width, 2.0)
        self.assertGreaterEqual(overlap.height, 2.0)
        self.assertIsNotNone(h.stair_rect)


if __name__ == "__main__":
    unittest.main()
