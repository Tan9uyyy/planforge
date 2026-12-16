from __future__ import annotations
from dataclasses import dataclass
import math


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
    def center(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0)

    def overlaps(self, other: Rect, tol: float = 1e-4) -> bool:
        return not (
            self.x2 <= other.x1 + tol
            or self.x1 >= other.x2 - tol
            or self.y2 <= other.y1 + tol
            or self.y1 >= other.y2 - tol
        )


def euclidean_dist(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def manhattan_dist(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return abs(p1[0] - p2[0]) + abs(p1[1] - p2[1])