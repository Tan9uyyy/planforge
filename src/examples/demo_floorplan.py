from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.core.paths import get_output_dir
from planforge.solver.floorplan_cpsat import (
    AdjacencyRule,
    RoomSpec,
    export_floorplan_svg,
    solve_floorplan_cpsat,
)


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

    plans = solve_floorplan_cpsat(
        building_width_m=12.0,
        building_height_m=9.0,
        room_specs=specs,
        adjacencies=adjacencies,
        grid_step_m=0.50,
    )

    if not plans:
        print("Aucune configuration trouvée : assouplir les bornes de surface ou d'adjacence.")
        return

    best = plans[0]
    print(f"Plan optimal trouvé (score={best.objective_score}, dispersion eau={best.wet_cluster_span_m}m) :")
    for r in best.rooms:
        print(f"  - {r.spec.label:<22} : {r.area_m2:>5.1f} m² | x=[{r.rect.x1:.1f}, {r.rect.x2:.1f}], y=[{r.rect.y1:.1f}, {r.rect.y2:.1f}]")

    out_svg = get_output_dir("floorplan", "svg") / "full_floorplan_cpsat.svg"
    export_floorplan_svg(best, out_svg)
    print(f"\nPlan d'ensemble généré : {out_svg.resolve()}")


if __name__ == "__main__":
    main()