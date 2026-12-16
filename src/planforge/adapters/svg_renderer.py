from __future__ import annotations
from pathlib import Path
from ..core.models import Room, ScoredLayout


def export_layout_svg(room: Room, layout: ScoredLayout, output_path: str | Path, scale: int = 130) -> None:
    margin = 50
    svg_w = int(room.width * scale + 2 * margin)
    svg_h = int(room.height * scale + 2 * margin + 40)

    def px(val: float) -> float:
        return margin + val * scale

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="{margin}" y="28" font-family="sans-serif" font-size="16" font-weight="bold" fill="#0f172a">'
        f'{room.name} — Score : {layout.total_score}/100</text>',
        f'<text x="{margin}" y="46" font-family="sans-serif" font-size="11" fill="#475569">'
        f'Triangle: {layout.breakdown["triangle_activite"]} | Plomberie: {layout.breakdown["reseau_plomberie"]} '
        f'| Lumière: {layout.breakdown["lumiere_naturelle"]} | Ergo: {layout.breakdown["ergonomie_prep"]}</text>',
        f'<rect x="{px(0)}" y="{px(0)}" width="{room.width * scale}" height="{room.height * scale}" '
        f'fill="#ffffff" stroke="#0f172a" stroke-width="4"/>',
    ]

    # Calque 1 : Équipements et zones de dégagement
    for p in layout.placements:
        b = p.body
        c = p.clearance_zone
        lines.append(
            f'<rect x="{px(c.x1)}" y="{px(c.y1)}" width="{c.width * scale}" height="{c.height * scale}" '
            f'fill="#94a3b8" fill-opacity="0.12" stroke="#94a3b8" stroke-dasharray="4,3"/>'
        )
        lines.append(
            f'<rect x="{px(b.x1)}" y="{px(b.y1)}" width="{b.width * scale}" height="{b.height * scale}" '
            f'fill="{p.spec.color}" stroke="#1e293b" stroke-width="1.5"/>'
        )
        cx, cy = b.center
        lines.append(
            f'<text x="{px(cx)}" y="{px(cy)}" font-family="sans-serif" font-size="11" font-weight="bold" '
            f'text-anchor="middle" dominant-baseline="middle" fill="#0f172a">{p.spec.label}</text>'
        )

    # Calque 2 : Ouvrants (Portes & Fenêtres)
    for op in room.openings:
        if op.kind == "window" and op.wall == "north":
            lines.append(
                f'<rect x="{px(op.offset)}" y="{px(0) - 4}" width="{op.width * scale}" height="8" '
                f'fill="#38bdf8" stroke="#0284c7" stroke-width="1.5"/>'
            )
        elif op.kind == "door" and op.wall == "south":
            d_box = op.clearance_rect(room.width, room.height)
            if d_box:
                lines.append(
                    f'<rect x="{px(d_box.x1)}" y="{px(d_box.y1)}" width="{d_box.width * scale}" height="{d_box.height * scale}" '
                    f'fill="none" stroke="#f59e0b" stroke-dasharray="3,3"/>'
                )
                lines.append(
                    f'<line x1="{px(op.offset)}" y1="{px(room.height)}" x2="{px(op.offset + op.width)}" y2="{px(room.height)}" '
                    f'stroke="#ffffff" stroke-width="5"/>'
                )

    # Calque 3 : Plomberie (Gaine technique -> Évier)
    by_id = {p.spec.id: p for p in layout.placements}
    for u in room.utilities:
        lines.append(f'<circle cx="{px(u.x)}" cy="{px(u.y)}" r="7" fill="#2563eb"/>')
        if u.kind == "water_riser" and "evier" in by_id:
            sx, sy = by_id["evier"].body.center
            lines.append(
                f'<polyline points="{px(u.x)},{px(u.y)} {px(u.x)},{px(sy)} {px(sx)},{px(sy)}" '
                f'fill="none" stroke="#2563eb" stroke-width="2.5" stroke-dasharray="6,4"/>'
            )

    # Calque 4 : Triangle d'activité
    tri = [by_id["evier"].body.center, by_id["cuisson"].body.center, by_id["frigo"].body.center]
    pts = " ".join(f"{px(x)},{px(y)}" for x, y in tri)
    lines.append(f'<polygon points="{pts}" fill="none" stroke="#10b981" stroke-width="2" stroke-dasharray="5,5"/>')

    lines.append("</svg>")
    Path(output_path).write_text("\n".join(lines), encoding="utf-8")