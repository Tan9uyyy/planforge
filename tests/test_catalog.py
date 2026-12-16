from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.catalog import (
    FIXTURE_CATALOG,
    PROFILE_CATALOG,
    default_adjacencies_for_rooms,
    get_fixture,
    get_profile,
    get_room_fixtures,
    infer_room_type,
    list_fixtures_by_room_type,
    register_custom_fixture,
)
from planforge.core.models import FixtureSpec
from planforge.core.project_io import project_from_dict


class TestCatalog(unittest.TestCase):
    def test_fixture_catalog_richness(self) -> None:
        self.assertGreaterEqual(len(FIXTURE_CATALOG), 55)
        sofa = get_fixture("canape_3p")
        self.assertEqual(sofa.placement_mode, "freestanding")

        custom_sink = get_fixture("evier", {"width": 1.40, "cost_eur": 700.0})
        self.assertAlmostEqual(custom_sink.width, 1.40)
        self.assertAlmostEqual(custom_sink.cost_eur, 700.0)

        kitchen_items = list_fixtures_by_room_type("cuisine")
        self.assertGreaterEqual(len(kitchen_items), 10)

        tmp_spec = FixtureSpec("test_piano_bar", "Bar test", 1.5, 0.5, 1.05, 0.8)
        register_custom_fixture(tmp_spec)
        self.assertIn("test_piano_bar", FIXTURE_CATALOG)
        del FIXTURE_CATALOG["test_piano_bar"]

    def test_room_templates_and_inference(self) -> None:
        self.assertEqual(infer_room_type("chambre_1", "bedroom", "Chambre Parentale"), "bedroom")
        self.assertEqual(infer_room_type("chambre_2", "bedroom", "Chambre Enfant"), "bedroom_child")
        self.assertEqual(infer_room_type("sdb", "wet", "Salle d'eau"), "bathroom")

        bed_std = get_room_fixtures("bedroom", tier="confort")
        self.assertTrue(any(f.id == "lit_160" for f in bed_std))

        pmr_bath = get_room_fixtures("bathroom", pmr=True)
        self.assertTrue(all(f.clearance >= 0.90 for f in pmr_bath))

        adjs = default_adjacencies_for_rooms(["sejour", "cuisine", "degagement", "chambre_1", "wc"])
        self.assertTrue(any(a["relation"] == "forbidden" and a["room_b"] == "wc" for a in adjs))

    def test_profiles_and_project_catalog_resolution(self) -> None:
        self.assertEqual(len(PROFILE_CATALOG), 7)
        for pid, prof in PROFILE_CATALOG.items():
            self.assertAlmostEqual(sum(prof.domain_weights.values()), 1.0, places=3, msg=pid)

        custom = get_profile("bioclimatic_re2020", {"target_budget_eur": 220000, "domain_weights": {"cost": 0.40}})
        self.assertEqual(custom.target_budget_eur, 220000)
        self.assertAlmostEqual(sum(custom.domain_weights.values()), 1.0, places=3)

        spec = project_from_dict(
            {
                "name": "Catalog Resolution Test",
                "floors": [
                    {
                        "floor_index": 0,
                        "label": "RDC",
                        "rooms": [
                            {
                                "id": "cuisine",
                                "label": "Cuisine",
                                "category": "wet",
                                "min_area_m2": 10.0,
                                "max_area_m2": 14.0,
                                "min_side_m": 3.0,
                                "max_side_m": 5.0,
                            }
                        ],
                    }
                ],
                "fixtures_by_room": {
                    "cuisine": ["frigo", {"id": "evier", "width": 1.35}]
                },
            }
        )
        self.assertEqual(spec.fixtures_by_room["cuisine"][0].id, "frigo")
        self.assertAlmostEqual(spec.fixtures_by_room["cuisine"][1].width, 1.35)


if __name__ == "__main__":
    unittest.main()
