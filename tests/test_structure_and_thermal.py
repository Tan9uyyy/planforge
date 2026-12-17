from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.html_report import export_interactive_html
from planforge.adapters.report_exporter import report_to_dict
from planforge.adapters.svg_renderer import render_floor_svg_string
from planforge.core.geometry import Rect
from planforge.core.models import FloorSpec, FootprintSpec, HouseProjectSpec, Opening, Room, SiteSpec
from planforge.rules.structure import audit_house_structure
from planforge.rules.thermal_re2020 import audit_house_thermal_re2020
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec, SolvedFloorplan, SolvedRoom
from planforge.solver.multi_story import SolvedHouse
from planforge.solver.openings import build_rooms_with_openings
from planforge.solver.pipeline import ExplorationReport, run_house_exploration


class TestStructureAndThermalRE2020(unittest.TestCase):
    def test_long_span_beam_and_multistory_load_path(self) -> None:
        # Floor 0: Large 6.2m x 7.0m living room (forces long_span_floor HEA beam) + aligned service room
        r_spec_big = RoomSpec("sejour", "Séjour", "living", 35.0, 48.0, 5.5, 7.5, True, True)
        r_spec_kit = RoomSpec("cuisine", "Cuisine", "wet", 12.0, 20.0, 3.0, 5.0, True, True)
        fp0 = SolvedFloorplan(
            width_m=10.0,
            height_m=6.2,
            rooms=[
                SolvedRoom(r_spec_big, Rect(0.0, 0.0, 7.0, 6.2)),
                SolvedRoom(r_spec_kit, Rect(7.0, 0.0, 10.0, 6.2)),
            ],
            floor_index=0,
        )
        # Floor 1: Partition at x=4.0 does NOT align with x=7.0 on RDC -> transfer beam
        b1 = RoomSpec("ch1", "Chambre 1", "bedroom", 16.0, 28.0, 3.5, 6.5, True, False)
        b2 = RoomSpec("ch2", "Chambre 2", "bedroom", 18.0, 40.0, 4.0, 6.5, True, False)
        fp1 = SolvedFloorplan(
            width_m=10.0,
            height_m=6.2,
            rooms=[
                SolvedRoom(b1, Rect(0.0, 0.0, 4.0, 6.2)),
                SolvedRoom(b2, Rect(4.0, 0.0, 10.0, 6.2)),
            ],
            floor_index=1,
        )
        house = SolvedHouse(floors=[fp0, fp1], variant_id="struct_test")
        audit = audit_house_structure(house)
        self.assertGreater(audit.max_clear_span_m, 5.5)
        self.assertGreaterEqual(audit.long_span_count, 2)
        self.assertGreaterEqual(audit.transfer_beam_count, 1)
        self.assertLess(audit.vertical_wall_alignment_ratio, 0.5)
        self.assertGreater(audit.structural_surcharge_eur, 3000.0)
        self.assertTrue(any("HEA" in b.profile for b in audit.beams))

        # Verify archway lintel sizing with real Opening.target_room_id
        rooms_arch = {
            "sejour": Room(
                "Séjour",
                7.0,
                6.2,
                openings=[Opening("archway", "east", 0.5, 3.2, target_room_id="cuisine")],
                room_type="living",
                id="sejour",
            ),
            "cuisine": Room(
                "Cuisine",
                3.0,
                6.2,
                openings=[Opening("archway", "west", 0.5, 3.2, target_room_id="sejour")],
                room_type="kitchen",
                id="cuisine",
            ),
        }
        audit_arch = audit_house_structure(house, rooms_by_id=rooms_arch)
        lintels = [b for b in audit_arch.beams if b.kind == "open_concept_lintel"]
        self.assertEqual(len(lintels), 1)
        self.assertEqual((lintels[0].x1, lintels[0].y1, lintels[0].x2, lintels[0].y2), (7.0, 0.5, 7.0, 3.7))

    def test_re2020_thermal_climate_zones_and_monthly_balance(self) -> None:
        s1 = RoomSpec("sejour", "Séjour", "living", 30.0, 40.0, 4.5, 7.0, True, True)
        s2 = RoomSpec("chambre", "Chambre", "bedroom", 12.0, 18.0, 3.0, 5.0, True, False)
        fp = SolvedFloorplan(
            width_m=10.0,
            height_m=6.0,
            rooms=[
                SolvedRoom(s1, Rect(0.0, 0.0, 6.5, 6.0)),
                SolvedRoom(s2, Rect(6.5, 0.0, 10.0, 6.0)),
            ],
        )
        rooms = build_rooms_with_openings(fp, [AdjacencyRule("sejour", "chambre", 1.0)], north_angle_deg=0.0)
        th_h1 = audit_house_thermal_re2020([fp], rooms, climate_zone="H1", north_angle_deg=0.0)
        th_h3 = audit_house_thermal_re2020([fp], rooms, climate_zone="H3", north_angle_deg=0.0)

        self.assertEqual(len(th_h1.monthly), 12)
        self.assertGreater(th_h1.ubat_w_m2k, 0.1)
        self.assertLess(th_h1.ubat_w_m2k, 0.8)
        self.assertGreater(th_h1.heating_kwh_m2, th_h3.heating_kwh_m2)
        self.assertGreater(th_h3.summer_discomfort_dh, th_h1.summer_discomfort_dh)

    def test_e2e_v3_scoring_42_criteria_and_engineering_ui(self) -> None:
        fp = FootprintSpec("rectangle", 11.0, 8.5)
        rooms = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 40.0, 4.0, 7.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 2.5, 4.5, True, True),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 12.0, 18.0, 3.0, 4.5, True, False),
            RoomSpec("sdb", "SDB", "wet", 6.0, 10.0, 2.0, 3.5, True, False),
            RoomSpec("degagement", "Dégagement", "circulation", 6.0, 14.0, 1.5, 6.0, True, False),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        site = SiteSpec(plot_width_m=22.0, plot_depth_m=20.0, north_angle_deg=25.0, climate_zone="H2", max_ces=0.35)
        proj = HouseProjectSpec("Maison V3 Test", site=site, floors=[FloorSpec(0, "RDC", fp, rooms, adjs)])
        rep = run_house_exploration(proj, max_variants_per_footprint=1, mode="fast", room_top_k=1, optimize_doors=False)
        self.assertGreaterEqual(len(rep.variants), 1)
        sh = rep.variants[0]
        self.assertEqual(len(sh.criteria), 42)
        self.assertIsNotNone(sh.plu_audit)
        self.assertIsNotNone(sh.structural_audit)
        self.assertIsNotNone(sh.thermal_audit)

        payload = report_to_dict(rep)
        v0 = payload["variants"][0]
        self.assertIn("thermal", v0)
        self.assertIn("structure", v0)
        self.assertIn("plu", v0)

        svg = render_floor_svg_string(sh, floor_index=0)
        self.assertIn('class="layer-structure"', svg)
        self.assertIn('class="layer-labels"', svg)

        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "dashboard.html"
            export_interactive_html(rep, html_path)
            html_txt = html_path.read_text(encoding="utf-8")
            self.assertIn("Structure, RE2020 &amp; PLU", html_txt)
            self.assertIn("renderIso3D", html_txt)
            self.assertIn("layer-structure", html_txt)


if __name__ == "__main__":
    unittest.main()
