from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from .geometry import Rect
from .models import (
    FixtureSpec,
    FloorSpec,
    FootprintShape,
    FootprintSpec,
    HouseProjectSpec,
    PlacementMode,
    SiteSpec,
    WallSide,
)


class RectModel(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float

    @model_validator(mode="after")
    def _check_bounds(self) -> RectModel:
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("Rect requires x2 > x1 and y2 > y1.")
        return self

    def to_rect(self) -> Rect:
        return Rect(self.x1, self.y1, self.x2, self.y2)


class SiteConfig(BaseModel):
    plot_width_m: float = Field(default=20.0, gt=0)
    plot_depth_m: float = Field(default=30.0, gt=0)
    north_angle_deg: float = 0.0
    street_side: WallSide = "north"
    garden_side: WallSide = "south"
    climate_zone: str = "H1"
    setback_street_m: float = Field(default=5.0, ge=0.0)
    setback_north_m: float | None = Field(default=None, ge=0.0)
    setback_south_m: float | None = Field(default=None, ge=0.0)
    setback_west_m: float | None = Field(default=None, ge=0.0)
    setback_east_m: float | None = Field(default=None, ge=0.0)
    max_ces: float = Field(default=0.40, gt=0.0, le=1.0)
    max_height_m: float = Field(default=9.0, gt=1.0)
    min_green_space_ratio: float = Field(default=0.30, ge=0.0, le=1.0)
    building_offset_x_m: float | None = Field(default=None, ge=0.0)
    building_offset_y_m: float | None = Field(default=None, ge=0.0)


class FootprintConfig(BaseModel):
    shape: FootprintShape = "rectangle"
    width_m: float = Field(default=12.0, gt=1.0)
    height_m: float = Field(default=9.0, gt=1.0)
    cutout_width_m: float = Field(default=4.0, ge=0.0)
    cutout_height_m: float = Field(default=3.5, ge=0.0)
    cutout_corner: Literal["nw", "ne", "sw", "se"] = "se"
    patio_side: WallSide = "south"
    custom_voids: list[RectModel] = Field(default_factory=list)

    def to_spec(self) -> FootprintSpec:
        return FootprintSpec(
            shape=self.shape,
            width_m=self.width_m,
            height_m=self.height_m,
            cutout_width_m=self.cutout_width_m,
            cutout_height_m=self.cutout_height_m,
            cutout_corner=self.cutout_corner,
            patio_side=self.patio_side,
            custom_voids=tuple(v.to_rect() for v in self.custom_voids),
        )


class RoomProgramConfig(BaseModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    category: Literal["living", "bedroom", "wet", "circulation", "utility"]
    min_area_m2: float = Field(gt=0.5)
    max_area_m2: float = Field(gt=0.5)
    min_side_m: float = Field(gt=0.5)
    max_side_m: float = Field(gt=0.5)
    requires_exterior: bool = True
    prefer_south: bool = False
    color: str = "#e2e8f0"
    room_type: str = ""
    preferred_orientations: list[WallSide] = Field(default_factory=list)
    avoid_orientations: list[WallSide] = Field(default_factory=list)
    max_aspect_ratio: float = Field(default=3.0, ge=1.2)
    zone: Literal["day", "night", "service", "circulation"] = "day"
    floor_index: int = Field(default=0, ge=0)
    target_area_m2: float | None = None
    corridor_segments: int = Field(default=1, ge=1, le=3)

    @model_validator(mode="after")
    def _validate_ranges(self) -> RoomProgramConfig:
        if self.max_area_m2 < self.min_area_m2:
            raise ValueError(f"Room '{self.id}': max_area_m2 < min_area_m2.")
        if self.max_side_m < self.min_side_m:
            raise ValueError(f"Room '{self.id}': max_side_m < min_side_m.")
        return self


class AdjacencyConfig(BaseModel):
    room_a: str
    room_b: str
    min_shared_wall_m: float = Field(default=1.0, ge=0.0)
    relation: Literal["required", "preferred", "forbidden"] = "required"
    weight: int = 10
    connection_kind: Literal["door", "archway", "sliding", "acoustic_door", "none"] = "door"


class FixtureConfig(BaseModel):
    id: str = Field(min_length=1)
    label: str | None = None
    width: float | None = Field(default=None, gt=0)
    depth: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)
    clearance: float | None = Field(default=None, ge=0)
    color: str | None = None
    placement_mode: PlacementMode | None = None
    allowed_rotations: list[int] | None = None
    side_clearance_left: float | None = None
    side_clearance_right: float | None = None
    rear_clearance: float | None = None
    category: str | None = None
    tags: list[str] | None = None
    requires_water: bool | None = None
    requires_drain: bool | None = None
    requires_power_w: int | None = None
    requires_dedicated_circuit: bool | None = None
    requires_vent: bool | None = None
    can_overlap_tags: list[str] | None = None
    stretchable_max_width: float | None = None
    elevation_z: float | None = None
    cost_eur: float | None = None
    optional: bool | None = None
    functional_pairs: list[tuple[str, str, float]] | None = None


class FloorConfig(BaseModel):
    floor_index: int = Field(default=0, ge=0)
    label: str = "RDC"
    footprint: FootprintConfig = Field(default_factory=FootprintConfig)
    rooms: list[RoomProgramConfig] = Field(default_factory=list)
    adjacencies: list[AdjacencyConfig] = Field(default_factory=list)
    ceiling_height_m: float = Field(default=2.50, gt=1.8)


class HouseProjectConfig(BaseModel):
    name: str = "My Custom House"
    site: SiteConfig = Field(default_factory=SiteConfig)
    footprints: list[FootprintConfig] = Field(default_factory=list)
    floors: list[FloorConfig] = Field(default_factory=list)
    fixtures_by_room: dict[str, list[str | FixtureConfig]] = Field(default_factory=dict)
    profile_name: str = "balanced"
    profile_overrides: dict[str, Any] = Field(default_factory=dict)
    target_budget_eur: float | None = Field(default=None, gt=0)
    pmr_required: bool = False
    grid_step_m: float = Field(default=0.50, gt=0.1, le=2.0)
    interior_step_m: float = Field(default=0.15, gt=0.02, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_floors(self) -> HouseProjectConfig:
        if not self.floors:
            raise ValueError("Project must define at least one floor in 'floors'.")
        return self


def _resolve_fixture_entry(entry: str | FixtureConfig) -> FixtureSpec:
    # Lazy import avoids circular dependency and allows standalone core usage
    try:
        from ..catalog.fixtures import FIXTURE_CATALOG, get_fixture
    except ImportError:
        FIXTURE_CATALOG = {}
        get_fixture = None  # type: ignore[assignment]

    if isinstance(entry, str):
        if get_fixture is None:
            raise ValueError(f"Cannot resolve catalog fixture '{entry}' without catalog module.")
        return get_fixture(entry)

    overrides = entry.model_dump(exclude_none=True)
    fid = overrides.pop("id")
    if "allowed_rotations" in overrides:
        overrides["allowed_rotations"] = tuple(overrides["allowed_rotations"])
    if "tags" in overrides:
        overrides["tags"] = tuple(overrides["tags"])
    if "can_overlap_tags" in overrides:
        overrides["can_overlap_tags"] = tuple(overrides["can_overlap_tags"])
    if "functional_pairs" in overrides:
        overrides["functional_pairs"] = tuple(tuple(p) for p in overrides["functional_pairs"])

    if fid in FIXTURE_CATALOG and get_fixture is not None:
        return get_fixture(fid, overrides=overrides)

    # Custom inline fixture not in catalog: require core dimensions
    for req in ("label", "width", "depth", "height", "clearance"):
        if req not in overrides:
            raise ValueError(
                f"Custom fixture '{fid}' is not in catalog and missing required field '{req}'."
            )
    return FixtureSpec(id=fid, **overrides)


def project_from_dict(data: dict[str, Any]) -> HouseProjectSpec:
    """Validate raw dictionary and convert to internal HouseProjectSpec."""
    from dataclasses import fields as dc_fields

    from ..solver.floorplan_cpsat import AdjacencyRule, RoomSpec

    room_spec_fields = {f.name for f in dc_fields(RoomSpec)}
    adj_rule_fields = {f.name for f in dc_fields(AdjacencyRule)}

    cfg = HouseProjectConfig.model_validate(data)
    site = SiteSpec(**cfg.site.model_dump())

    floors: list[FloorSpec] = []
    for fcfg in cfg.floors:
        room_specs = []
        for r in fcfg.rooms:
            kwargs: dict[str, Any] = {
                "id": r.id,
                "label": r.label,
                "category": r.category,
                "min_area_m2": r.min_area_m2,
                "max_area_m2": r.max_area_m2,
                "min_side_m": r.min_side_m,
                "max_side_m": r.max_side_m,
                "requires_exterior": r.requires_exterior,
                "prefer_south": r.prefer_south,
                "color": r.color,
                "preferred_orientations": tuple(r.preferred_orientations),
                "avoid_orientations": tuple(r.avoid_orientations),
                "max_aspect_ratio": r.max_aspect_ratio,
                "zone": r.zone,
                "floor_index": r.floor_index,
                "target_area_m2": r.target_area_m2,
                "corridor_segments": r.corridor_segments,
            }
            if r.room_type:
                kwargs["room_type"] = r.room_type
            filtered = {k: v for k, v in kwargs.items() if k in room_spec_fields}
            room_specs.append(RoomSpec(**filtered))

        adj_rules = []
        for a in fcfg.adjacencies:
            akwargs = {
                "room_a": a.room_a,
                "room_b": a.room_b,
                "min_shared_wall_m": a.min_shared_wall_m,
                "relation": a.relation,
                "weight": a.weight,
                "connection_kind": a.connection_kind,
            }
            adj_rules.append(AdjacencyRule(**{k: v for k, v in akwargs.items() if k in adj_rule_fields}))
        floors.append(
            FloorSpec(
                floor_index=fcfg.floor_index,
                label=fcfg.label,
                footprint=fcfg.footprint.to_spec(),
                room_specs=room_specs,
                adjacencies=adj_rules,
                ceiling_height_m=fcfg.ceiling_height_m,
            )
        )

    footprints = [fp.to_spec() for fp in cfg.footprints] or [floors[0].footprint]

    fixtures_by_room: dict[str, list[FixtureSpec]] = {}
    for room_id, entries in cfg.fixtures_by_room.items():
        fixtures_by_room[room_id] = [_resolve_fixture_entry(e) for e in entries]

    return HouseProjectSpec(
        name=cfg.name,
        site=site,
        footprints=footprints,
        floors=floors,
        fixtures_by_room=fixtures_by_room,
        profile_name=cfg.profile_name,
        profile_overrides=cfg.profile_overrides,
        target_budget_eur=cfg.target_budget_eur,
        pmr_required=cfg.pmr_required,
        grid_step_m=cfg.grid_step_m,
        interior_step_m=cfg.interior_step_m,
        metadata=cfg.metadata,
    )


def project_to_dict(spec: HouseProjectSpec) -> dict[str, Any]:
    """Serialize HouseProjectSpec to a JSON-compatible dictionary."""
    def _fp_dict(fp: FootprintSpec) -> dict[str, Any]:
        return {
            "shape": fp.shape,
            "width_m": fp.width_m,
            "height_m": fp.height_m,
            "cutout_width_m": fp.cutout_width_m,
            "cutout_height_m": fp.cutout_height_m,
            "cutout_corner": fp.cutout_corner,
            "patio_side": fp.patio_side,
            "custom_voids": [
                {"x1": v.x1, "y1": v.y1, "x2": v.x2, "y2": v.y2}
                for v in fp.custom_voids
            ],
        }

    floors_out = []
    for fl in spec.floors:
        rooms_out = []
        for r in fl.room_specs:
            rooms_out.append(
                {
                    "id": r.id,
                    "label": r.label,
                    "category": r.category,
                    "min_area_m2": r.min_area_m2,
                    "max_area_m2": r.max_area_m2,
                    "min_side_m": r.min_side_m,
                    "max_side_m": r.max_side_m,
                    "requires_exterior": r.requires_exterior,
                    "prefer_south": r.prefer_south,
                    "color": r.color,
                    "room_type": getattr(r, "room_type", ""),
                    "preferred_orientations": list(getattr(r, "preferred_orientations", ())),
                    "avoid_orientations": list(getattr(r, "avoid_orientations", ())),
                    "max_aspect_ratio": getattr(r, "max_aspect_ratio", 3.0),
                    "zone": getattr(r, "zone", "day"),
                    "floor_index": getattr(r, "floor_index", fl.floor_index),
                    "target_area_m2": getattr(r, "target_area_m2", None),
                    "corridor_segments": getattr(r, "corridor_segments", 1),
                }
            )
        adjs_out = [
            {
                "room_a": a.room_a,
                "room_b": a.room_b,
                "min_shared_wall_m": a.min_shared_wall_m,
                "relation": getattr(a, "relation", "required"),
                "weight": getattr(a, "weight", 10),
                "connection_kind": getattr(a, "connection_kind", "door"),
            }
            for a in fl.adjacencies
        ]
        floors_out.append(
            {
                "floor_index": fl.floor_index,
                "label": fl.label,
                "footprint": _fp_dict(fl.footprint),
                "rooms": rooms_out,
                "adjacencies": adjs_out,
                "ceiling_height_m": fl.ceiling_height_m,
            }
        )

    fixtures_out: dict[str, list[dict[str, Any]]] = {}
    for rid, flist in spec.fixtures_by_room.items():
        fixtures_out[rid] = [
            {
                "id": f.id,
                "label": f.label,
                "width": f.width,
                "depth": f.depth,
                "height": f.height,
                "clearance": f.clearance,
                "color": f.color,
                "placement_mode": f.placement_mode,
                "allowed_rotations": list(f.allowed_rotations),
                "side_clearance_left": f.side_clearance_left,
                "side_clearance_right": f.side_clearance_right,
                "rear_clearance": f.rear_clearance,
                "category": f.category,
                "tags": list(f.tags),
                "requires_water": f.requires_water,
                "requires_drain": f.requires_drain,
                "requires_power_w": f.requires_power_w,
                "requires_dedicated_circuit": f.requires_dedicated_circuit,
                "requires_vent": f.requires_vent,
                "can_overlap_tags": list(f.can_overlap_tags),
                "stretchable_max_width": f.stretchable_max_width,
                "elevation_z": f.elevation_z,
                "cost_eur": f.cost_eur,
                "optional": f.optional,
                "functional_pairs": [list(p) for p in f.functional_pairs],
            }
            for f in flist
        ]

    return {
        "name": spec.name,
        "site": {
            "plot_width_m": spec.site.plot_width_m,
            "plot_depth_m": spec.site.plot_depth_m,
            "north_angle_deg": spec.site.north_angle_deg,
            "street_side": spec.site.street_side,
            "garden_side": spec.site.garden_side,
            "climate_zone": spec.site.climate_zone,
            "setback_street_m": spec.site.setback_street_m,
            "setback_north_m": spec.site.setback_north_m,
            "setback_south_m": spec.site.setback_south_m,
            "setback_west_m": spec.site.setback_west_m,
            "setback_east_m": spec.site.setback_east_m,
            "max_ces": spec.site.max_ces,
            "max_height_m": spec.site.max_height_m,
            "min_green_space_ratio": spec.site.min_green_space_ratio,
            "building_offset_x_m": spec.site.building_offset_x_m,
            "building_offset_y_m": spec.site.building_offset_y_m,
        },
        "footprints": [_fp_dict(fp) for fp in spec.footprints],
        "floors": floors_out,
        "fixtures_by_room": fixtures_out,
        "profile_name": spec.profile_name,
        "profile_overrides": spec.profile_overrides,
        "target_budget_eur": spec.target_budget_eur,
        "pmr_required": spec.pmr_required,
        "grid_step_m": spec.grid_step_m,
        "interior_step_m": spec.interior_step_m,
        "metadata": spec.metadata,
    }


def load_project_json(path: str | Path) -> HouseProjectSpec:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return project_from_dict(data)


def save_project_json(spec: HouseProjectSpec, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(project_to_dict(spec), indent=2, ensure_ascii=False), encoding="utf-8")
    return out
