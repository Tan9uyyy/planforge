from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.core.models import FloorSpec, FootprintSpec, HouseProjectSpec
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec
from planforge.solver.pipeline import export_full_house_svg, run_full_house_pipeline, run_house_exploration


class TestPipelineE2E(unittest.TestCase):
    def test_legacy_pipeline_compatibility(self) -> None:
        from planforge.catalog import get_fixture

        specs = [
            RoomSpec("sejour", "Séjour / Salon", "living", 28.0, 36.0, 4.5, 7.5, True, True, "#fef3c7"),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 3.0, 4.5, True, True, "#fde68a"),
            RoomSpec("chambre_1", "Chambre Parentale", "bedroom", 12.0, 15.0, 3.0, 4.5, True, True, "#dbeafe"),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff"),
            RoomSpec("chambre_3", "Chambre 3", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff"),
            RoomSpec("sdb", "Salle d'eau / WC", "wet", 6.0, 8.5, 2.0, 3.5, True, False, "#bae6fd"),
            RoomSpec("buanderie", "Buanderie / Cellier", "wet", 5.0, 7.5, 2.0, 3.0, False, False, "#cbd5e1"),
            RoomSpec("degagement", "Entrée / Dégagement", "circulation", 6.0, 12.0, 1.5, 6.0, True, False, "#f1f5f9"),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 2.0),
            AdjacencyRule("cuisine", "buanderie", 1.0),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "chambre_2", 1.0),
            AdjacencyRule("degagement", "chambre_3", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        k_fixs = [
            get_fixture("frigo"),
            get_fixture("evier"),
            get_fixture("cuisson"),
            get_fixture("plan_travail"),
        ]
        res = run_full_house_pipeline(12.0, 9.0, specs, adjs, {"cuisine": k_fixs})
        self.assertIsNotNone(res)
        assert res is not None
        self.assertIn("cuisine", res.detailed_rooms)
        self.assertIsNotNone(res.detailed_rooms["cuisine"].best_layout)

        with tempfile.TemporaryDirectory() as tmp:
            out_svg = Path(tmp) / "legacy_house.svg"
            export_full_house_svg(res, out_svg)
            self.assertTrue(out_svg.exists())

    def test_r1_multi_story_full_exploration(self) -> None:
        fp = FootprintSpec("rectangle", 9.0, 8.0)
        gr = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 38.0, 4.0, 7.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 2.5, 5.0, True, True),
            RoomSpec("escalier", "Escalier / Entrée", "circulation", 8.0, 14.0, 2.0, 5.0, True, False),
            RoomSpec("wc_rdc", "WC", "wet", 4.0, 9.0, 1.5, 4.0, False, False),
            RoomSpec("bureau", "Bureau", "bedroom", 8.0, 14.0, 2.5, 4.5, True, False),
        ]
        ga = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "escalier", 1.0),
            AdjacencyRule("escalier", "wc_rdc", 1.0),
            AdjacencyRule("escalier", "bureau", 1.0),
        ]
        ur = [
            RoomSpec("escalier", "Palier / Escalier", "circulation", 8.0, 14.0, 2.0, 5.0, False, False),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 14.0, 22.0, 3.0, 5.5, True, True),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False),
            RoomSpec("chambre_3", "Chambre 3", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False),
            RoomSpec("sdb", "SDB Étage", "wet", 7.0, 14.0, 2.0, 4.5, True, False),
        ]
        ua = [
            AdjacencyRule("escalier", "chambre_1", 1.0),
            AdjacencyRule("escalier", "chambre_2", 1.0),
            AdjacencyRule("escalier", "chambre_3", 1.0),
            AdjacencyRule("escalier", "sdb", 1.0),
        ]
        proj = HouseProjectSpec(
            name="Maison R+1 Famille",
            floors=[FloorSpec(0, "RDC", fp, gr, ga), FloorSpec(1, "Étage 1", fp, ur, ua)],
            profile_name="family_life",
        )
        rep = run_house_exploration(proj, max_variants_per_footprint=1, mode="fast", room_top_k=2)
        self.assertGreaterEqual(len(rep.variants), 1)
        sh = rep.variants[0]
        self.assertEqual(len(sh.house.floors), 2)
        self.assertGreaterEqual(len(sh.rooms_by_id), 9)


if __name__ == "__main__":
    unittest.main()
