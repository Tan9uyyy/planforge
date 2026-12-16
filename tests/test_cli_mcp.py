from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

from click.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.cli import cli
from planforge.core.project_io import load_project_json
from planforge.mcp.server import (
    audit_house_compliance,
    explore_house_designs,
    list_catalog_and_profiles,
    optimize_any_room,
    rerank_house_designs,
)

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


class TestCliAndMcp(unittest.TestCase):
    def test_example_json_projects_load_valid(self) -> None:
        for fname in (
            "house_plain_pied_110m2.json",
            "house_l_shape_bioclimatic.json",
            "house_r1_family_145m2.json",
        ):
            spec = load_project_json(EXAMPLES_DIR / fname)
            self.assertGreater(len(spec.floors), 0)

    def test_cli_init_catalog_room_solve_compare(self) -> None:
        runner = CliRunner()
        cat_res = runner.invoke(cli, ["catalog", "--room-type", "kitchen", "--profiles"])
        self.assertEqual(cat_res.exit_code, 0)
        self.assertIn("evier", cat_res.output)
        self.assertIn("bioclimatic_re2020", cat_res.output)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            proj_p = t / "proj.json"
            init_res = runner.invoke(cli, ["init", str(proj_p), "--template", "l_shape"])
            self.assertEqual(init_res.exit_code, 0)
            self.assertTrue(proj_p.exists())

            room_p = t / "room.json"
            room_p.write_text(
                json.dumps(
                    {
                        "name": "Chambre Test",
                        "width": 3.8,
                        "height": 3.4,
                        "room_type": "bedroom",
                        "openings": [
                            {"kind": "door", "wall": "north", "offset": 0.25, "width": 0.90},
                            {"kind": "window", "wall": "south", "offset": 1.10, "width": 1.30, "sill_height": 1.0},
                        ],
                        "fixtures": ["lit_140", "armoire_150"],
                    }
                ),
                encoding="utf-8",
            )
            rm_out = t / "out_room"
            rm_res = runner.invoke(cli, ["room", str(room_p), "--mode", "fast", "--output", str(rm_out)])
            self.assertEqual(rm_res.exit_code, 0)
            self.assertTrue((rm_out / "svg" / "room_best.svg").exists())
            self.assertTrue((rm_out / "dxf" / "room_best.dxf").exists())

            solve_out = t / "out_house"
            solve_res = runner.invoke(
                cli,
                ["solve", str(proj_p), "--variants", "1", "--mode", "fast", "--output", str(solve_out)],
            )
            self.assertEqual(solve_res.exit_code, 0)
            self.assertTrue((solve_out / "dashboard.html").exists())
            self.assertTrue((solve_out / "report.json").exists())
            self.assertTrue((solve_out / "svg" / "best_floor_0.svg").exists())
            self.assertTrue((solve_out / "dxf" / "best_floor_0.dxf").exists())
            self.assertTrue((solve_out / "ifc" / "best_house.ifc").exists())

            cmp_res = runner.invoke(
                cli, ["compare", str(solve_out / "report.json"), "--profile", "budget_optimizer"]
            )
            self.assertEqual(cmp_res.exit_code, 0)
            self.assertIn("Maîtrise du Budget", cmp_res.output)

    def test_mcp_tools(self) -> None:
        cat = list_catalog_and_profiles("bedroom")
        self.assertGreaterEqual(cat["total_catalog_fixtures"], 55)
        self.assertEqual(len(cat["profiles"]), 7)

        rm_res = optimize_any_room(
            room_type="bedroom",
            width_m=3.8,
            height_m=3.5,
            openings=[
                {"kind": "door", "wall": "north", "offset": 0.3, "width": 0.9},
                {"kind": "window", "wall": "south", "offset": 1.2, "width": 1.3, "sill_height": 1.0},
            ],
            fixture_ids=["lit_140", "armoire_150"],
            mode="fast",
        )
        self.assertEqual(rm_res["status"], "ok")
        self.assertTrue(rm_res["circulation_ok"])

        raw_proj = json.loads((EXAMPLES_DIR / "house_l_shape_bioclimatic.json").read_text(encoding="utf-8"))
        exp_res = explore_house_designs(raw_proj, max_variants_per_footprint=1, mode="fast")
        self.assertEqual(exp_res["status"], "ok")
        self.assertGreaterEqual(exp_res["variants_count"], 1)

        rk_res = rerank_house_designs(raw_proj, profile_name="budget_optimizer")
        self.assertEqual(rk_res["status"], "ok")

        aud_res = audit_house_compliance(raw_proj)
        self.assertEqual(aud_res["status"], "ok")
        self.assertIn("nfc15100", aud_res)
        self.assertIn("bioclimatic_re2020", aud_res)


if __name__ == "__main__":
    unittest.main()
