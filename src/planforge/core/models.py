from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal
from .geometry import Rect

WallSide = Literal["north", "south", "west", "east"]


@dataclass(frozen=True)
class Opening:
    kind: Literal["door", "window"]
    wall: WallSide
    offset: float       # Distance depuis l'origine du mur (m)
    width: float        # Largeur de l'ouvrant (m)
    sill_height: float = 0.0  # Hauteur d'allège (0 pour une porte, ~1.0m pour fenêtre)

    def span(self) -> tuple[float, float]:
        return (self.offset, self.offset + self.width)

    def clearance_rect(self, room_w: float, room_h: float) -> Rect | None:
        """Zone de débattement intérieure (portes uniquement)."""
        if self.kind != "door":
            return None
        w = self.width
        if self.wall == "north":
            return Rect(self.offset, 0.0, self.offset + w, w)
        if self.wall == "south":
            return Rect(self.offset, room_h - w, self.offset + w, room_h)
        if self.wall == "west":
            return Rect(0.0, self.offset, w, self.offset + w)
        return Rect(room_w - w, self.offset, room_w, self.offset + w)


@dataclass(frozen=True)
class UtilityPoint:
    kind: Literal["water_riser", "electrical_panel"]
    x: float
    y: float


@dataclass(frozen=True)
class FixtureSpec:
    id: str
    label: str
    width: float        # Longueur le long du mur (m)
    depth: float        # Profondeur depuis le mur (m)
    height: float       # Hauteur totale (m)
    clearance: float    # Espace libre requis devant l'équipement (m)
    color: str = "#cbd5e1"


@dataclass(frozen=True)
class PlacedFixture:
    spec: FixtureSpec
    wall: WallSide
    offset: float
    body: Rect
    clearance_zone: Rect


@dataclass
class Room:
    name: str
    width: float
    height: float
    openings: list[Opening] = field(default_factory=list)
    utilities: list[UtilityPoint] = field(default_factory=list)


@dataclass
class ScoredLayout:
    placements: list[PlacedFixture]
    total_score: float
    breakdown: dict[str, float]