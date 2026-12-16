from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.html_report import export_interactive_html
from planforge.adapters.ifc_exporter import export_house_ifc, validate_ifc_step
from planforge.core.project_io import load_project_json
from planforge.solver.pipeline import run_house_exploration

ROOT = Path(__file__).resolve().parents[1]


class TestV2V3Integration(unittest.TestCase):
    def test_v3_showcase_end_to_end(self) -> None:
        proj = load_project_json(ROOT / "examples" / "house_v3_complete_showcase.json")
        self.assertEqual(proj.site.north_angle_deg, 35.0)
        self.assertEqual(proj.site.climate_zone, "H2")

        report = run_house_exploration(
            proj,
            max_variants_per_footprint=1,
            mode="fast",
            room_top_k=1,
            optimize_doors=True,
        )
        self.assertGreaterEqual(len(report.variants), 1)
        best = report.variants[0]

        # 42 criteria & full V2/V3 audits
        self.assertEqual(len(best.criteria), 42)
        self.assertIsNotNone(best.plu_audit)
        assert best.plu_audit is not None
        self.assertTrue(best.plu_audit.compliant)

        self.assertIsNotNone(best.thermal_audit)
        assert best.thermal_audit is not None
        self.assertEqual(best.thermal_audit.climate_zone, "H2")
        self.assertEqual(len(best.thermal_audit.monthly), 12)

        self.assertIsNotNone(best.structural_audit)
        self.assertTrue(best.house.floors[0].composite_groups)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            ifc_path = t / "showcase.ifc"
            html_path = t / "dashboard.html"
            export_house_ifc(best, ifc_path)
            ok, errs = validate_ifc_step(ifc_path)
            self.assertTrue(ok, msg=f"IFC errors: {errs}")
            export_interactive_html(report, html_path)
            html_txt = html_path.read_text(encoding="utf-8")
            self.assertIn("Structure, RE2020 &amp; PLU", html_txt)
            self.assertIn("renderIso3D", html_txt)


if __name__ == "__main__":
    unittest.main()
