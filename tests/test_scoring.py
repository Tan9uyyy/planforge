from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.catalog import get_profile, get_room_fixtures
from planforge.scoring import (
    compute_pareto_front,
    evaluate_house,
    evaluate_room_layout,
    rerank_houses,
    sensitivity_analysis,
)
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec, solve_floorplan_cpsat
from planforge.solver.interior_solver import optimize_room
from planforge.solver.multi_story import SolvedHouse
from planforge.solver.openings import build_rooms_with_openings


class TestScoringEngine(unittest.TestCase):
    def test_38_criteria_cost_rerank_and_pareto(self) -> None:
        specs = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 36.0, 4.5, 7.5, True, True, "#fef3c7"),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 3.0, 4.5, True, True, "#fde68a"),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 12.0, 16.0, 3.0, 4.5, True, True, "#dbeafe", zone="night"),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.5, 14.0, 3.0, 4.0, True, False, "#e0e7ff", zone="night"),
            RoomSpec("sdb", "SDB", "wet", 6.0, 9.0, 2.0, 3.5, True, False, "#bae6fd", zone="service"),
            RoomSpec("buanderie", "Buanderie", "wet", 5.0, 8.0, 2.0, 3.5, False, False, "#cbd5e1", zone="service"),
            RoomSpec("degagement", "Entrée / Dégagement", "circulation", 6.0, 12.0, 1.5, 6.0, True, False, "#f1f5f9", zone="circulation"),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 2.0),
            AdjacencyRule("cuisine", "buanderie", 1.0),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "chambre_2", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        plans = solve_floorplan_cpsat(11.0, 9.0, specs, adjs, max_variants=3)
        self.assertGreaterEqual(len(plans), 2)

        scored_houses = []
        for idx, fp in enumerate(plans):
            rooms = build_rooms_with_openings(fp, adjs)
            room_layouts = {}
            for rid, rm in rooms.items():
                fixs = get_room_fixtures(rm.room_type, tier="compact")
                room_layouts[rid] = optimize_room(
                    rm, fixs, mode="fast", step_m=0.25, top_k=2, score_fn=evaluate_room_layout
                )
            sh = evaluate_house(
                variant_id=f"rect_{idx + 1}",
                footprint_label="Rectangle 11x9m",
                house=SolvedHouse(floors=[fp], variant_id=fp.variant_id),
                rooms_by_id=rooms,
                room_layouts=room_layouts,
                profile=get_profile("balanced"),
            )
            self.assertGreaterEqual(len(sh.criteria), 35)
            self.assertEqual(len(sh.domain_scores), 9)
            self.assertIsNotNone(sh.cost_breakdown)
            assert sh.cost_breakdown is not None
            self.assertGreater(sh.cost_breakdown.total_eur, 100000)
            self.assertGreater(sh.cost_breakdown.cost_per_m2_eur, 1200)
            scored_houses.append(sh)

        # Pareto front & sensitivity analysis
        pareto_ids = compute_pareto_front(scored_houses, axes=["ergonomics", "bioclimatic", "-cost_eur"])
        self.assertGreaterEqual(len(pareto_ids), 1)
        self.assertTrue(any(h.pareto_optimal for h in scored_houses))

        reranked_bio = rerank_houses(scored_houses, get_profile("bioclimatic_re2020"))
        self.assertEqual(len(reranked_bio), len(scored_houses))

        sens = sensitivity_analysis(scored_houses)
        self.assertIn("bioclimatic_re2020", sens)
        self.assertIn("budget_optimizer", sens)


if __name__ == "__main__":
    unittest.main()
