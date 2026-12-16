from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import heapq
import math

import numpy as np

Point2D = tuple[float, float]


@dataclass(frozen=True)
class Segment2D:
    p1: Point2D
    p2: Point2D

    @property
    def length(self) -> float:
        return euclidean_dist(self.p1, self.p2)


@dataclass(frozen=True)
class Rect:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    @property
    def perimeter(self) -> float:
        return 2.0 * (max(0.0, self.width) + max(0.0, self.height))

    @property
    def aspect_ratio(self) -> float:
        w, h = self.width, self.height
        if w <= 1e-9 or h <= 1e-9:
            return float("inf")
        return max(w / h, h / w)

    @property
    def center(self) -> Point2D:
        return ((self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0)

    def overlaps(self, other: Rect, tol: float = 1e-4) -> bool:
        return not (
            self.x2 <= other.x1 + tol
            or self.x1 >= other.x2 - tol
            or self.y2 <= other.y1 + tol
            or self.y1 >= other.y2 - tol
        )

    def contains_point(self, x: float, y: float, tol: float = 1e-4) -> bool:
        return (
            self.x1 - tol <= x <= self.x2 + tol
            and self.y1 - tol <= y <= self.y2 + tol
        )

    def contains_rect(self, other: Rect, tol: float = 1e-4) -> bool:
        return (
            other.x1 >= self.x1 - tol
            and other.y1 >= self.y1 - tol
            and other.x2 <= self.x2 + tol
            and other.y2 <= self.y2 + tol
        )

    def intersection(self, other: Rect, tol: float = 1e-4) -> Rect | None:
        ix1 = max(self.x1, other.x1)
        iy1 = max(self.y1, other.y1)
        ix2 = min(self.x2, other.x2)
        iy2 = min(self.y2, other.y2)
        if ix2 - ix1 <= tol or iy2 - iy1 <= tol:
            return None
        return Rect(ix1, iy1, ix2, iy2)

    def distance_to_point(self, pt: Point2D) -> float:
        dx = max(self.x1 - pt[0], 0.0, pt[0] - self.x2)
        dy = max(self.y1 - pt[1], 0.0, pt[1] - self.y2)
        return math.hypot(dx, dy)

    def distance_to_rect(self, other: Rect) -> float:
        dx = max(self.x1 - other.x2, other.x1 - self.x2, 0.0)
        dy = max(self.y1 - other.y2, other.y1 - self.y2, 0.0)
        return math.hypot(dx, dy)

    def expanded(self, margin: float) -> Rect:
        return Rect(
            self.x1 - margin,
            self.y1 - margin,
            self.x2 + margin,
            self.y2 + margin,
        )

    def translated(self, dx: float, dy: float) -> Rect:
        return Rect(self.x1 + dx, self.y1 + dy, self.x2 + dx, self.y2 + dy)

    def rotated_in_box(self, rotation_deg: int) -> Rect:
        """Rotate this rectangle around its top-left origin (x1, y1) preserving positive dims."""
        rot = rotation_deg % 360
        if rot in (0, 180):
            return Rect(self.x1, self.y1, self.x1 + self.width, self.y1 + self.height)
        return Rect(self.x1, self.y1, self.x1 + self.height, self.y1 + self.width)


def euclidean_dist(p1: Point2D, p2: Point2D) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def manhattan_dist(p1: Point2D, p2: Point2D) -> float:
    return abs(p1[0] - p2[0]) + abs(p1[1] - p2[1])


def _orient(a: Point2D, b: Point2D, c: Point2D) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point2D, b: Point2D, p: Point2D, tol: float = 1e-6) -> bool:
    return (
        min(a[0], b[0]) - tol <= p[0] <= max(a[0], b[0]) + tol
        and min(a[1], b[1]) - tol <= p[1] <= max(a[1], b[1]) + tol
    )


def segments_intersect(s1: Segment2D, s2: Segment2D, tol: float = 1e-6) -> bool:
    """Return True if two closed 2D segments intersect."""
    a, b = s1.p1, s1.p2
    c, d = s2.p1, s2.p2
    o1 = _orient(a, b, c)
    o2 = _orient(a, b, d)
    o3 = _orient(c, d, a)
    o4 = _orient(c, d, b)

    if ((o1 > tol and o2 < -tol) or (o1 < -tol and o2 > tol)) and (
        (o3 > tol and o4 < -tol) or (o3 < -tol and o4 > tol)
    ):
        return True
    if abs(o1) <= tol and _on_segment(a, b, c, tol):
        return True
    if abs(o2) <= tol and _on_segment(a, b, d, tol):
        return True
    if abs(o3) <= tol and _on_segment(c, d, a, tol):
        return True
    if abs(o4) <= tol and _on_segment(c, d, b, tol):
        return True
    return False


def segment_intersects_rect(seg: Segment2D, rect: Rect) -> bool:
    """Check if segment passes through or touches the given rectangle."""
    if rect.contains_point(*seg.p1) or rect.contains_point(*seg.p2):
        return True
    edges = (
        Segment2D((rect.x1, rect.y1), (rect.x2, rect.y1)),
        Segment2D((rect.x2, rect.y1), (rect.x2, rect.y2)),
        Segment2D((rect.x2, rect.y2), (rect.x1, rect.y2)),
        Segment2D((rect.x1, rect.y2), (rect.x1, rect.y1)),
    )
    return any(segments_intersect(seg, edge) for edge in edges)


def line_of_sight_clear(p1: Point2D, p2: Point2D, obstacles: list[Rect]) -> bool:
    """Return True if the straight segment from p1 to p2 does not hit any obstacle."""
    seg = Segment2D(p1, p2)
    return not any(segment_intersects_rect(seg, obs) for obs in obstacles)


class OccupancyGrid:
    """High-resolution 2D occupancy grid for circulation, clearance and PMR checks."""

    def __init__(self, width_m: float, height_m: float, resolution_m: float = 0.10) -> None:
        self.width_m = max(0.1, width_m)
        self.height_m = max(0.1, height_m)
        self.resolution_m = max(0.02, resolution_m)
        self.cols = max(1, math.ceil(self.width_m / self.resolution_m - 1e-9))
        self.rows = max(1, math.ceil(self.height_m / self.resolution_m - 1e-9))
        self.grid: list[list[int]] = [[0] * self.cols for _ in range(self.rows)]

    def cell_for_point(self, x: float, y: float) -> tuple[int, int]:
        c = min(self.cols - 1, max(0, int(x / self.resolution_m)))
        r = min(self.rows - 1, max(0, int(y / self.resolution_m)))
        return (r, c)

    def cell_center(self, r: int, c: int) -> Point2D:
        return ((c + 0.5) * self.resolution_m, (r + 0.5) * self.resolution_m)

    def rect_cells(self, rect: Rect) -> list[tuple[int, int]]:
        c1 = max(0, math.floor((rect.x1 + 1e-5) / self.resolution_m))
        c2 = min(self.cols - 1, math.floor((rect.x2 - 1e-5) / self.resolution_m))
        r1 = max(0, math.floor((rect.y1 + 1e-5) / self.resolution_m))
        r2 = min(self.rows - 1, math.floor((rect.y2 - 1e-5) / self.resolution_m))
        if c2 < c1 or r2 < r1:
            return []
        return [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]

    def mark_rect(self, rect: Rect, value: int = 1) -> None:
        c1 = max(0, math.floor((rect.x1 + 1e-5) / self.resolution_m))
        c2 = min(self.cols - 1, math.floor((rect.x2 - 1e-5) / self.resolution_m))
        r1 = max(0, math.floor((rect.y1 + 1e-5) / self.resolution_m))
        r2 = min(self.rows - 1, math.floor((rect.y2 - 1e-5) / self.resolution_m))
        if c2 < c1 or r2 < r1:
            return
        fill_row = [value] * (c2 - c1 + 1)
        for r in range(r1, r2 + 1):
            self.grid[r][c1 : c2 + 1] = fill_row

    def is_connected_bfs(
        self,
        start_cells: list[tuple[int, int]],
        target_cells: list[tuple[int, int]],
        blocked_values: tuple[int, ...] = (1,),
    ) -> tuple[bool, float]:
        """Find shortest walkable path length (m) from any start cell to any target cell."""
        blocked = set(blocked_values)
        valid_starts = [
            (r, c)
            for r, c in start_cells
            if 0 <= r < self.rows and 0 <= c < self.cols and self.grid[r][c] not in blocked
        ]
        valid_targets = {
            (r, c)
            for r, c in target_cells
            if 0 <= r < self.rows and 0 <= c < self.cols and self.grid[r][c] not in blocked
        }
        if not valid_starts or not valid_targets:
            return (False, float("inf"))

        if any(s in valid_targets for s in valid_starts):
            return (True, 0.0)

        dist_map: dict[tuple[int, int], float] = {}
        heap: list[tuple[float, int, int]] = []
        for r, c in valid_starts:
            dist_map[(r, c)] = 0.0
            heapq.heappush(heap, (0.0, r, c))

        neighbors = (
            (-1, 0, 1.0),
            (1, 0, 1.0),
            (0, -1, 1.0),
            (0, 1, 1.0),
            (-1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)),
            (1, -1, math.sqrt(2.0)),
            (1, 1, math.sqrt(2.0)),
        )

        while heap:
            d, r, c = heapq.heappop(heap)
            if (r, c) in valid_targets:
                return (True, round(d * self.resolution_m, 3))
            if d > dist_map.get((r, c), float("inf")):
                continue
            for dr, dc, step_cost in neighbors:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < self.rows and 0 <= nc < self.cols):
                    continue
                if self.grid[nr][nc] in blocked:
                    continue
                # Prevent diagonal corner-cutting through solid obstacles
                if dr != 0 and dc != 0 and (
                    self.grid[r + dr][c] in blocked or self.grid[r][c + dc] in blocked
                ):
                    continue
                nd = d + step_cost
                if nd < dist_map.get((nr, nc), float("inf")):
                    dist_map[(nr, nc)] = nd
                    heapq.heappush(heap, (nd, nr, nc))

        return (False, float("inf"))

    def reachable_cells(
        self,
        start_cells: list[tuple[int, int]],
        blocked_values: tuple[int, ...] = (1,),
    ) -> set[tuple[int, int]]:
        """Return all cells reachable from start_cells via 4-connected BFS."""
        blocked = set(blocked_values)
        visited: set[tuple[int, int]] = set()
        queue: deque[tuple[int, int]] = deque()
        for r, c in start_cells:
            if 0 <= r < self.rows and 0 <= c < self.cols and self.grid[r][c] not in blocked:
                if (r, c) not in visited:
                    visited.add((r, c))
                    queue.append((r, c))
        while queue:
            r, c = queue.popleft()
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if (
                    0 <= nr < self.rows
                    and 0 <= nc < self.cols
                    and (nr, nc) not in visited
                    and self.grid[nr][nc] not in blocked
                ):
                    visited.add((nr, nc))
                    queue.append((nr, nc))
        return visited

    def clearance_transform(
        self,
        blocked_values: tuple[int, ...] = (1,),
        include_walls: bool = False,
    ) -> list[list[float]]:
        """Compute distance (m) from each cell center to the nearest obstacle (and walls if set)."""
        blocked = set(blocked_values)
        dist = [[float("inf")] * self.cols for _ in range(self.rows)]
        heap: list[tuple[float, int, int]] = []

        for r in range(self.rows):
            for c in range(self.cols):
                if self.grid[r][c] in blocked:
                    dist[r][c] = 0.0
                    heapq.heappush(heap, (0.0, r, c))
                elif include_walls and (
                    r == 0 or c == 0 or r == self.rows - 1 or c == self.cols - 1
                ):
                    dist[r][c] = 0.5
                    heapq.heappush(heap, (0.5, r, c))

        neighbors = (
            (-1, 0, 1.0),
            (1, 0, 1.0),
            (0, -1, 1.0),
            (0, 1, 1.0),
            (-1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)),
            (1, -1, math.sqrt(2.0)),
            (1, 1, math.sqrt(2.0)),
        )
        while heap:
            d, r, c = heapq.heappop(heap)
            if d > dist[r][c]:
                continue
            for dr, dc, step_cost in neighbors:
                nr, nc = r + dr, c + dc
                if 0 <= nr < self.rows and 0 <= nc < self.cols:
                    nd = d + step_cost
                    if nd < dist[nr][nc]:
                        dist[nr][nc] = nd
                        heapq.heappush(heap, (nd, nr, nc))

        return [
            [
                round(
                    (dist[r][c] if dist[r][c] != float("inf") else max(self.rows, self.cols))
                    * self.resolution_m,
                    3,
                )
                for c in range(self.cols)
            ]
            for r in range(self.rows)
        ]

    def has_turning_circle(
        self,
        diameter_m: float = 1.50,
        blocked_values: tuple[int, ...] = (1,),
    ) -> tuple[bool, Point2D | None]:
        """Check whether a circle of given diameter fits entirely free inside the room (NumPy vectorized)."""
        radius_m = diameter_m / 2.0
        if self.width_m + 1e-4 < diameter_m or self.height_m + 1e-4 < diameter_m:
            return (False, None)

        res = self.resolution_m
        half_cell = res / 2.0
        req_sq = (radius_m + half_cell * 0.6) ** 2

        arr = np.asarray(self.grid)
        blocked_mask = np.isin(arr, blocked_values)
        br, bc = np.nonzero(blocked_mask)
        bx = (bc.astype(np.float64) + 0.5) * res
        by = (br.astype(np.float64) + 0.5) * res

        r_lo = max(0, math.floor((radius_m - half_cell) / res))
        r_hi = min(self.rows - 1, math.ceil((self.height_m - radius_m - half_cell) / res))
        c_lo = max(0, math.floor((radius_m - half_cell) / res))
        c_hi = min(self.cols - 1, math.ceil((self.width_m - radius_m - half_cell) / res))

        if r_hi >= r_lo and c_hi >= c_lo:
            rs = np.arange(r_lo, r_hi + 1, dtype=np.intp)
            cs = np.arange(c_lo, c_hi + 1, dtype=np.intp)
            grid_r, grid_c = np.meshgrid(rs, cs, indexing="ij")
            flat_r = grid_r.ravel()
            flat_c = grid_c.ravel()

            cand_x = (flat_c.astype(np.float64) + 0.5) * res
            cand_y = (flat_r.astype(np.float64) + 0.5) * res
            in_bounds = (
                (cand_x >= radius_m - 1e-4)
                & (cand_y >= radius_m - 1e-4)
                & (cand_x <= self.width_m - radius_m + 1e-4)
                & (cand_y <= self.height_m - radius_m + 1e-4)
                & (~blocked_mask[flat_r, flat_c])
            )
            cand_x = cand_x[in_bounds]
            cand_y = cand_y[in_bounds]

            if len(cand_x) > 0:
                if len(bx) == 0:
                    return (True, (round(float(cand_x[0]), 3), round(float(cand_y[0]), 3)))
                chunk = 512
                for start in range(0, len(cand_x), chunk):
                    sx = cand_x[start : start + chunk, None]
                    sy = cand_y[start : start + chunk, None]
                    dist_sq = (sx - bx[None, :]) ** 2 + (sy - by[None, :]) ** 2
                    ok_idx = np.flatnonzero(np.all(dist_sq >= req_sq, axis=1))
                    if len(ok_idx) > 0:
                        k = int(ok_idx[0]) + start
                        return (True, (round(float(cand_x[k]), 3), round(float(cand_y[k]), 3)))

        # Fallback: check exact room center when dimensions match diameter_m tightly
        cx, cy = self.width_m / 2.0, self.height_m / 2.0
        if (
            cx >= radius_m - 1e-4
            and cy >= radius_m - 1e-4
            and self.width_m - cx >= radius_m - 1e-4
            and self.height_m - cy >= radius_m - 1e-4
        ):
            if len(bx) == 0 or bool(np.all((cx - bx) ** 2 + (cy - by) ** 2 >= req_sq)):
                return (True, (round(cx, 3), round(cy, 3)))

        return (False, None)
