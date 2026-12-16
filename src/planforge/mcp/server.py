from __future__ import annotations
from pathlib import Path
from typing import Any

try:
    # Official MCP Python SDK >= 2.0
    from mcp.server.mcpserver import MCPServer as _MCPApp
except ImportError:
    # Legacy MCP SDK 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPApp  # type: ignore[assignment]

from ..adapters.dxf_exporter import export_layout_dxf
from ..adapters.svg_renderer import export_layout_svg
from ..core.models import FixtureSpec, Opening, Room, UtilityPoint
from ..rules.nfc15100 import generate_kitchen_electrical_plan
from ..solver.floorplan_cpsat import AdjacencyRule, RoomSpec, solve_floorplan_cpsat
from ..solver.generator import generate_valid_layouts
from ..solver.pipeline import export_full_house_svg, run_full_house_pipeline
from ..solver.scorer import score_kitchen_layout

mcp = _MCPApp("planforge")


@mcp.tool()
def generate_full_floorplan(
    building_width_m: float,
    building_height_m: float,
    rooms: list[dict[str, Any]],
    adjacencies: list[dict[str, Any]],
    output_svg_path: str = "planforge_house.svg",
) -> dict[str, Any]:
    """Generate and optimize a complete residential floorplan with CP-SAT, automatic doors, and kitchen interior layout.

    Args:
        building_width_m: Outer building width in meters (West-East).
        building_height_m: Outer building depth in meters (North-South, South is bottom).
        rooms: List of dicts with keys: id, label, category (living/bedroom/wet/circulation/utility),
               min_area_m2, max_area_m2, min_side_m, max_side_m, requires_exterior, prefer_south.
        adjacencies: List of dicts with keys: room_a, room_b, min_shared_wall_m.
        output_svg_path: Destination path for the rendered full-house SVG drawing.
    """
    specs = [
        RoomSpec(
            id=r["id"],
            label=r["label"],
            category=r["category"],
            min_area_m2=float(r["min_area_m2"]),
            max_area_m2=float(r["max_area_m2"]),
            min_side_m=float(r["min_side_m"]),
            max_side_m=float(r["max_side_m"]),
            requires_exterior=bool(r.get("requires_exterior", True)),
            prefer_south=bool(r.get("prefer_south", False)),
            color=str(r.get("color", "#e2e8f0")),
        )
        for r in rooms
    ]
    adj_rules = [
        AdjacencyRule(
            room_a=a["room_a"],
            room_b=a["room_b"],
            min_shared_wall_m=float(a.get("min_shared_wall_m", 1.0)),
        )
        for a in adjacencies
    ]

    default_kitchen_fixtures = [
        FixtureSpec("frigo", "Fridge", 0.65, 0.65, 2.00, 0.90, "#bfdbfe"),
        FixtureSpec("evier", "Sink", 1.20, 0.60, 0.90, 0.90, "#bae6fd"),
        FixtureSpec("cuisson", "Hob", 0.90, 0.60, 0.90, 1.00, "#fecaca"),
        FixtureSpec("plan_travail", "Worktop", 1.20, 0.60, 0.90, 0.80, "#fde68a"),
    ]

    result = run_full_house_pipeline(
        building_width_m=building_width_m,
        building_height_m=building_height_m,
        room_specs=specs,
        adjacencies=adj_rules,
        fixtures_by_room={"cuisine": default_kitchen_fixtures},
    )
    if not result:
        return {"status": "infeasible", "message": "No valid partition found. Relax area or adjacency bounds."}

    out_path = Path(output_svg_path).resolve()
    export_full_house_svg(result, out_path)

    kitchen_detail = result.detailed_rooms.get("cuisine")
    kitchen_score = (
        kitchen_detail.best_layout.total_score
        if kitchen_detail and kitchen_detail.best_layout
        else None
    )
    elec_compliant = (
        kitchen_detail.electrical_plan.compliant
        if kitchen_detail and kitchen_detail.electrical_plan
        else None
    )

    return {
        "status": "ok",
        "objective_score": result.floorplan.objective_score,
        "wet_cluster_span_m": result.floorplan.wet_cluster_span_m,
        "kitchen_interior_score": kitchen_score,
        "kitchen_nfc15100_compliant": elec_compliant,
        "svg_file": str(out_path),
        "rooms": [
            {
                "id": sr.spec.id,
                "label": sr.spec.label,
                "area_m2": sr.area_m2,
                "bounds_m": [sr.rect.x1, sr.rect.y1, sr.rect.x2, sr.rect.y2],
            }
            for sr in result.floorplan.rooms
        ],
    }


@mcp.tool()
def optimize_single_kitchen(
    width_m: float,
    height_m: float,
    window_wall: str = "north",
    window_offset_m: float = 1.2,
    door_wall: str = "south",
    door_offset_m: float = 0.3,
    water_riser_x: float = 0.15,
    water_riser_y: float = 0.15,
    export_dxf: bool = True,
    output_prefix: str = "kitchen_optimized",
) -> dict[str, Any]:
    """Optimize a single kitchen layout, audit NF C 15-100 compliance, and export SVG + multi-layer DXF."""
    room = Room(
        name=f"Kitchen ({width_m:.2f}m x {height_m:.2f}m)",
        width=width_m,
        height=height_m,
        openings=[
            Opening("window", window_wall, window_offset_m, 1.20, sill_height=1.00),  # type: ignore[arg-type]
            Opening("door", door_wall, door_offset_m, 0.90),  # type: ignore[arg-type]
        ],
        utilities=[UtilityPoint("water_riser", water_riser_x, water_riser_y)],
    )
    fixtures = [
        FixtureSpec("frigo", "Fridge", 0.65, 0.65, 2.00, 0.90, "#bfdbfe"),
        FixtureSpec("evier", "Sink", 1.20, 0.60, 0.90, 0.90, "#bae6fd"),
        FixtureSpec("cuisson", "Hob", 0.90, 0.60, 0.90, 1.00, "#fecaca"),
        FixtureSpec("plan_travail", "Worktop", 1.20, 0.60, 0.90, 0.80, "#fde68a"),
    ]

    valid = generate_valid_layouts(room, fixtures, step=0.30, max_layouts=800)
    if not valid:
        return {"status": "infeasible", "message": "No collision-free fixture layout found."}

    scored = sorted(
        (score_kitchen_layout(room, layout) for layout in valid),
        key=lambda s: s.total_score,
        reverse=True,
    )
    best = scored[0]
    elec = generate_kitchen_electrical_plan(room, best.placements)

    svg_path = Path(f"{output_prefix}.svg").resolve()
    export_layout_svg(room, best, svg_path)

    dxf_path_str: str | None = None
    if export_dxf:
        dxf_path = export_layout_dxf(room, best, f"{output_prefix}.dxf", electrical_plan=elec)
        dxf_path_str = str(dxf_path.resolve())

    return {
        "status": "ok",
        "valid_layouts_evaluated": len(scored),
        "best_score": best.total_score,
        "score_breakdown": best.breakdown,
        "nfc15100_compliant": elec.compliant,
        "nfc15100_warnings": elec.warnings,
        "estimated_conduit_m": elec.estimated_cable_length_m,
        "svg_file": str(svg_path),
        "dxf_file": dxf_path_str,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()