from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.catalog import get_fixture
from planforge.core.models import Opening, Room, UtilityPoint
from planforge.solver.generator import generate_valid_layouts
from planforge.solver.interior_solver import (
    check_room_circulation,
    optimize_room,
    optimize_spacing_combinations,
    solve_room_layouts_cpsat,
)


class TestInteriorSolver(unittest.TestCase):
    def test_kitchen_with_island_and_stretch(self) -> None:
        kitchen = Room(
            name="Cuisine Ouverte",
            width=4.20,
            height=3.80,
            openings=[
                Opening("window", "north", 1.30, 1.40, sill_height=1.00),
                Opening("archway", "south", 1.00, 1.80, swing="none"),
            ],
            utilities=[UtilityPoint("water_riser", 0.20, 0.20)],
            room_type="kitchen",
        )
        fixtures = [
            get_fixture("frigo"),
            get_fixture("evier"),
            get_fixture("cuisson"),
            get_fixture("plan_travail"),
            get_fixture("ilot_central"),
        ]
        results = optimize_room(kitchen, fixtures, mode="balanced", step_m=0.20, top_k=5)
        self.assertGreaterEqual(len(results), 1)
        best = results[0]
        self.assertTrue(best.circulation_ok)
        self.assertGreater(best.total_score, 60.0)
        # Ensure no two bodies overlap
        for i in range(len(best.placements)):
            for j in range(i + 1, len(best.placements)):
                self.assertFalse(best.placements[i].body.overlaps(best.placements[j].body))

    def test_master_bedroom_with_side_clearances(self) -> None:
        bedroom = Room(
            name="Chambre Parentale",
            width=4.00,
            height=3.50,
            openings=[
                Opening("window", "south", 1.20, 1.40, sill_height=1.00),
                Opening("door", "north", 0.30, 0.90),
            ],
            room_type="bedroom",
        )
        fixtures = [
            get_fixture("lit_160"),
            get_fixture("chevet_g"),
            get_fixture("chevet_d"),
            get_fixture("armoire_150"),
        ]
        results = optimize_room(bedroom, fixtures, mode="balanced", step_m=0.20, top_k=4)
        self.assertGreaterEqual(len(results), 1)
        self.assertTrue(results[0].circulation_ok)
        self.assertIsNotNone(results[0].pmr_circle_center)

    def test_bathroom_corner_and_bfs(self) -> None:
        bath = Room(
            name="Salle de bain",
            width=2.80,
            height=2.50,
            openings=[
                Opening("door", "south", 0.25, 0.85),
                Opening("window", "north", 0.90, 0.80, sill_height=1.20),
            ],
            utilities=[UtilityPoint("water_riser", 0.15, 0.15)],
            room_type="bathroom",
        )
        fixtures = [
            get_fixture("douche_90"),
            get_fixture("vasque_simple"),
            get_fixture("wc_suspendu"),
        ]
        results = optimize_room(bath, fixtures, mode="balanced", step_m=0.15, top_k=3)
        self.assertGreaterEqual(len(results), 1)
        ok, min_pass, _ = check_room_circulation(bath, results[0].placements)
        self.assertTrue(ok)
        self.assertGreater(min_pass, 0.50)

    def test_living_room_freestanding_and_facing(self) -> None:
        living = Room(
            name="Séjour",
            width=6.00,
            height=5.00,
            openings=[
                Opening("bay_window", "south", 1.50, 2.40, sill_height=0.0),
                Opening("archway", "north", 0.50, 1.60, swing="none"),
            ],
            room_type="living",
        )
        fixtures = [
            get_fixture("canape_3p"),
            get_fixture("table_basse"),
            get_fixture("meuble_tv"),
            get_fixture("table_manger_6"),
        ]
        results = optimize_room(living, fixtures, mode="fast", step_m=0.30, top_k=4)
        self.assertGreaterEqual(len(results), 1)
        self.assertTrue(results[0].circulation_ok)
        self.assertEqual(len(results[0].placements), 4)

    def test_cpsat_and_spacing_refinement_and_legacy_generator(self) -> None:
        office = Room(
            name="Bureau",
            width=3.20,
            height=3.00,
            openings=[
                Opening("window", "east", 0.90, 1.20, sill_height=0.95),
                Opening("door", "west", 0.25, 0.90),
            ],
            room_type="office",
        )
        fixtures = [get_fixture("bureau_140"), get_fixture("bibliotheque")]
        seeds = solve_room_layouts_cpsat(office, fixtures, step_m=0.20, max_solutions=4)
        self.assertGreaterEqual(len(seeds), 2)

        refined = optimize_spacing_combinations(office, seeds, fine_step_m=0.05)
        self.assertGreater(len(refined), len(seeds))

        legacy = generate_valid_layouts(office, fixtures, step=0.30, max_layouts=50, use_mrv=True)
        self.assertGreater(len(legacy), 0)


if __name__ == "__main__":
    unittest.main()
