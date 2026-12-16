from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.ifc_exporter import export_house_ifc, validate_ifc_step
from planforge.core.models import FloorSpec, FootprintSpec, HouseProjectSpec
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec
from planforge.solver.pipeline import run_house_exploration


class TestIFCExporter(unittest.TestCase):
    def test_ifc4_export_l_shape_and_r1_valid_step(self) -> None:
        # 1. L-shape single story
        l_fp = FootprintSpec("l_shape", 12.0, 9.0, cutout_width_m=4.0, cutout_height_m=4.0, cutout_corner="se")
        l_rooms = [
            RoomSpec("sejour", "Séjour", "living", 24.0, 45.0, 3.5, 8.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 9.0, 18.0, 2.5, 5.0, True, True),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 10.0, 20.0, 2.8, 5.0, True, False),
            RoomSpec("sdb", "SDB", "wet", 5.0, 12.0, 2.0, 4.0, True, False),
            RoomSpec("degagement", "Dégagement", "circulation", 5.0, 16.0, 1.2, 8.0, False, False),
        ]
        l_adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]
        proj_l = HouseProjectSpec(
            name="L-Shape IFC",
            floors=[FloorSpec(0, "RDC", l_fp, l_rooms, l_adjs)],
        )
        rep_l = run_house_exploration(proj_l, max_variants_per_footprint=1, mode="fast", room_top_k=1, optimize_doors=False)
        self.assertGreaterEqual(len(rep_l.variants), 1)

        with tempfile.TemporaryDirectory() as tmp:
            ifc_l = Path(tmp) / "l_shape.ifc"
            export_house_ifc(rep_l.variants[0], ifc_l)
            ok, errs = validate_ifc_step(ifc_l)
            self.assertTrue(ok, msg=f"IFC errors: {errs}")
            txt = ifc_l.read_text(encoding="utf-8")
            self.assertIn("IFCDOOR", txt)
            self.assertIn("IFCWINDOW", txt)
            self.assertIn("IFCSPACE", txt)

        # 2. R+1 two-story house
        fp = FootprintSpec("rectangle", 9.0, 8.0)
        gr = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 38.0, 4.0, 7.0, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 2.5, 5.0, True, True),
            RoomSpec("escalier", "Escalier", "circulation", 8.0, 14.0, 2.0, 5.0, True, False),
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
            RoomSpec("escalier", "Palier", "circulation", 8.0, 14.0, 2.0, 5.0, False, False),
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
        proj_r1 = HouseProjectSpec("R+1 IFC", floors=[FloorSpec(0, "RDC", fp, gr, ga), FloorSpec(1, "Étage 1", fp, ur, ua)])
        rep_r1 = run_house_exploration(proj_r1, max_variants_per_footprint=1, mode="fast", room_top_k=1, optimize_doors=False)
        self.assertGreaterEqual(len(rep_r1.variants), 1)

        with tempfile.TemporaryDirectory() as tmp:
            ifc_r1 = Path(tmp) / "r1.ifc"
            export_house_ifc(rep_r1.variants[0], ifc_r1)
            ok, errs = validate_ifc_step(ifc_r1)
            self.assertTrue(ok, msg=f"R+1 IFC errors: {errs}")
            txt = ifc_r1.read_text(encoding="utf-8")
            self.assertEqual(txt.count("IFCBUILDINGSTOREY("), 2)


if __name__ == "__main__":
    unittest.main()
