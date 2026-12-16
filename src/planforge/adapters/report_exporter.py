from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..solver.pipeline import ExplorationReport


def report_to_dict(report: ExplorationReport) -> dict[str, Any]:
    """Convert an ExplorationReport into a JSON-serializable summary dictionary."""
    variants_data: list[dict[str, Any]] = []
    for sh in report.variants:
        rooms_data = []
        for fp in sh.house.floors:
            for sr in fp.rooms:
                rid = sr.spec.id if sr.spec.id in sh.rooms_by_id else f"{sr.spec.id}_f{fp.floor_index}"
                layouts = sh.room_layouts.get(rid, [])
                sel = sh.selected_layout_idx.get(rid, 0)
                active_sl = layouts[sel] if layouts and 0 <= sel < len(layouts) else None
                rooms_data.append(
                    {
                        "id": rid,
                        "label": sr.spec.label,
                        "floor_index": fp.floor_index,
                        "area_m2": sr.area_m2,
                        "bounds_m": [sr.rect.x1, sr.rect.y1, sr.rect.x2, sr.rect.y2],
                        "interior_variants": len(layouts),
                        "best_interior_score": active_sl.total_score if active_sl else None,
                        "min_passage_m": active_sl.min_passage_m if active_sl else None,
                        "pmr_circle": active_sl.pmr_circle_center if active_sl else None,
                        "fixtures": [
                            {
                                "id": p.spec.id,
                                "label": p.spec.label,
                                "wall": p.wall,
                                "rotation_deg": p.rotation_deg,
                                "body_m": [p.body.x1, p.body.y1, p.body.x2, p.body.y2],
                            }
                            for p in (active_sl.placements if active_sl else [])
                        ],
                    }
                )

        variants_data.append(
            {
                "variant_id": sh.variant_id,
                "footprint_label": sh.footprint_label,
                "total_area_m2": sh.house.total_area_m2,
                "floors": len(sh.house.floors),
                "total_score": sh.total_score,
                "pareto_optimal": sh.pareto_optimal,
                "domain_scores": sh.domain_scores,
                "cost_eur": sh.cost_breakdown.total_eur if sh.cost_breakdown else None,
                "cost_per_m2_eur": sh.cost_breakdown.cost_per_m2_eur if sh.cost_breakdown else None,
                "cost_lots": sh.cost_breakdown.lot_summary() if sh.cost_breakdown else {},
                "nfc15100_compliant": sh.electrical_schedule.compliant if sh.electrical_schedule else None,
                "pmr_compliant": sh.accessibility_audit.compliant if sh.accessibility_audit else None,
                "re2020_glazing_ok": sh.bioclimatic_audit.re2020_glazing_ok if sh.bioclimatic_audit else None,
                "glazing_ratio": sh.bioclimatic_audit.glazing_ratio if sh.bioclimatic_audit else None,
                "criteria": [
                    {
                        "id": c.criterion_id,
                        "domain": c.domain,
                        "label": c.label,
                        "score": c.score,
                        "weight": c.weight,
                        "raw_value": c.raw_value,
                        "unit": c.unit,
                        "explanation": c.explanation,
                    }
                    for c in sh.criteria
                ],
                "rooms": rooms_data,
            }
        )

    return {
        "project_name": report.project_name,
        "profile": {
            "id": report.profile.id,
            "label": report.profile.label,
            "domain_weights": report.profile.domain_weights,
        },
        "pareto_ids": report.pareto_ids,
        "sensitivity": report.sensitivity,
        "metadata": report.metadata,
        "variants": variants_data,
    }


def export_report_json(report: ExplorationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report_to_dict(report), indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def export_comparison_csv(report: ExplorationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "variant_id",
        "footprint_label",
        "total_area_m2",
        "total_score",
        "pareto_optimal",
        "cost_eur",
        "cost_per_m2_eur",
        "ergonomics",
        "circulation",
        "bioclimatic",
        "technical",
        "acoustics",
        "compliance",
        "cost",
        "adaptability",
        "spatial",
        "nfc15100_compliant",
        "pmr_compliant",
        "re2020_glazing_ok",
    ]
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for sh in report.variants:
            row: dict[str, Any] = {
                "variant_id": sh.variant_id,
                "footprint_label": sh.footprint_label,
                "total_area_m2": sh.house.total_area_m2,
                "total_score": sh.total_score,
                "pareto_optimal": sh.pareto_optimal,
                "cost_eur": sh.cost_breakdown.total_eur if sh.cost_breakdown else "",
                "cost_per_m2_eur": sh.cost_breakdown.cost_per_m2_eur if sh.cost_breakdown else "",
                "nfc15100_compliant": sh.electrical_schedule.compliant if sh.electrical_schedule else "",
                "pmr_compliant": sh.accessibility_audit.compliant if sh.accessibility_audit else "",
                "re2020_glazing_ok": sh.bioclimatic_audit.re2020_glazing_ok if sh.bioclimatic_audit else "",
            }
            for dom, val in sh.domain_scores.items():
                row[dom] = val
            writer.writerow(row)
    return out


def export_summary_markdown(report: ExplorationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Rapport d'Exploration — {report.project_name}",
        "",
        f"- **Profil d'intention actif** : `{report.profile.label}` (`{report.profile.id}`)",
        f"- **Variantes évaluées** : {len(report.variants)}",
        f"- **Front de Pareto** : {', '.join(report.pareto_ids) if report.pareto_ids else '—'}",
        "",
        "## Classement comparatif des variantes",
        "",
        "| Rang | Variante | Enveloppe | Surface | Score | Budget (€) | €/m² | Ergo | Bio | Tech | Acoust. | Pareto |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]
    for rank, sh in enumerate(report.variants, start=1):
        cost_tot = f"{int(sh.cost_breakdown.total_eur):,}".replace(",", " ") if sh.cost_breakdown else "-"
        cost_m2 = int(sh.cost_breakdown.cost_per_m2_eur) if sh.cost_breakdown else "-"
        ds = sh.domain_scores
        p_badge = "★" if sh.pareto_optimal else ""
        lines.append(
            f"| {rank} | `{sh.variant_id}` | {sh.footprint_label} | {sh.house.total_area_m2:.1f} m² | "
            f"**{sh.total_score}** | {cost_tot} € | {cost_m2} | {ds.get('ergonomics', '-')} | "
            f"{ds.get('bioclimatic', '-')} | {ds.get('technical', '-')} | {ds.get('acoustics', '-')} | {p_badge} |"
        )

    if report.sensitivity:
        lines.extend(["", "## Analyse de sensibilité (Meilleure variante par profil d'intention)", ""])
        for pid, ranking in report.sensitivity.items():
            if ranking:
                top_id, top_score = ranking[0]
                lines.append(f"- **{pid}** : `{top_id}` ({top_score}/100)")

    out.write_text("\n".join(lines), encoding="utf-8")
    return out
