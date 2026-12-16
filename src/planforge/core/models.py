from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .geometry import Point2D, Rect

WallSide = Literal["north", "south", "west", "east"]
OpeningKind = Literal[
    "door",
    "window",
    "bay_window",
    "sliding_door",
    "pocket_door",
    "archway",
    "garage_door",
]
DoorSwing = Literal[
    "inward_left",
    "inward_right",
    "outward_left",
    "outward_right",
    "sliding",
    "none",
]
UtilityKind = Literal[
    "water_riser",
    "electrical_panel",
    "drain_stack",
    "vmc_unit",
    "heating_manifold",
    "gas_inlet",
]
PlacementMode = Literal["wall", "corner", "freestanding", "island", "ceiling"]
FootprintShape = Literal["rectangle", "l_shape", "u_shape", "t_shape", "custom_voids"]


@dataclass(frozen=True)
class Opening:
    kind: OpeningKind
    wall: WallSide
    offset: float  # Distance from wall start (m)
    width: float  # Opening width (m)
    sill_height: float = 0.0  # Window sill height (0.0 for doors / bay windows)
    swing: DoorSwing = "inward_left"
    is_exterior: bool = False
    height: float | None = None  # Explicit opening height (m); inferred if None
    target_room_id: str | None = None

    def span(self) -> tuple[float, float]:
        return (self.offset, self.offset + self.width)

    @property
    def is_window_like(self) -> bool:
        return self.kind in ("window", "bay_window")

    @property
    def is_door_like(self) -> bool:
        return self.kind in (
            "door",
            "sliding_door",
            "pocket_door",
            "archway",
            "garage_door",
        )

    @property
    def glazing_area_m2(self) -> float:
        if self.kind == "window":
            h = self.height if self.height is not None else max(0.8, 2.15 - self.sill_height)
            return round(self.width * h, 3)
        if self.kind == "bay_window":
            h = self.height if self.height is not None else 2.15
            return round(self.width * h, 3)
        return 0.0

    def clearance_rect(self, room_w: float, room_h: float) -> Rect | None:
        """Interior swing/approach clearance box for doors and bay windows."""
        if self.kind == "window":
            return None

        if self.kind == "bay_window":
            depth = 0.60
        elif self.kind == "door" and self.swing in ("inward_left", "inward_right"):
            depth = self.width
        elif self.kind == "garage_door":
            depth = 0.80
        else:
            # sliding_door, pocket_door, archway, or outward-swinging door still need passage space
            depth = 0.65

        w = self.width
        if self.wall == "north":
            return Rect(self.offset, 0.0, self.offset + w, min(depth, room_h))
        if self.wall == "south":
            return Rect(self.offset, max(0.0, room_h - depth), self.offset + w, room_h)
        if self.wall == "west":
            return Rect(0.0, self.offset, min(depth, room_w), self.offset + w)
        return Rect(max(0.0, room_w - depth), self.offset, room_w, self.offset + w)


@dataclass(frozen=True)
class UtilityPoint:
    kind: UtilityKind
    x: float
    y: float
    label: str = ""


@dataclass(frozen=True)
class FixtureSpec:
    id: str
    label: str
    width: float  # Length along wall / local X (m)
    depth: float  # Depth from wall / local Y (m)
    height: float  # Total height (m)
    clearance: float  # Front operational clearance (m)
    color: str = "#cbd5e1"
    placement_mode: PlacementMode = "wall"
    allowed_rotations: tuple[int, ...] = (0, 90, 180, 270)
    side_clearance_left: float = 0.0
    side_clearance_right: float = 0.0
    rear_clearance: float = 0.0
    category: str = "generic"
    tags: tuple[str, ...] = ()
    requires_water: bool = False
    requires_drain: bool = False
    requires_power_w: int = 0
    requires_dedicated_circuit: bool = False
    requires_vent: bool = False
    can_overlap_tags: tuple[str, ...] = ()
    stretchable_max_width: float | None = None
    elevation_z: float = 0.0
    cost_eur: float = 0.0
    optional: bool = False
    # Relation tuples: ("near"|"facing"|"avoid_sightline"|"aligned_with", target_id_or_tag, param)
    functional_pairs: tuple[tuple[str, str, float], ...] = ()


@dataclass(frozen=True)
class PlacedFixture:
    spec: FixtureSpec
    wall: WallSide
    offset: float
    body: Rect
    clearance_zone: Rect
    rotation_deg: int = 0
    side_clearances: tuple[Rect, ...] = ()
    facing_dir: Point2D = (0.0, 1.0)

    def all_clearances(self) -> tuple[Rect, ...]:
        return (self.clearance_zone, *self.side_clearances)


@dataclass
class Room:
    name: str
    width: float
    height: float
    openings: list[Opening] = field(default_factory=list)
    utilities: list[UtilityPoint] = field(default_factory=list)
    room_type: str = "generic"
    floor_index: int = 0
    ceiling_height_m: float = 2.50
    exterior_walls: tuple[WallSide, ...] = ()
    north_angle_deg: float = 0.0
    id: str = ""


@dataclass(frozen=True)
class CriterionScore:
    criterion_id: str
    domain: str
    label: str
    score: float  # Normalized [0, 100]
    weight: float
    raw_value: float | str
    unit: str
    explanation: str


@dataclass
class ScoredLayout:
    placements: list[PlacedFixture]
    total_score: float
    breakdown: dict[str, float]
    criteria: list[CriterionScore] = field(default_factory=list)
    circulation_ok: bool = True
    min_passage_m: float = 0.0
    pmr_circle_center: Point2D | None = None


@dataclass(frozen=True)
class SiteSpec:
    plot_width_m: float = 20.0
    plot_depth_m: float = 30.0
    north_angle_deg: float = 0.0  # Clockwise angle of geographic North relative to top of plan (0 = top)
    street_side: WallSide = "north"
    garden_side: WallSide = "south"
    climate_zone: str = "H1"  # French RE2020 climate zone (H1/H2/H3)
    setback_street_m: float = 5.0
    setback_north_m: float | None = None
    setback_south_m: float | None = None
    setback_west_m: float | None = None
    setback_east_m: float | None = None
    max_ces: float = 0.40  # Maximum ground footprint ratio (Coefficient d'Emprise au Sol)
    max_height_m: float = 9.0
    min_green_space_ratio: float = 0.30
    building_offset_x_m: float | None = None
    building_offset_y_m: float | None = None


@dataclass(frozen=True)
class FootprintSpec:
    shape: FootprintShape = "rectangle"
    width_m: float = 12.0
    height_m: float = 9.0
    # Cutout proportions or explicit void rectangles for L / U / T / custom shapes
    cutout_width_m: float = 4.0
    cutout_height_m: float = 3.5
    cutout_corner: Literal["nw", "ne", "sw", "se"] = "se"
    patio_side: WallSide = "south"
    custom_voids: tuple[Rect, ...] = ()

    def void_rects(self, grid_step_m: float = 0.50) -> list[Rect]:
        """Compute exact grid-aligned rectangular voids defining non-rectangular footprints."""
        def snap(val: float) -> float:
            return round(round(val / grid_step_m) * grid_step_m, 3)

        if self.shape == "rectangle":
            return []
        if self.shape == "custom_voids":
            return list(self.custom_voids)

        w, h = self.width_m, self.height_m
        cw = min(snap(self.cutout_width_m), max(grid_step_m, w - 2 * grid_step_m))
        ch = min(snap(self.cutout_height_m), max(grid_step_m, h - 2 * grid_step_m))

        if self.shape == "l_shape":
            if self.cutout_corner == "nw":
                return [Rect(0.0, 0.0, cw, ch)]
            if self.cutout_corner == "ne":
                return [Rect(w - cw, 0.0, w, ch)]
            if self.cutout_corner == "sw":
                return [Rect(0.0, h - ch, cw, h)]
            return [Rect(w - cw, h - ch, w, h)]

        if self.shape == "u_shape":
            # Central courtyard cutout on patio_side
            wing_w = snap((w - cw) / 2.0)
            wing_h = snap((h - ch) / 2.0)
            if self.patio_side == "south":
                x1 = wing_w
                x2 = w - wing_w
                return [Rect(x1, h - ch, x2, h)] if x2 > x1 else []
            if self.patio_side == "north":
                x1 = wing_w
                x2 = w - wing_w
                return [Rect(x1, 0.0, x2, ch)] if x2 > x1 else []
            if self.patio_side == "west":
                y1 = wing_h
                y2 = h - wing_h
                return [Rect(0.0, y1, cw, y2)] if y2 > y1 else []
            y1 = wing_h
            y2 = h - wing_h
            return [Rect(w - cw, y1, w, y2)] if y2 > y1 else []

        if self.shape == "t_shape":
            # Two corner cutouts on opposite corners of the stem side
            side_w = snap(cw / 2.0)
            side_h = snap(ch / 2.0)
            if self.patio_side in ("south", "north"):
                if self.patio_side == "south":
                    return [Rect(0.0, h - ch, side_w, h), Rect(w - side_w, h - ch, w, h)]
                return [Rect(0.0, 0.0, side_w, ch), Rect(w - side_w, 0.0, w, ch)]
            if self.patio_side == "west":
                return [Rect(0.0, 0.0, cw, side_h), Rect(0.0, h - side_h, cw, h)]
            return [Rect(w - cw, 0.0, w, side_h), Rect(w - cw, h - side_h, w, h)]

        return []

    @property
    def net_area_m2(self) -> float:
        gross = self.width_m * self.height_m
        void_area = sum(v.area for v in self.void_rects())
        return round(max(0.0, gross - void_area), 2)


@dataclass
class FloorSpec:
    floor_index: int
    label: str
    footprint: FootprintSpec
    room_specs: list[Any] = field(default_factory=list)
    adjacencies: list[Any] = field(default_factory=list)
    ceiling_height_m: float = 2.50


@dataclass
class HouseProjectSpec:
    name: str
    site: SiteSpec = field(default_factory=SiteSpec)
    footprints: list[FootprintSpec] = field(default_factory=list)
    floors: list[FloorSpec] = field(default_factory=list)
    fixtures_by_room: dict[str, list[FixtureSpec]] = field(default_factory=dict)
    profile_name: str = "balanced"
    profile_overrides: dict[str, Any] = field(default_factory=dict)
    target_budget_eur: float | None = None
    pmr_required: bool = False
    grid_step_m: float = 0.50
    interior_step_m: float = 0.15
    metadata: dict[str, Any] = field(default_factory=dict)
