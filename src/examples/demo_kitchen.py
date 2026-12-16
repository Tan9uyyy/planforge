from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.svg_renderer import export_layout_svg
from planforge.core.models import FixtureSpec, Opening, Room, UtilityPoint
from planforge.core.paths import get_output_dir
from planforge.solver.generator import generate_valid_layouts
from planforge.solver.scorer import score_kitchen_layout
from planforge.rules.nfc15100 import generate_kitchen_electrical_plan
from planforge.adapters.dxf_exporter import export_layout_dxf

def main() -> None:
    kitchen = Room(
        name="Cuisine (3.60m x 3.00m)",
        width=3.60,
        height=3.00,
        openings=[
            Opening(kind="window", wall="north", offset=1.20, width=1.20, sill_height=1.00),
            Opening(kind="door", wall="south", offset=0.30, width=0.90),
        ],
        utilities=[
            UtilityPoint(kind="water_riser", x=0.15, y=0.15),  # Gaine technique Nord-Ouest
        ],
    )

    fixtures = [
        FixtureSpec("frigo", "Frigo", width=0.65, depth=0.65, height=2.00, clearance=0.90, color="#bfdbfe"),
        FixtureSpec("evier", "Évier", width=1.20, depth=0.60, height=0.90, clearance=0.90, color="#bae6fd"),
        FixtureSpec("cuisson", "Cuisson", width=0.90, depth=0.60, height=0.90, clearance=1.00, color="#fecaca"),
        FixtureSpec("plan_travail", "Plan prép.", width=1.20, depth=0.60, height=0.90, clearance=0.80, color="#fde68a"),
    ]

    valid = generate_valid_layouts(kitchen, fixtures, step=0.30, max_layouts=1000)
    scored = sorted(
        (score_kitchen_layout(kitchen, layout) for layout in valid),
        key=lambda s: s.total_score,
        reverse=True,
    )

    print(f"Configurations valides trouvées : {len(scored)}")
    for rank, item in enumerate(scored[:3], start=1):
        pos_str = ", ".join(f"{p.spec.id}@{p.wall}({p.offset:.2f}m)" for p in item.placements)
        print(f"#{rank} [{item.total_score}/100] {item.breakdown} -> {pos_str}")

    if scored:
        out_file = get_output_dir("kitchen", "svg") / "top_kitchen_layout.svg"
        export_layout_svg(kitchen, scored[0], out_file)
        print(f"\nPlan optimal généré : {out_file.resolve()}")

    elec_plan = generate_kitchen_electrical_plan(kitchen, scored[0].placements)
    print(f"Conforme NF C 15-100 : {elec_plan.compliant} | Longueur gaine estimée : {elec_plan.estimated_cable_length_m} m")
    dxf_file = get_output_dir("kitchen", "dxf") / "top_kitchen_layout.dxf"
    export_layout_dxf(kitchen, scored[0], dxf_file, electrical_plan=elec_plan)
    print(f"Plan CAO DXF généré : {dxf_file.resolve()}")

if __name__ == "__main__":
    main()