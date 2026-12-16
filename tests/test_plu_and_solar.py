from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.core.models import SiteSpec
from planforge.rules.plu import (
    audit_site_plu,
    compute_buildable_zone,
    effective_cardinal_wall,
    wall_compass_azimuth_deg,
    wall_solar_weights,
)
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec, SolvedFloorplan, solve_floorplan_cpsat
from planforge.solver.openings import build_rooms_with_openings


class TestPLUAndSolarOrientation(unittest.TestCase):
    def test_solar_azimuth_and_weights(self) -> None:
        self.assertAlmostEqual(wall_compass_azimuth_deg("north", 0.0), 0.0)
        self.assertAlmostEqual(wall_compass_azimuth_deg("south", 0.0), 180.0)
        # When north_angle_deg=90 (North points right/east), local west faces true South (180°)
        self.assertAlmostEqual(wall_compass_azimuth_deg("west", 90.0), 180.0)
        self.assertEqual(effective_cardinal_wall("south", 90.0), "west")
        self.assertEqual(effective_cardinal_wall("south", 180.0), "north")

        w90 = wall_solar_weights(90.0)
        self.assertAlmostEqual(w90["west"], 1.0)
        self.assertAlmostEqual(w90["east"], 0.0)

    def test_plu_setbacks_ces_height_audit(self) -> None:
        site_ok = SiteSpec(
            plot_width_m=22.0,
            plot_depth_m=28.0,
            street_side="north",
            setback_street_m=5.0,
            max_ces=0.35,
            max_height_m=8.0,
        )
        zone = compute_buildable_zone(site_ok)
        self.assertAlmostEqual(zone.width, 16.0)   # 22 - 3 - 3
        self.assertAlmostEqual(zone.height, 20.0)  # 28 - 5 - 3

        fp_ok = SolvedFloorplan(width_m=12.0, height_m=9.0)  # 108 m2 / 616 m2 = 17.5%
        audit_ok = audit_site_plu(site_ok, [fp_ok])
        self.assertTrue(audit_ok.compliant)
        self.assertTrue(audit_ok.ces_ok)
        self.assertTrue(audit_ok.height_ok)
        self.assertGreater(audit_ok.score, 95.0)

        # Oversized footprint violating setbacks and CES
        site_tight = SiteSpec(plot_width_m=14.0, plot_depth_m=16.0, max_ces=0.30, max_height_m=5.0)
        fp_big = SolvedFloorplan(width_m=12.0, height_m=9.0)
        audit_fail = audit_site_plu(site_tight, [fp_big, fp_big])  # R+1 > 5.0m & CES > 30%
        self.assertFalse(audit_fail.compliant)
        self.assertFalse(audit_fail.ces_ok)
        self.assertFalse(audit_fail.height_ok)
        self.assertFalse(audit_fail.footprint_fits_setbacks)

    def test_cpsat_rotates_living_to_real_south(self) -> None:
        specs = [
            RoomSpec("sejour", "Séjour", "living", 28.0, 42.0, 4.5, 7.5, True, True),
            RoomSpec("cuisine", "Cuisine", "wet", 10.0, 16.0, 3.0, 4.5, True, True),
            RoomSpec("chambre_1", "Chambre 1", "bedroom", 12.0, 18.0, 3.0, 4.5, True, False),
            RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.0, 16.0, 3.0, 4.5, True, False),
            RoomSpec("sdb", "SDB", "wet", 6.0, 10.0, 2.0, 3.5, True, False),
            RoomSpec("degagement", "Dégagement", "circulation", 6.0, 14.0, 1.5, 6.0, True, False),
        ]
        adjs = [
            AdjacencyRule("sejour", "cuisine", 1.5),
            AdjacencyRule("sejour", "degagement", 1.0),
            AdjacencyRule("degagement", "chambre_1", 1.0),
            AdjacencyRule("degagement", "chambre_2", 1.0),
            AdjacencyRule("degagement", "sdb", 1.0),
        ]

        # Rotate North by 90 deg -> true South is WEST wall (x == 0)
        plans_90 = solve_floorplan_cpsat(11.0, 9.0, specs, adjs, max_variants=1, north_angle_deg=90.0)
        self.assertEqual(len(plans_90), 1)
        sej_90 = next(r for r in plans_90[0].rooms if r.spec.id == "sejour")
        self.assertAlmostEqual(sej_90.rect.x1, 0.0)

        rooms_90 = build_rooms_with_openings(plans_90[0], adjs, north_angle_deg=90.0)
        bays = [op for op in rooms_90["sejour"].openings if op.is_window_like]
        self.assertTrue(any(op.wall == "west" for op in bays))

        # Rotate North by 180 deg -> true South is NORTH wall (y == 0)
        plans_180 = solve_floorplan_cpsat(11.0, 9.0, specs, adjs, max_variants=1, north_angle_deg=180.0)
        self.assertEqual(len(plans_180), 1)
        sej_180 = next(r for r in plans_180[0].rooms if r.spec.id == "sejour")
        self.assertAlmostEqual(sej_180.rect.y1, 0.0)


if __name__ == "__main__":
    unittest.main()
