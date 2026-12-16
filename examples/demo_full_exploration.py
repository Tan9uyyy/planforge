from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planforge.adapters.dxf_exporter import export_full_house_dxf
from planforge.adapters.html_report import export_interactive_html
from planforge.adapters.ifc_exporter import export_house_ifc
from planforge.adapters.report_exporter import (
    export_comparison_csv,
    export_report_json,
    export_summary_markdown,
)
from planforge.adapters.svg_renderer import export_house_svg
from planforge.core.project_io import load_project_json
from planforge.solver.pipeline import run_house_exploration


def main() -> None:
    parser = argparse.ArgumentParser(description="Démo complète PlanForge (exploration multi-enveloppes & exports).")
    parser.add_argument(
        "--project",
        default=str(Path(__file__).resolve().parent / "house_plain_pied_110m2.json"),
        help="Chemin du fichier projet JSON.",
    )
    parser.add_argument("--out", default="out/demo", help="Dossier de sortie.")
    parser.add_argument("--variants", type=int, default=2, help="Variantes par enveloppe.")
    parser.add_argument("--mode", default="fast", choices=["fast", "balanced", "exhaustive"])
    args = parser.parse_args()

    spec = load_project_json(args.project)
    report = run_house_exploration(
        spec,
        max_variants_per_footprint=args.variants,
        mode=args.mode,
        room_top_k=3,
    )

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_p = export_interactive_html(report, out_dir / "dashboard.html")
    export_report_json(report, out_dir / "report.json")
    export_comparison_csv(report, out_dir / "compare.csv")
    export_summary_markdown(report, out_dir / "summary.md")

    print(f"=== {report.project_name} ({len(report.variants)} variantes) ===")
    for rank, sh in enumerate(report.variants, start=1):
        cost_val = int(sh.cost_breakdown.total_eur) if sh.cost_breakdown else 0
        star = " [PARETO]" if sh.pareto_optimal else ""
        print(f"  #{rank} {sh.variant_id:<10} | {sh.footprint_label:<25} | {sh.total_score}/100 | {cost_val:,} €{star}".replace(",", " "))

    if report.variants:
        best = report.variants[0]
        svg_dir = out_dir / "svg"
        dxf_dir = out_dir / "dxf"
        ifc_dir = out_dir / "ifc"
        svg_dir.mkdir(parents=True, exist_ok=True)
        dxf_dir.mkdir(parents=True, exist_ok=True)
        ifc_dir.mkdir(parents=True, exist_ok=True)
        export_house_ifc(best, ifc_dir / "best_house.ifc")
        for fp in best.house.floors:
            export_house_svg(best, svg_dir / f"best_floor_{fp.floor_index}.svg", floor_index=fp.floor_index)
            export_full_house_dxf(best, dxf_dir / f"best_floor_{fp.floor_index}.dxf", floor_index=fp.floor_index)

    print(f"\nDashboard interactif HTML : {html_p.resolve()}")


if __name__ == "__main__":
    main()
