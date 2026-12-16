from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    # Official MCP Python SDK >= 2.0
    from mcp.server.mcpserver import MCPServer as _MCPApp
except ImportError:
    # Legacy MCP SDK 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPApp  # type: ignore[assignment]

from ..adapters.dxf_exporter import export_full_house_dxf, export_layout_dxf
from ..adapters.html_report import export_interactive_html
from ..adapters.ifc_exporter import export_house_ifc
from ..adapters.svg_renderer import export_house_svg, export_layout_svg
from ..catalog import (
    FIXTURE_CATALOG,
    PROFILE_CATALOG,
    get_fixture,
    get_profile,
    get_room_fixtures,
    list_fixtures_by_room_type,
)
from ..core.models import FixtureSpec, Opening, Room, UtilityPoint
from ..core.paths import get_output_dir
from ..core.project_io import project_from_dict
from ..rules.nfc15100 import generate_kitchen_electrical_plan, generate_room_electrical_plan
from ..scoring.criteria import evaluate_room_layout
from ..scoring.engine import rerank_houses
from ..solver.floorplan_cpsat import AdjacencyRule, RoomSpec
from ..solver.generator import generate_valid_layouts
from ..solver.interior_solver import SolverMode, optimize_room
from ..solver.pipeline import export_full_house_svg, run_full_house_pipeline, run_house_exploration
from ..solver.scorer import score_kitchen_layout

mcp = _MCPApp("planforge")


@mcp.tool()
def generate_full_floorplan(
    building_width_m: float,
    building_height_m: float,
    rooms: list[dict[str, Any]],
    adjacencies: list[dict[str, Any]],
    output_svg_path: str | None = None,
) -> dict[str, Any]:
    """Generate and optimize a complete residential floorplan with CP-SAT, automatic doors, and kitchen interior layout."""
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

    out_path = (
        Path(output_svg_path).resolve()
        if output_svg_path
        else (get_output_dir("mcp", "svg") / "planforge_house.svg").resolve()
    )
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
    output_prefix: str | None = None,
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

    if output_prefix:
        prefix_p = Path(output_prefix)
        svg_path = prefix_p.with_suffix(".svg").resolve()
        dxf_target = prefix_p.with_suffix(".dxf")
    else:
        svg_path = (get_output_dir("mcp", "svg") / "kitchen_optimized.svg").resolve()
        dxf_target = get_output_dir("mcp", "dxf") / "kitchen_optimized.dxf"
    export_layout_svg(room, best, svg_path)

    dxf_path_str: str | None = None
    if export_dxf:
        dxf_path = export_layout_dxf(room, best, dxf_target, electrical_plan=elec)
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


@mcp.tool()
def list_catalog_and_profiles(room_type: str = "all") -> dict[str, Any]:
    """List available fixtures in the catalog (60+ objects) and all 7 multi-criteria weight profiles."""
    items = list_fixtures_by_room_type(room_type)
    return {
        "total_catalog_fixtures": len(FIXTURE_CATALOG),
        "fixtures": [
            {
                "id": f.id,
                "label": f.label,
                "width_m": f.width,
                "depth_m": f.depth,
                "height_m": f.height,
                "clearance_m": f.clearance,
                "placement_mode": f.placement_mode,
                "cost_eur": f.cost_eur,
                "tags": list(f.tags),
            }
            for f in items
        ],
        "profiles": [
            {
                "id": p.id,
                "label": p.label,
                "description": p.description,
                "domain_weights": p.domain_weights,
            }
            for p in PROFILE_CATALOG.values()
        ],
    }


@mcp.tool()
def optimize_any_room(
    room_type: str,
    width_m: float,
    height_m: float,
    openings: list[dict[str, Any]],
    fixture_ids: list[str] | None = None,
    utilities: list[dict[str, Any]] | None = None,
    mode: SolverMode = "balanced",
    step_m: float = 0.20,
    output_prefix: str | None = None,
) -> dict[str, Any]:
    """Optimize furniture placement and fine spacing for any room type (bedroom, living, bathroom, kitchen, office, etc.)."""
    ops = [Opening(**op) for op in openings]
    utils = [UtilityPoint(**u) for u in (utilities or [])]
    room = Room(
        name=f"{room_type.capitalize()} ({width_m:.2f}m x {height_m:.2f}m)",
        width=width_m,
        height=height_m,
        openings=ops,
        utilities=utils,
        room_type=room_type,
        id=room_type,
    )
    fixtures = [get_fixture(fid) for fid in fixture_ids] if fixture_ids else get_room_fixtures(room_type)
    layouts = optimize_room(room, fixtures, mode=mode, step_m=step_m, top_k=5, score_fn=evaluate_room_layout)
    if not layouts:
        return {"status": "infeasible", "message": "No valid collision-free layout found."}

    best = layouts[0]
    elec = generate_room_electrical_plan(room, best.placements)
    svg_file: str | None = None
    dxf_file: str | None = None
    if output_prefix:
        svg_p = Path(f"{output_prefix}.svg").resolve()
        export_layout_svg(room, best, svg_p)
        dxf_p = export_layout_dxf(room, best, f"{output_prefix}.dxf", electrical_plan=elec)
        svg_file = str(svg_p)
        dxf_file = str(dxf_p.resolve())

    return {
        "status": "ok",
        "layouts_returned": len(layouts),
        "best_score": best.total_score,
        "circulation_ok": best.circulation_ok,
        "min_passage_m": best.min_passage_m,
        "pmr_circle_center": best.pmr_circle_center,
        "breakdown": best.breakdown,
        "nfc15100_compliant": elec.compliant,
        "placements": [
            {
                "id": p.spec.id,
                "label": p.spec.label,
                "wall": p.wall,
                "rotation_deg": p.rotation_deg,
                "body_m": [p.body.x1, p.body.y1, p.body.x2, p.body.y2],
            }
            for p in best.placements
        ],
        "svg_file": svg_file,
        "dxf_file": dxf_file,
    }


@mcp.tool()
def explore_house_designs(
    project_config: dict[str, Any],
    profile_name: str | None = None,
    max_variants_per_footprint: int = 3,
    mode: SolverMode = "fast",
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Run full combinatorial exploration across footprints, rooms, and 42 criteria, exporting HTML/SVG/DXF/IFC if output_dir is set."""
    spec = project_from_dict(project_config)
    prof = get_profile(profile_name) if profile_name else None
    report = run_house_exploration(
        spec,
        profile=prof,
        max_variants_per_footprint=max_variants_per_footprint,
        mode=mode,
        room_top_k=3,
    )
    if not report.variants:
        return {"status": "infeasible", "message": "No feasible house design found."}

    artifacts: dict[str, str] = {}
    if output_dir:
        out_p = Path(output_dir).resolve()
        out_p.mkdir(parents=True, exist_ok=True)
        svg_dir = out_p / "svg"
        dxf_dir = out_p / "dxf"
        ifc_dir = out_p / "ifc"
        svg_dir.mkdir(parents=True, exist_ok=True)
        dxf_dir.mkdir(parents=True, exist_ok=True)
        ifc_dir.mkdir(parents=True, exist_ok=True)
        html_p = export_interactive_html(report, out_p / "dashboard.html")
        best = report.variants[0]
        svg_p = export_house_svg(best, svg_dir / "best_floor_0.svg", floor_index=0)
        dxf_p = export_full_house_dxf(best, dxf_dir / "best_floor_0.dxf", floor_index=0)
        ifc_p = export_house_ifc(best, ifc_dir / "best_house.ifc")
        artifacts = {"dashboard_html": str(html_p), "svg": str(svg_p), "dxf": str(dxf_p), "ifc": str(ifc_p)}

    return {
        "status": "ok",
        "project_name": report.project_name,
        "profile_used": report.profile.id,
        "variants_count": len(report.variants),
        "pareto_ids": report.pareto_ids,
        "artifacts": artifacts,
        "ranking": [
            {
                "variant_id": sh.variant_id,
                "footprint": sh.footprint_label,
                "total_score": sh.total_score,
                "pareto_optimal": sh.pareto_optimal,
                "cost_eur": sh.cost_breakdown.total_eur if sh.cost_breakdown else None,
                "domain_scores": sh.domain_scores,
            }
            for sh in report.variants
        ],
    }


@mcp.tool()
def rerank_house_designs(
    project_config: dict[str, Any],
    profile_name: str = "bioclimatic_re2020",
    domain_weight_overrides: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Explore a project once and return rankings under the specified intention profile & custom weights."""
    spec = project_from_dict(project_config)
    prof = get_profile(
        profile_name,
        overrides={"domain_weights": domain_weight_overrides} if domain_weight_overrides else None,
    )
    report = run_house_exploration(spec, profile=prof, max_variants_per_footprint=3, mode="fast", room_top_k=2)
    reranked = rerank_houses(report.variants, prof)
    return {
        "status": "ok",
        "profile": prof.id,
        "weights": prof.domain_weights,
        "ranking": [
            {"variant_id": sh.variant_id, "total_score": sh.total_score, "domain_scores": sh.domain_scores}
            for sh in reranked
        ],
    }


@mcp.tool()
def audit_house_compliance(project_config: dict[str, Any]) -> dict[str, Any]:
    """Audit the top generated design for NF C 15-100 electrical, plumbing slopes, PMR accessibility, and RE2020 bioclimatics."""
    spec = project_from_dict(project_config)
    report = run_house_exploration(spec, max_variants_per_footprint=1, mode="fast", room_top_k=1)
    if not report.variants:
        return {"status": "infeasible", "message": "No feasible house design found."}
    sh = report.variants[0]
    return {
        "status": "ok",
        "variant_id": sh.variant_id,
        "nfc15100": {
            "compliant": sh.electrical_schedule.compliant if sh.electrical_schedule else None,
            "score": sh.electrical_schedule.compliance_score if sh.electrical_schedule else None,
            "circuits": sh.electrical_schedule.total_circuits if sh.electrical_schedule else None,
            "warnings": sh.electrical_schedule.warnings if sh.electrical_schedule else [],
        },
        "plumbing": {
            "compliant": sh.plumbing_report.compliant if sh.plumbing_report else None,
            "score": sh.plumbing_report.score if sh.plumbing_report else None,
            "warnings": sh.plumbing_report.warnings if sh.plumbing_report else [],
        },
        "accessibility_pmr": {
            "compliant": sh.accessibility_audit.compliant if sh.accessibility_audit else None,
            "score": sh.accessibility_audit.overall_score if sh.accessibility_audit else None,
            "issues": sh.accessibility_audit.issues if sh.accessibility_audit else [],
        },
        "bioclimatic_re2020": {
            "glazing_ratio": sh.bioclimatic_audit.glazing_ratio if sh.bioclimatic_audit else None,
            "re2020_glazing_ok": sh.bioclimatic_audit.re2020_glazing_ok if sh.bioclimatic_audit else None,
            "score": sh.bioclimatic_audit.score if sh.bioclimatic_audit else None,
        },
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
