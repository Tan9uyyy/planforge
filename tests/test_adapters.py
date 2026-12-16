from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.dxf_exporter import export_full_house_dxf, export_layout_dxf
from planforge.adapters.html_report import export_interactive_html
from planforge.adapters.report_exporter import (
    export_comparison_csv,
    export_report_json,
    export_summary_markdown,
)
from planforge.adapters.svg_renderer import export_house_svg, export_layout_svg
from planforge.core.models import FloorSpec, FootprintSpec, HouseProjectSpec, Opening, Room
from planforge.rules.nfc15100 import generate_room_electrical_plan
from planforge.scoring.criteria import evaluate_room_layout
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec
from planforge.solver.pipeline import run_house_exploration


class TestAdaptersAndExports(unittest.TestCase):
    def test_single_room_svg_and_dxf_4_walls(self) -> None:
        rm = Room(
            name="Test 4 Walls",
            width=4.0,
            height=3.5,
            openings=[
                Opening("window", "north", 1.2, 1.2, 1.0),
                Opening("door", "south", 0.4, 0.9),
                Opening("window", "east", 1.0, 1.0, 1.0),
                Opening("door", "west", 1.8, 0.9),
            ],
            room_type="office",
            id="bureau",
        )
        sl = evaluate_room_layout(rm, [])
        elec = generate_room_electrical_plan(rm, [])

        with tempfile.TemporaryDirectory() as tmp:
            svg_p = Path(tmp) / "room.svg"
            export_layout_svg(rm, sl, svg_p)
            self.assertTrue(svg_p.exists())
            self.assertIn("layer-openings", svg_p.read_text(encoding="utf-8"))

            dxf_p = Path(tmp) / "room.dxf"
            export_layout_dxf(rm, sl, dxf_p, electrical_plan=elec)
            doc = ezdxf.readfile(dxf_p)
            openings = [e for e in doc.modelspace() if e.dxf.layer == "ARCH_OPENINGS"]
            self.assertGreaterEqual(len(openings), 4)

    def test_full_exploration_and_all_exporters(self) -> None:
        specs = [
            RoomSpec("sejour", "Séjour", "living", 26.0, 34.0, 4.0, 7.0, True, True, "#fef3c7"),
            RoomSpec("cuisine", "Cuisine", "wet", 9.5, 14.0, 2.5, 4.5, True, True, "#fde68a"),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 11.0, 16.0, 3.0, 4.5, True, True, "#dbeafe", zone="night"),
            RoomSpec("sdb", "SDB", "wet", 5.0, 9.0, 2.0, 3.5, True, False, "#bae6fd", zone="service"),
            RoomSpec("degagement", "Entrée / Dégagement", "circulation", 5.0, 11.0, 1.5, 5.5, True, False, "#f1f5f9", zone="circulation"),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        proj = HouseProjectSpec(
            name="Projet Multi-Enveloppes",
            footprints=[
                FootprintSpec("rectangle", 10.0, 7.0),  # 70 m2
                FootprintSpec("l_shape", 11.0, 8.0, cutout_width_m=4.0, cutout_height_m=4.0, cutout_corner="se"),  # 72 m2
            ],
            floors=[FloorSpec(0, "RDC", FootprintSpec("rectangle", 10.0, 7.0), specs, adjs)],
            profile_name="bioclimatic_re2020",
        )
        report = run_house_exploration(proj, max_variants_per_footprint=2, mode="fast", room_top_k=2)
        self.assertGreaterEqual(len(report.variants), 2)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            svg_p = export_house_svg(report.variants[0], t / "house.svg")
            dxf_p = export_full_house_dxf(report.variants[0], t / "house.dxf")
            html_p = export_interactive_html(report, t / "dashboard.html")
            json_p = export_report_json(report, t / "report.json")
            csv_p = export_comparison_csv(report, t / "compare.csv")
            md_p = export_summary_markdown(report, t / "summary.md")

            for p in (svg_p, dxf_p, html_p, json_p, csv_p, md_p):
                self.assertTrue(p.exists())
                self.assertGreater(p.stat().st_size, 200)

            doc = ezdxf.readfile(dxf_p)
            self.assertIn("ARCH_WALLS_INT", doc.layers)
            html_txt = html_p.read_text(encoding="utf-8")
            self.assertIn("PlanForge Dashboard", html_txt)
            self.assertIn("recomputeAndRender", html_txt)


if __name__ == "__main__":
    unittest.main()
