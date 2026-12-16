from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.core.geometry import (
    OccupancyGrid,
    Rect,
    Segment2D,
    euclidean_dist,
    line_of_sight_clear,
    manhattan_dist,
    segments_intersect,
)
from planforge.core.models import FixtureSpec, FootprintSpec, Opening, Room
from planforge.core.project_io import load_project_json, project_from_dict, save_project_json


class TestGeometry(unittest.TestCase):
    def test_rect_operations(self) -> None:
        r1 = Rect(0.0, 0.0, 4.0, 2.0)
        r2 = Rect(2.0, 1.0, 5.0, 3.0)
        r3 = Rect(5.0, 0.0, 7.0, 2.0)

        self.assertAlmostEqual(r1.area, 8.0)
        self.assertAlmostEqual(r1.perimeter, 12.0)
        self.assertAlmostEqual(r1.aspect_ratio, 2.0)
        self.assertTrue(r1.contains_point(2.0, 1.0))
        self.assertFalse(r1.contains_point(4.5, 1.0))
        self.assertTrue(r1.contains_rect(Rect(0.5, 0.5, 3.5, 1.5)))

        inter = r1.intersection(r2)
        self.assertIsNotNone(inter)
        assert inter is not None
        self.assertEqual(inter, Rect(2.0, 1.0, 4.0, 2.0))

        self.assertIsNone(r1.intersection(r3))
        self.assertAlmostEqual(r1.distance_to_rect(r3), 1.0)
        self.assertAlmostEqual(r1.distance_to_point((4.0, 5.0)), 3.0)
        self.assertEqual(r1.translated(1.0, 2.0), Rect(1.0, 2.0, 5.0, 4.0))
        self.assertEqual(r1.rotated_in_box(90), Rect(0.0, 0.0, 2.0, 4.0))

    def test_segments_and_line_of_sight(self) -> None:
        s1 = Segment2D((0.0, 0.0), (2.0, 2.0))
        s2 = Segment2D((0.0, 2.0), (2.0, 0.0))
        self.assertTrue(segments_intersect(s1, s2))

        obstacle = Rect(1.0, 1.0, 2.0, 2.0)
        self.assertFalse(line_of_sight_clear((0.0, 1.5), (3.0, 1.5), [obstacle]))
        self.assertTrue(line_of_sight_clear((0.0, 0.5), (3.0, 0.5), [obstacle]))
        self.assertAlmostEqual(euclidean_dist((0.0, 0.0), (3.0, 4.0)), 5.0)
        self.assertAlmostEqual(manhattan_dist((0.0, 0.0), (3.0, 4.0)), 7.0)

    def test_occupancy_grid_bfs_and_pmr(self) -> None:
        grid = OccupancyGrid(4.0, 3.0, resolution_m=0.10)
        # Put a barrier across the middle with a 1.0m passage at bottom
        grid.mark_rect(Rect(1.8, 0.0, 2.2, 2.0), value=1)

        start = grid.rect_cells(Rect(0.2, 0.2, 0.6, 0.6))
        target = grid.rect_cells(Rect(3.2, 0.2, 3.6, 0.6))
        ok, path_len = grid.is_connected_bfs(start, target)
        self.assertTrue(ok)
        self.assertGreater(path_len, 4.0)

        # Now close the passage completely
        grid.mark_rect(Rect(1.8, 2.0, 2.2, 3.0), value=1)
        ok_blocked, _ = grid.is_connected_bfs(start, target)
        self.assertFalse(ok_blocked)

        # PMR 1.50m turning circle fits on empty 2.0x2.0 grid, fails when blocked in center
        pmr_grid = OccupancyGrid(2.0, 2.0, resolution_m=0.10)
        has_pmr, center = pmr_grid.has_turning_circle(1.50)
        self.assertTrue(has_pmr)
        self.assertIsNotNone(center)

        pmr_grid.mark_rect(Rect(0.8, 0.8, 1.2, 1.2), value=1)
        has_pmr_blocked, _ = pmr_grid.has_turning_circle(1.50)
        self.assertFalse(has_pmr_blocked)


class TestModelsAndProjectIO(unittest.TestCase):
    def test_openings_and_footprints(self) -> None:
        door_in = Opening(kind="door", wall="south", offset=0.5, width=0.90, swing="inward_left")
        c_in = door_in.clearance_rect(4.0, 3.0)
        self.assertEqual(c_in, Rect(0.5, 2.1, 1.4, 3.0))

        door_slide = Opening(kind="sliding_door", wall="south", offset=0.5, width=0.90, swing="sliding")
        c_slide = door_slide.clearance_rect(4.0, 3.0)
        self.assertEqual(c_slide, Rect(0.5, 2.35, 1.4, 3.0))

        l_fp = FootprintSpec(
            shape="l_shape", width_m=12.0, height_m=10.0, cutout_width_m=4.0, cutout_height_m=4.0, cutout_corner="se"
        )
        self.assertEqual(l_fp.void_rects(), [Rect(8.0, 6.0, 12.0, 10.0)])
        self.assertAlmostEqual(l_fp.net_area_m2, 104.0)

        u_fp = FootprintSpec(
            shape="u_shape", width_m=12.0, height_m=9.0, cutout_width_m=4.0, cutout_height_m=3.5, patio_side="south"
        )
        self.assertEqual(len(u_fp.void_rects()), 1)
        self.assertLess(u_fp.net_area_m2, 108.0)

        t_fp = FootprintSpec(
            shape="t_shape", width_m=12.0, height_m=9.0, cutout_width_m=4.0, cutout_height_m=4.0, patio_side="south"
        )
        self.assertEqual(len(t_fp.void_rects()), 2)

    def test_project_json_roundtrip(self) -> None:
        raw = {
            "name": "Test House",
            "floors": [
                {
                    "floor_index": 0,
                    "label": "RDC",
                    "footprint": {"shape": "l_shape", "width_m": 12.0, "height_m": 9.0, "cutout_width_m": 4.0, "cutout_height_m": 3.0},
                    "rooms": [
                        {
                            "id": "sejour",
                            "label": "Séjour",
                            "category": "living",
                            "min_area_m2": 25.0,
                            "max_area_m2": 35.0,
                            "min_side_m": 4.0,
                            "max_side_m": 7.0,
                            "prefer_south": True,
                        }
                    ],
                    "adjacencies": [],
                }
            ],
            "fixtures_by_room": {
                "sejour": [
                    {
                        "id": "custom_sofa",
                        "label": "Canapé",
                        "width": 2.2,
                        "depth": 0.95,
                        "height": 0.85,
                        "clearance": 0.80,
                        "placement_mode": "freestanding",
                    }
                ]
            },
            "profile_name": "bioclimatic_re2020",
            "target_budget_eur": 240000,
        }
        spec = project_from_dict(raw)
        self.assertEqual(spec.name, "Test House")
        self.assertEqual(spec.floors[0].footprint.shape, "l_shape")
        self.assertEqual(spec.fixtures_by_room["sejour"][0].placement_mode, "freestanding")

        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "project.json"
            save_project_json(spec, p)
            loaded = load_project_json(p)
            self.assertEqual(loaded.name, spec.name)
            self.assertEqual(loaded.target_budget_eur, 240000)
            self.assertEqual(loaded.floors[0].room_specs[0].id, "sejour")


if __name__ == "__main__":
    unittest.main()
