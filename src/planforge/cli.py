from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from typing import Any

import click

from .adapters.dxf_exporter import export_full_house_dxf, export_layout_dxf
from .adapters.html_report import export_interactive_html
from .adapters.ifc_exporter import export_house_ifc
from .adapters.report_exporter import (
    export_comparison_csv,
    export_report_json,
    export_summary_markdown,
)
from .adapters.svg_renderer import export_house_svg, export_layout_svg
from .catalog import (
    FIXTURE_CATALOG,
    PROFILE_CATALOG,
    get_fixture,
    get_profile,
    get_room_fixtures,
    list_fixtures_by_room_type,
    normalize_weights,
)
from .core.models import Opening, Room, UtilityPoint
from .core.paths import get_output_dir
from .core.project_io import load_project_json
from .rules.nfc15100 import generate_room_electrical_plan
from .scoring.criteria import evaluate_room_layout
from .solver.interior_solver import SolverMode, optimize_room
from .solver.pipeline import run_house_exploration


def _template_payload(template_name: str) -> dict[str, Any]:
    if template_name == "l_shape":
        return {
            "name": "Maison Bioclimatique en L (112 m²)",
            "profile_name": "bioclimatic_re2020",
            "target_budget_eur": 245000,
            "floors": [
                {
                    "floor_index": 0,
                    "label": "RDC",
                    "footprint": {
                        "shape": "l_shape",
                        "width_m": 13.5,
                        "height_m": 10.0,
                        "cutout_width_m": 4.5,
                        "cutout_height_m": 5.0,
                        "cutout_corner": "sw",
                    },
                    "rooms": [
                        {"id": "sejour", "label": "Séjour / Salon", "category": "living", "min_area_m2": 28.0, "max_area_m2": 40.0, "min_side_m": 4.5, "max_side_m": 8.0, "prefer_south": True, "zone": "day", "color": "#fef3c7"},
                        {"id": "cuisine", "label": "Cuisine", "category": "wet", "min_area_m2": 10.0, "max_area_m2": 15.0, "min_side_m": 3.0, "max_side_m": 4.5, "prefer_south": True, "zone": "day", "color": "#fde68a"},
                        {"id": "chambre_1", "label": "Chambre Parentale", "category": "bedroom", "min_area_m2": 13.0, "max_area_m2": 17.0, "min_side_m": 3.2, "max_side_m": 5.0, "prefer_south": True, "zone": "night", "color": "#dbeafe"},
                        {"id": "chambre_2", "label": "Chambre 2", "category": "bedroom", "min_area_m2": 10.5, "max_area_m2": 14.0, "min_side_m": 3.0, "max_side_m": 4.5, "zone": "night", "color": "#e0e7ff"},
                        {"id": "bureau", "label": "Bureau", "category": "bedroom", "min_area_m2": 9.0, "max_area_m2": 13.0, "min_side_m": 2.5, "max_side_m": 4.0, "zone": "night", "color": "#ede9fe"},
                        {"id": "sdb", "label": "Salle de bain", "category": "wet", "min_area_m2": 6.0, "max_area_m2": 9.5, "min_side_m": 2.0, "max_side_m": 3.5, "zone": "service", "color": "#bae6fd"},
                        {"id": "buanderie", "label": "Buanderie", "category": "wet", "min_area_m2": 5.0, "max_area_m2": 8.0, "min_side_m": 2.0, "max_side_m": 3.5, "requires_exterior": False, "zone": "service", "color": "#cbd5e1"},
                        {"id": "degagement", "label": "Entrée / Dégagement", "category": "circulation", "min_area_m2": 6.0, "max_area_m2": 14.0, "min_side_m": 1.5, "max_side_m": 6.0, "zone": "circulation", "color": "#f1f5f9"},
                    ],
                    "adjacencies": [
                        {"room_a": "sejour", "room_b": "cuisine", "min_shared_wall_m": 2.0, "connection_kind": "archway"},
                        {"room_a": "cuisine", "room_b": "buanderie", "min_shared_wall_m": 1.0},
                        {"room_a": "sejour", "room_b": "degagement", "min_shared_wall_m": 1.0},
                        {"room_a": "degagement", "room_b": "chambre_1", "min_shared_wall_m": 1.0},
                        {"room_a": "degagement", "room_b": "chambre_2", "min_shared_wall_m": 1.0},
                        {"room_a": "degagement", "room_b": "bureau", "min_shared_wall_m": 1.0},
                        {"room_a": "degagement", "room_b": "sdb", "min_shared_wall_m": 1.0},
                        {"room_a": "chambre_1", "room_b": "buanderie", "min_shared_wall_m": 0.0, "relation": "forbidden", "connection_kind": "none"},
                    ],
                }
            ],
        }

    if template_name == "r1_family":
        return {
            "name": "Maison Familiale R+1 (152 m²)",
            "profile_name": "family_life",
            "target_budget_eur": 310000,
            "floors": [
                {
                    "floor_index": 0,
                    "label": "RDC",
                    "footprint": {"shape": "rectangle", "width_m": 9.5, "height_m": 8.0},
                    "rooms": [
                        {"id": "sejour", "label": "Séjour / Salon", "category": "living", "min_area_m2": 28.0, "max_area_m2": 38.0, "min_side_m": 4.0, "max_side_m": 7.0, "prefer_south": True, "zone": "day", "color": "#fef3c7"},
                        {"id": "cuisine", "label": "Cuisine", "category": "wet", "min_area_m2": 10.0, "max_area_m2": 16.0, "min_side_m": 2.5, "max_side_m": 5.0, "prefer_south": True, "zone": "day", "color": "#fde68a"},
                        {"id": "escalier", "label": "Entrée / Escalier", "category": "circulation", "min_area_m2": 7.5, "max_area_m2": 14.0, "min_side_m": 2.0, "max_side_m": 5.0, "zone": "circulation", "color": "#f1f5f9"},
                        {"id": "wc_rdc", "label": "WC / Cellier", "category": "wet", "min_area_m2": 3.5, "max_area_m2": 8.0, "min_side_m": 1.5, "max_side_m": 4.0, "requires_exterior": False, "zone": "service", "color": "#cbd5e1"},
                        {"id": "bureau", "label": "Bureau / Amis", "category": "bedroom", "min_area_m2": 8.0, "max_area_m2": 14.0, "min_side_m": 2.5, "max_side_m": 4.5, "zone": "night", "color": "#dbeafe"},
                    ],
                    "adjacencies": [
                        {"room_a": "sejour", "room_b": "cuisine", "min_shared_wall_m": 1.5, "connection_kind": "archway"},
                        {"room_a": "sejour", "room_b": "escalier", "min_shared_wall_m": 1.0},
                        {"room_a": "escalier", "room_b": "wc_rdc", "min_shared_wall_m": 1.0},
                        {"room_a": "escalier", "room_b": "bureau", "min_shared_wall_m": 1.0},
                    ],
                },
                {
                    "floor_index": 1,
                    "label": "Étage 1",
                    "footprint": {"shape": "rectangle", "width_m": 9.5, "height_m": 8.0},
                    "rooms": [
                        {"id": "escalier", "label": "Palier / Escalier", "category": "circulation", "min_area_m2": 7.5, "max_area_m2": 14.0, "min_side_m": 2.0, "max_side_m": 5.0, "requires_exterior": False, "zone": "circulation", "color": "#f1f5f9"},
                        {"id": "chambre_1", "label": "Chambre Parentale", "category": "bedroom", "min_area_m2": 14.0, "max_area_m2": 22.0, "min_side_m": 3.0, "max_side_m": 5.5, "prefer_south": True, "zone": "night", "color": "#dbeafe"},
                        {"id": "chambre_2", "label": "Chambre 2", "category": "bedroom", "min_area_m2": 12.0, "max_area_m2": 18.0, "min_side_m": 3.0, "max_side_m": 5.0, "zone": "night", "color": "#e0e7ff"},
                        {"id": "chambre_3", "label": "Chambre 3", "category": "bedroom", "min_area_m2": 12.0, "max_area_m2": 18.0, "min_side_m": 3.0, "max_side_m": 5.0, "zone": "night", "color": "#e0e7ff"},
                        {"id": "sdb", "label": "Salle de bain", "category": "wet", "min_area_m2": 7.0, "max_area_m2": 14.0, "min_side_m": 2.0, "max_side_m": 4.5, "zone": "service", "color": "#bae6fd"},
                    ],
                    "adjacencies": [
                        {"room_a": "escalier", "room_b": "chambre_1", "min_shared_wall_m": 1.0},
                        {"room_a": "escalier", "room_b": "chambre_2", "min_shared_wall_m": 1.0},
                        {"room_a": "escalier", "room_b": "chambre_3", "min_shared_wall_m": 1.0},
                        {"room_a": "escalier", "room_b": "sdb", "min_shared_wall_m": 1.0},
                    ],
                },
            ],
        }

    # Default: plain_pied comparing Rectangle vs L-shape
    return {
        "name": "Maison Plain-Pied 3 Chambres (108 m²)",
        "profile_name": "balanced",
        "target_budget_eur": 235000,
        "footprints": [
            {"shape": "rectangle", "width_m": 12.0, "height_m": 9.0},
            {"shape": "l_shape", "width_m": 13.0, "height_m": 10.0, "cutout_width_m": 4.0, "cutout_height_m": 5.5, "cutout_corner": "se"},
        ],
        "floors": [
            {
                "floor_index": 0,
                "label": "RDC",
                "footprint": {"shape": "rectangle", "width_m": 12.0, "height_m": 9.0},
                "rooms": [
                    {"id": "sejour", "label": "Séjour / Salon", "category": "living", "min_area_m2": 28.0, "max_area_m2": 38.0, "min_side_m": 4.5, "max_side_m": 7.5, "prefer_south": True, "zone": "day", "color": "#fef3c7"},
                    {"id": "cuisine", "label": "Cuisine", "category": "wet", "min_area_m2": 10.0, "max_area_m2": 14.0, "min_side_m": 3.0, "max_side_m": 4.5, "prefer_south": True, "zone": "day", "color": "#fde68a"},
                    {"id": "chambre_1", "label": "Chambre Parentale", "category": "bedroom", "min_area_m2": 12.0, "max_area_m2": 16.0, "min_side_m": 3.0, "max_side_m": 4.5, "prefer_south": True, "zone": "night", "color": "#dbeafe"},
                    {"id": "chambre_2", "label": "Chambre 2", "category": "bedroom", "min_area_m2": 10.0, "max_area_m2": 14.0, "min_side_m": 3.0, "max_side_m": 4.0, "zone": "night", "color": "#e0e7ff"},
                    {"id": "chambre_3", "label": "Chambre 3", "category": "bedroom", "min_area_m2": 10.0, "max_area_m2": 14.0, "min_side_m": 3.0, "max_side_m": 4.0, "zone": "night", "color": "#e0e7ff"},
                    {"id": "sdb", "label": "Salle d'eau / WC", "category": "wet", "min_area_m2": 6.0, "max_area_m2": 9.0, "min_side_m": 2.0, "max_side_m": 3.5, "zone": "service", "color": "#bae6fd"},
                    {"id": "buanderie", "label": "Buanderie / Cellier", "category": "wet", "min_area_m2": 5.0, "max_area_m2": 8.0, "min_side_m": 2.0, "max_side_m": 3.5, "requires_exterior": False, "zone": "service", "color": "#cbd5e1"},
                    {"id": "degagement", "label": "Entrée / Dégagement", "category": "circulation", "min_area_m2": 6.0, "max_area_m2": 14.0, "min_side_m": 1.5, "max_side_m": 6.0, "zone": "circulation", "color": "#f1f5f9"},
                ],
                "adjacencies": [
                    {"room_a": "sejour", "room_b": "cuisine", "min_shared_wall_m": 2.0, "connection_kind": "archway"},
                    {"room_a": "cuisine", "room_b": "buanderie", "min_shared_wall_m": 1.0},
                    {"room_a": "sejour", "room_b": "degagement", "min_shared_wall_m": 1.0},
                    {"room_a": "degagement", "room_b": "chambre_1", "min_shared_wall_m": 1.0},
                    {"room_a": "degagement", "room_b": "chambre_2", "min_shared_wall_m": 1.0},
                    {"room_a": "degagement", "room_b": "chambre_3", "min_shared_wall_m": 1.0},
                    {"room_a": "degagement", "room_b": "sdb", "min_shared_wall_m": 1.0},
                    {"room_a": "chambre_1", "room_b": "buanderie", "min_shared_wall_m": 0.0, "relation": "forbidden", "connection_kind": "none"},
                ],
            }
        ],
    }


@click.group()
def cli() -> None:
    """PlanForge — Moteur génératif et multi-critères de conception de plans de maison."""


@cli.command("init")
@click.argument("output_json", type=click.Path())
@click.option(
    "--template",
    type=click.Choice(["plain_pied", "l_shape", "r1_family"]),
    default="plain_pied",
    show_default=True,
    help="Modèle de projet de départ.",
)
def cmd_init(output_json: str, template: str) -> None:
    """Génère un fichier de configuration projet JSON prêt à personnaliser."""
    out = Path(output_json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(_template_payload(template), indent=2, ensure_ascii=False), encoding="utf-8")
    click.echo(f"Projet initialisé ({template}) : {out.resolve()}")


@cli.command("catalog")
@click.option("--room-type", default="all", show_default=True, help="Filtrer par type de pièce (kitchen, living, bedroom, bathroom, office, utility, garage, all).")
@click.option("--profiles", is_flag=True, help="Afficher également les profils de pondération.")
def cmd_catalog(room_type: str, profiles: bool) -> None:
    """Liste les équipements disponibles et les profils d'intention."""
    items = list_fixtures_by_room_type(room_type)
    click.echo(f"=== Catalogue d'équipements ({len(items)} / {len(FIXTURE_CATALOG)}) ===")
    for f in items:
        click.echo(f"  - {f.id:<22} | {f.label:<22} | {f.width:.2f}×{f.depth:.2f}m | mode={f.placement_mode:<12} | {int(f.cost_eur)} €")
    if profiles:
        click.echo("\n=== Profils d'intention disponibles ===")
        for pid, p in PROFILE_CATALOG.items():
            click.echo(f"  - {pid:<22} : {p.label} — {p.description}")


@cli.command("solve")
@click.argument("project_json", type=click.Path(exists=True))
@click.option("--profile", default=None, help="Profil d'intention (remplace celui du JSON).")
@click.option("--variants", default=4, show_default=True, help="Nombre de variantes topologiques par enveloppe.")
@click.option("--mode", type=click.Choice(["fast", "balanced", "exhaustive"]), default="balanced", show_default=True)
@click.option("--no-door-opt", is_flag=True, default=False, help="Désactive la boucle d'ajustement fin des portes.")
@click.option("--output", default=None, help="Dossier de sortie (par défaut out/<nom_projet>/).")
def cmd_solve(project_json: str, profile: str | None, variants: int, mode: SolverMode, no_door_opt: bool, output: str | None) -> None:
    """Explore les combinaisons d'un projet complet et génère HTML, SVG, DXF, IFC4, JSON, CSV et Markdown."""
    spec = load_project_json(project_json)
    prof = get_profile(profile) if profile else None
    report = run_house_exploration(
        spec,
        profile=prof,
        max_variants_per_footprint=variants,
        mode=mode,
        optimize_doors=not no_door_opt,
        progress_cb=lambda msg: click.echo(msg),
    )
    out_dir = Path(output) if output else get_output_dir(Path(project_json).stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_dir = out_dir / "svg"
    dxf_dir = out_dir / "dxf"
    ifc_dir = out_dir / "ifc"
    svg_dir.mkdir(parents=True, exist_ok=True)
    dxf_dir.mkdir(parents=True, exist_ok=True)
    ifc_dir.mkdir(parents=True, exist_ok=True)

    if not report.variants:
        click.echo("Aucune configuration faisable trouvée. Assouplissez les surfaces ou adjacences.", err=True)
        raise SystemExit(1)

    click.echo(f"[4/4] Export HTML, SVG, DXF, IFC4 et rapports vers {out_dir}...")
    export_interactive_html(report, out_dir / "dashboard.html")
    export_report_json(report, out_dir / "report.json")
    export_comparison_csv(report, out_dir / "compare.csv")
    export_summary_markdown(report, out_dir / "summary.md")

    best = report.variants[0]
    export_house_ifc(best, ifc_dir / "best_house.ifc")
    for fp in best.house.floors:
        export_house_svg(best, svg_dir / f"best_floor_{fp.floor_index}.svg", floor_index=fp.floor_index)
        export_full_house_dxf(best, dxf_dir / f"best_floor_{fp.floor_index}.dxf", floor_index=fp.floor_index)

    click.echo(f"Exploration terminée : {len(report.variants)} variante(s) | Front de Pareto : {report.pareto_ids}")
    for rank, sh in enumerate(report.variants[:5], start=1):
        cost_val = int(sh.cost_breakdown.total_eur) if sh.cost_breakdown else 0
        click.echo(f"  #{rank} {sh.variant_id:<10} ({sh.footprint_label}) -> {sh.total_score}/100 | {cost_val:,} €".replace(",", " "))
    click.echo(f"Dashboard interactif : {(out_dir / 'dashboard.html').resolve()}")


@cli.command("room")
@click.argument("room_json", type=click.Path(exists=True))
@click.option("--step", default=0.15, show_default=True, help="Pas d'exploration (m).")
@click.option("--mode", type=click.Choice(["fast", "balanced", "exhaustive"]), default="balanced", show_default=True)
@click.option("--output", default=None, help="Dossier de sortie (par défaut out/room_<nom>/).")
def cmd_room(room_json: str, step: float, mode: SolverMode, output: str | None) -> None:
    """Optimise l'agencement et l'espacement fin d'une seule pièce définie en JSON."""
    raw = json.loads(Path(room_json).read_text(encoding="utf-8"))
    openings = [Opening(**op) for op in raw.get("openings", [])]
    utilities = [UtilityPoint(**u) for u in raw.get("utilities", [])]
    rm = Room(
        name=raw.get("name", "Pièce"),
        width=float(raw["width"]),
        height=float(raw["height"]),
        openings=openings,
        utilities=utilities,
        room_type=raw.get("room_type", "kitchen"),
        id=raw.get("id", "room"),
    )
    fix_entries = raw.get("fixtures")
    if fix_entries:
        fixtures = [get_fixture(fid) if isinstance(fid, str) else get_fixture(fid["id"], fid) for fid in fix_entries]
    else:
        fixtures = get_room_fixtures(rm.room_type, tier="standard")

    layouts = optimize_room(rm, fixtures, mode=mode, step_m=step, top_k=5, score_fn=evaluate_room_layout)
    if not layouts:
        click.echo("Aucun agencement valide trouvé pour cette pièce.", err=True)
        raise SystemExit(1)

    out_dir = Path(output) if output else get_output_dir(f"room_{Path(room_json).stem}")
    svg_dir = out_dir / "svg"
    dxf_dir = out_dir / "dxf"
    svg_dir.mkdir(parents=True, exist_ok=True)
    dxf_dir.mkdir(parents=True, exist_ok=True)
    best = layouts[0]
    elec = generate_room_electrical_plan(rm, best.placements)
    export_layout_svg(rm, best, svg_dir / "room_best.svg")
    export_layout_dxf(rm, best, dxf_dir / "room_best.dxf", electrical_plan=elec)

    click.echo(f"Pièce '{rm.name}' optimisée — {len(layouts)} meilleure(s) combinaison(s) retenue(s) :")
    for i, sl in enumerate(layouts, start=1):
        click.echo(f"  #{i} Score={sl.total_score}/100 | Passage min={sl.min_passage_m}m | PMR={sl.pmr_circle_center is not None}")
    click.echo(f"Plans générés dans : {out_dir.resolve()}")


@cli.command("compare")
@click.argument("report_json", type=click.Path(exists=True))
@click.option("--profile", default="bioclimatic_re2020", show_default=True, help="Nouveau profil à appliquer.")
def cmd_compare(report_json: str, profile: str) -> None:
    """Recalcule instantanément le classement d'un report.json sous un autre profil d'intention."""
    data = json.loads(Path(report_json).read_text(encoding="utf-8"))
    prof = get_profile(profile)
    weights = normalize_weights(prof.domain_weights)

    scored: list[tuple[float, dict[str, Any]]] = []
    for v in data.get("variants", []):
        ds = v.get("domain_scores", {})
        tot = round(sum(float(ds.get(d, 0.0)) * w for d, w in weights.items()), 1)
        scored.append((tot, v))
    scored.sort(key=lambda item: item[0], reverse=True)

    click.echo(f"Re-classement de '{data.get('project_name')}' sous le profil '{prof.label}' :")
    for rank, (tot, v) in enumerate(scored, start=1):
        click.echo(f"  #{rank} {v['variant_id']:<10} ({v['footprint_label']}) -> {tot}/100 (coût: {v.get('cost_eur')} €)")


@cli.command("serve")
@click.argument("directory", type=click.Path(exists=True))
@click.option("--port", default=8765, show_default=True, help="Port HTTP local.")
def cmd_serve(directory: str, port: int) -> None:
    """Démarre un serveur HTTP local pour consulter dashboard.html dans un navigateur."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(Path(directory).resolve()))
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    click.echo(f"Serveur PlanForge démarré sur http://127.0.0.1:{port}/dashboard.html (Ctrl+C pour quitter)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
