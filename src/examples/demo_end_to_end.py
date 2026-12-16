from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.dxf_exporter import export_layout_dxf
from planforge.core.models import FixtureSpec
from planforge.core.paths import get_output_dir
from planforge.solver.floorplan_cpsat import AdjacencyRule, RoomSpec
from planforge.solver.pipeline import export_full_house_svg, run_full_house_pipeline


def main() -> None:
    specs = [
        RoomSpec("sejour", "Séjour / Salon", "living", 28.0, 36.0, 4.5, 7.5, True, True, "#fef3c7"),
        RoomSpec("cuisine", "Cuisine", "wet", 10.0, 14.0, 3.0, 4.5, True, True, "#fde68a"),
        RoomSpec("chambre_1", "Chambre Parentale", "bedroom", 12.0, 15.0, 3.0, 4.5, True, True, "#dbeafe"),
        RoomSpec("chambre_2", "Chambre 2", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff"),
        RoomSpec("chambre_3", "Chambre 3", "bedroom", 10.5, 13.0, 3.0, 4.0, True, False, "#e0e7ff"),
        RoomSpec("sdb", "Salle d'eau / WC", "wet", 6.0, 8.5, 2.0, 3.5, True, False, "#bae6fd"),
        RoomSpec("buanderie", "Buanderie / Cellier", "wet", 5.0, 7.5, 2.0, 3.0, False, False, "#cbd5e1"),
        RoomSpec("degagement", "Entrée / Dégagement", "circulation", 6.0, 12.0, 1.5, 6.0, True, False, "#f1f5f9"),
    ]

    adjacencies = [
        AdjacencyRule("sejour", "cuisine", min_shared_wall_m=2.0),
        AdjacencyRule("cuisine", "buanderie", min_shared_wall_m=1.0),
        AdjacencyRule("sejour", "degagement", min_shared_wall_m=1.0),
        AdjacencyRule("degagement", "chambre_1", min_shared_wall_m=1.0),
        AdjacencyRule("degagement", "chambre_2", min_shared_wall_m=1.0),
        AdjacencyRule("degagement", "chambre_3", min_shared_wall_m=1.0),
        AdjacencyRule("degagement", "sdb", min_shared_wall_m=1.0),
    ]

    kitchen_fixtures = [
        FixtureSpec("frigo", "Frigo", 0.65, 0.65, 2.00, 0.90, "#bfdbfe"),
        FixtureSpec("evier", "Évier", 1.20, 0.60, 0.90, 0.90, "#bae6fd"),
        FixtureSpec("cuisson", "Cuisson", 0.90, 0.60, 0.90, 1.00, "#fecaca"),
        FixtureSpec("plan_travail", "Plan prép.", 1.20, 0.60, 0.90, 0.80, "#fde68a"),
    ]

    result = run_full_house_pipeline(
        building_width_m=12.0,
        building_height_m=9.0,
        room_specs=specs,
        adjacencies=adjacencies,
        fixtures_by_room={"cuisine": kitchen_fixtures},
        grid_step_m=0.50,
    )

    if not result:
        print("Aucune solution trouvée.")
        return

    print(f"Maison résolue — Score CP-SAT : {result.floorplan.objective_score} | Dispersion eau : {result.floorplan.wet_cluster_span_m}m")
    for rid, detail in result.detailed_rooms.items():
        doors = [op for op in detail.room.openings if op.kind == "door"]
        wins = [op for op in detail.room.openings if op.kind == "window"]
        print(f"  - {detail.room.name:<22} ({detail.room.width:.1f}×{detail.room.height:.1f}m) : {len(doors)} porte(s), {len(wins)} fenêtre(s)")
        if detail.best_layout:
            print(f"      -> Score aménagement intérieur : {detail.best_layout.total_score}/100 ({detail.best_layout.breakdown})")
        if detail.electrical_plan:
            print(f"      -> Électricité NF C 15-100 : conforme={detail.electrical_plan.compliant}, gaines={detail.electrical_plan.estimated_cable_length_m}m")

    svg_out = get_output_dir("end_to_end", "svg") / "full_house_end_to_end.svg"
    export_full_house_svg(result, svg_out)
    print(f"\nPlan complet SVG : {svg_out.resolve()}")

    kitchen_detail = result.detailed_rooms.get("cuisine")
    if kitchen_detail and kitchen_detail.best_layout:
        dxf_out = export_layout_dxf(
            kitchen_detail.room,
            kitchen_detail.best_layout,
            get_output_dir("end_to_end", "dxf") / "kitchen_from_full_house.dxf",
            electrical_plan=kitchen_detail.electrical_plan,
        )
        print(f"Plan technique cuisine DXF (CADCraft) : {dxf_out.resolve()}")


if __name__ == "__main__":
    main()