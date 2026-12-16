from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.models import Opening, PlacedFixture, Room, ScoredLayout

if TYPE_CHECKING:
    from ..scoring.engine import ScoredHouse


def _draw_opening_svg(
    op: Opening,
    ox: float,
    oy: float,
    room_w: float,
    room_h: float,
    px: Callable[[float], float],
    scale: int,
) -> list[str]:
    lines: list[str] = []

    if op.is_window_like:
        stroke = "#0284c7" if op.kind == "window" else "#0ea5e9"
        fill = "#bae6fd" if op.kind == "bay_window" else "#38bdf8"
        if op.wall in ("north", "south"):
            wy = oy if op.wall == "north" else oy + room_h
            lines.append(
                f'<rect x="{px(ox + op.offset)}" y="{px(wy) - 4}" width="{op.width * scale}" height="8" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            )
        else:
            wx = ox if op.wall == "west" else ox + room_w
            lines.append(
                f'<rect x="{px(wx) - 4}" y="{px(oy + op.offset)}" width="8" height="{op.width * scale}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            )
        return lines

    if op.kind == "archway":
        if op.wall in ("north", "south"):
            wy = oy if op.wall == "north" else oy + room_h
            lines.append(
                f'<line x1="{px(ox + op.offset)}" y1="{px(wy)}" x2="{px(ox + op.offset + op.width)}" y2="{px(wy)}" '
                f'stroke="#ffffff" stroke-width="5"/>'
            )
            lines.append(
                f'<line x1="{px(ox + op.offset)}" y1="{px(wy)}" x2="{px(ox + op.offset + op.width)}" y2="{px(wy)}" '
                f'stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="4,4"/>'
            )
        else:
            wx = ox if op.wall == "west" else ox + room_w
            lines.append(
                f'<line x1="{px(wx)}" y1="{px(oy + op.offset)}" x2="{px(wx)}" y2="{px(oy + op.offset + op.width)}" '
                f'stroke="#ffffff" stroke-width="5"/>'
            )
            lines.append(
                f'<line x1="{px(wx)}" y1="{px(oy + op.offset)}" x2="{px(wx)}" y2="{px(oy + op.offset + op.width)}" '
                f'stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="4,4"/>'
            )
        return lines

    if op.kind == "garage_door":
        if op.wall in ("north", "south"):
            wy = oy if op.wall == "north" else oy + room_h
            lines.append(
                f'<rect x="{px(ox + op.offset)}" y="{px(wy) - 3}" width="{op.width * scale}" height="6" '
                f'fill="#fbbf24" stroke="#b45309" stroke-width="1.5"/>'
            )
        else:
            wx = ox if op.wall == "west" else ox + room_w
            lines.append(
                f'<rect x="{px(wx) - 3}" y="{px(oy + op.offset)}" width="6" height="{op.width * scale}" '
                f'fill="#fbbf24" stroke="#b45309" stroke-width="1.5"/>'
            )
        return lines

    # Standard / sliding doors + interior swing arc
    r_px = op.width * scale
    if op.wall in ("north", "south"):
        wy = oy if op.wall == "north" else oy + room_h
        x0 = px(ox + op.offset)
        x1 = px(ox + op.offset + op.width)
        y0 = px(wy)
        lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y0}" stroke="#ffffff" stroke-width="5"/>')
        if op.kind == "sliding_door":
            lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y0}" stroke="#f59e0b" stroke-width="2.5"/>')
        elif op.swing in ("inward_left", "inward_right"):
            if op.wall == "north":
                lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0 + r_px}" stroke="#d97706" stroke-width="1.5"/>')
                lines.append(f'<path d="M {x0} {y0 + r_px} A {r_px} {r_px} 0 0 0 {x1} {y0}" fill="none" stroke="#f59e0b" stroke-width="1" stroke-dasharray="3,3"/>')
            else:
                lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0 - r_px}" stroke="#d97706" stroke-width="1.5"/>')
                lines.append(f'<path d="M {x0} {y0 - r_px} A {r_px} {r_px} 0 0 1 {x1} {y0}" fill="none" stroke="#f59e0b" stroke-width="1" stroke-dasharray="3,3"/>')
    else:
        wx = ox if op.wall == "west" else ox + room_w
        y0 = px(oy + op.offset)
        y1 = px(oy + op.offset + op.width)
        x0 = px(wx)
        lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#ffffff" stroke-width="5"/>')
        if op.kind == "sliding_door":
            lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#f59e0b" stroke-width="2.5"/>')
        elif op.swing in ("inward_left", "inward_right"):
            if op.wall == "west":
                lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0 + r_px}" y2="{y0}" stroke="#d97706" stroke-width="1.5"/>')
                lines.append(f'<path d="M {x0 + r_px} {y0} A {r_px} {r_px} 0 0 1 {x0} {y1}" fill="none" stroke="#f59e0b" stroke-width="1" stroke-dasharray="3,3"/>')
            else:
                lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0 - r_px}" y2="{y0}" stroke="#d97706" stroke-width="1.5"/>')
                lines.append(f'<path d="M {x0 - r_px} {y0} A {r_px} {r_px} 0 0 0 {x0} {y1}" fill="none" stroke="#f59e0b" stroke-width="1" stroke-dasharray="3,3"/>')

    return lines


def _draw_fixture_symbol(
    pf: PlacedFixture,
    ox: float,
    oy: float,
    px: Callable[[float], float],
    scale: int,
) -> list[str]:
    b = pf.body
    x1, y1 = px(ox + b.x1), px(oy + b.y1)
    w, h = b.width * scale, b.height * scale
    cx, cy = x1 + w / 2.0, y1 + h / 2.0
    cat = pf.spec.category
    lines: list[str] = [
        f'<rect x="{x1}" y="{y1}" width="{w}" height="{h}" rx="2" fill="{pf.spec.color}" stroke="#1e293b" stroke-width="1.3"/>'
    ]

    # Architectural micro-details by fixture category
    if cat == "kitchen_hot":
        for dx in (-0.22 * w, 0.22 * w):
            for dy in (-0.22 * h, 0.22 * h):
                r = max(2.5, min(w, h) * 0.14)
                lines.append(f'<circle cx="{cx + dx}" cy="{cy + dy}" r="{r}" fill="none" stroke="#7f1d1d" stroke-width="1.2"/>')
    elif cat in ("kitchen_wet", "bath_sink"):
        pad = min(w, h) * 0.16
        lines.append(f'<rect x="{x1 + pad}" y="{y1 + pad}" width="{max(4, w - 2 * pad)}" height="{max(4, h - 2 * pad)}" rx="3" fill="#f0f9ff" stroke="#0369a1" stroke-width="1"/>')
        lines.append(f'<circle cx="{cx}" cy="{cy}" r="2.5" fill="#0369a1"/>')
    elif cat == "bath_shower":
        lines.append(f'<line x1="{x1}" y1="{y1}" x2="{x1 + w}" y2="{y1 + h}" stroke="#0284c7" stroke-width="0.9" stroke-opacity="0.6"/>')
        lines.append(f'<line x1="{x1 + w}" y1="{y1}" x2="{x1}" y2="{y1 + h}" stroke="#0284c7" stroke-width="0.9" stroke-opacity="0.6"/>')
        lines.append(f'<circle cx="{cx}" cy="{cy}" r="3.5" fill="#0284c7"/>')
    elif cat == "bath_tub":
        pad = min(w, h) * 0.12
        lines.append(f'<rect x="{x1 + pad}" y="{y1 + pad}" width="{max(6, w - 2 * pad)}" height="{max(6, h - 2 * pad)}" rx="{min(w, h) * 0.35}" fill="#f0f9ff" stroke="#0284c7" stroke-width="1.1"/>')
    elif cat == "wc":
        lines.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{max(4, w * 0.30)}" ry="{max(4, h * 0.30)}" fill="#ffffff" stroke="#475569" stroke-width="1"/>')
    elif cat == "bedroom_bed":
        if w >= h:
            pw = max(6, w * 0.18)
            ph = max(6, h * 0.32)
            lines.append(f'<rect x="{x1 + 3}" y="{y1 + 4}" width="{pw}" height="{ph}" rx="2" fill="#ffffff" stroke="#64748b" stroke-width="0.9"/>')
            if h > 1.2 * scale:
                lines.append(f'<rect x="{x1 + 3}" y="{y1 + h - ph - 4}" width="{pw}" height="{ph}" rx="2" fill="#ffffff" stroke="#64748b" stroke-width="0.9"/>')
        else:
            pw = max(6, w * 0.35)
            ph = max(6, h * 0.16)
            lines.append(f'<rect x="{x1 + 4}" y="{y1 + 3}" width="{pw}" height="{ph}" rx="2" fill="#ffffff" stroke="#64748b" stroke-width="0.9"/>')
            if w > 1.2 * scale:
                lines.append(f'<rect x="{x1 + w - pw - 4}" y="{y1 + 3}" width="{pw}" height="{ph}" rx="2" fill="#ffffff" stroke="#64748b" stroke-width="0.9"/>')
    elif cat == "living_seating":
        pad = min(w, h) * 0.16
        lines.append(f'<rect x="{x1 + pad}" y="{y1 + pad}" width="{max(6, w - 2 * pad)}" height="{max(6, h - 2 * pad)}" rx="3" fill="none" stroke="#4c1d95" stroke-width="1" stroke-opacity="0.55"/>')
    elif cat == "stair":
        steps = max(5, int(max(w, h) / (0.24 * scale)))
        if h >= w:
            step_h = h / steps
            for k in range(1, steps):
                lines.append(f'<line x1="{x1}" y1="{y1 + k * step_h}" x2="{x1 + w}" y2="{y1 + k * step_h}" stroke="#334155" stroke-width="1"/>')
            lines.append(f'<line x1="{cx}" y1="{y1 + h - 6}" x2="{cx}" y2="{y1 + 6}" stroke="#0f172a" stroke-width="1.5"/>')
        else:
            step_w = w / steps
            for k in range(1, steps):
                lines.append(f'<line x1="{x1 + k * step_w}" y1="{y1}" x2="{x1 + k * step_w}" y2="{y1 + h}" stroke="#334155" stroke-width="1"/>')
            lines.append(f'<line x1="{x1 + 6}" y1="{cy}" x2="{x1 + w - 6}" y2="{cy}" stroke="#0f172a" stroke-width="1.5"/>')
    elif cat == "garage_vehicle":
        lines.append(f'<rect x="{x1 + w * 0.12}" y="{y1 + h * 0.20}" width="{w * 0.76}" height="{h * 0.58}" rx="4" fill="#e2e8f0" stroke="#475569" stroke-width="1"/>')

    font_sz = 8.5 if min(w, h) >= 32 else 7.0
    lines.append(
        f'<text x="{cx}" y="{cy}" font-family="sans-serif" font-size="{font_sz}" '
        f'font-weight="bold" text-anchor="middle" dominant-baseline="middle" fill="#0f172a">{pf.spec.label}</text>'
    )
    return lines


def export_layout_svg(room: Room, layout: ScoredLayout, output_path: str | Path, scale: int = 130) -> None:
    """Export a single room layout as a layered architectural SVG."""
    margin = 50
    svg_w = int(room.width * scale + 2 * margin)
    svg_h = int(room.height * scale + 2 * margin + 40)

    def px(val: float) -> float:
        return margin + val * scale

    bd = layout.breakdown
    summary = " | ".join(f"{k}: {v}" for k, v in list(bd.items())[:4])
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="{margin}" y="28" font-family="sans-serif" font-size="16" font-weight="bold" fill="#0f172a">'
        f'{room.name} — Score : {layout.total_score}/100</text>',
        f'<text x="{margin}" y="46" font-family="sans-serif" font-size="11" fill="#475569">{summary}</text>',
        f'<rect x="{px(0)}" y="{px(0)}" width="{room.width * scale}" height="{room.height * scale}" '
        f'fill="#ffffff" stroke="#0f172a" stroke-width="4"/>',
    ]

    lines.append('<g class="layer-clearances">')
    for p_fix in layout.placements:
        for c in p_fix.all_clearances():
            lines.append(
                f'<rect x="{px(c.x1)}" y="{px(c.y1)}" width="{c.width * scale}" height="{c.height * scale}" '
                f'fill="#94a3b8" fill-opacity="0.12" stroke="#94a3b8" stroke-dasharray="4,3"/>'
            )
    lines.append("</g>")

    lines.append('<g class="layer-fixtures">')
    for p_fix in layout.placements:
        lines.extend(_draw_fixture_symbol(p_fix, 0.0, 0.0, px, scale))
    lines.append("</g>")

    lines.append('<g class="layer-openings">')
    for op in room.openings:
        lines.extend(_draw_opening_svg(op, 0.0, 0.0, room.width, room.height, px, scale))
    lines.append("</g>")

    by_id = {p.spec.id: p for p in layout.placements}
    lines.append('<g class="layer-plumbing">')
    for u in room.utilities:
        lines.append(f'<circle cx="{px(u.x)}" cy="{px(u.y)}" r="7" fill="#2563eb"/>')
        if u.kind in ("water_riser", "drain_stack"):
            sink = by_id.get("evier") or by_id.get("evier_double") or by_id.get("vasque_simple")
            if sink:
                sx, sy = sink.body.center
                lines.append(
                    f'<polyline points="{px(u.x)},{px(u.y)} {px(u.x)},{px(sy)} {px(sx)},{px(sy)}" '
                    f'fill="none" stroke="#2563eb" stroke-width="2.2" stroke-dasharray="6,4"/>'
                )
    lines.append("</g>")

    if {"evier", "cuisson", "frigo"}.issubset(by_id.keys()):
        tri = [by_id["evier"].body.center, by_id["cuisson"].body.center, by_id["frigo"].body.center]
        pts = " ".join(f"{px(x)},{px(y)}" for x, y in tri)
        lines.append(f'<polygon points="{pts}" fill="none" stroke="#10b981" stroke-width="2" stroke-dasharray="5,5"/>')

    lines.append("</svg>")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")


def render_floor_svg_string(
    scored_house: ScoredHouse,
    floor_index: int = 0,
    scale: int = 75,
    embed_all_room_variants: bool = True,
) -> str:
    """Render a complete floor of a ScoredHouse with multi-layer <g> groups and architectural symbols."""
    floors = scored_house.house.floors
    fp = next((f for f in floors if f.floor_index == floor_index), floors[0])

    margin = 60
    svg_w = int(fp.width_m * scale + 2 * margin)
    svg_h = int(fp.height_m * scale + 2 * margin + 55)

    def px(val: float) -> float:
        return margin + val * scale

    cost_txt = (
        f" | Budget: {int(scored_house.cost_breakdown.total_eur):,} €".replace(",", " ")
        if scored_house.cost_breakdown
        else ""
    )

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 {svg_w} {svg_h}" data-variant="{scored_house.variant_id}" data-floor="{fp.floor_index}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="{margin}" y="26" font-family="sans-serif" font-size="15" font-weight="bold" fill="#0f172a">'
        f'PlanForge — {scored_house.footprint_label} (Étage {fp.floor_index}) — Score {scored_house.total_score}/100{cost_txt}</text>',
        f'<text x="{margin}" y="44" font-family="sans-serif" font-size="10.5" fill="#475569">'
        f'Variante {scored_house.variant_id} | Nord ↑ / Sud ↓ | Échelle 1px = {round(1.0 / scale, 4)}m</text>',
    ]

    # Footprint voids (L/U/T patios)
    lines.append('<g class="layer-voids">')
    for vr in fp.footprint_voids:
        lines.append(
            f'<rect x="{px(vr.x1)}" y="{px(vr.y1)}" width="{vr.width * scale}" height="{vr.height * scale}" '
            f'fill="#e2e8f0" fill-opacity="0.45" stroke="#94a3b8" stroke-dasharray="6,4"/>'
        )
        vcx, vcy = vr.center
        lines.append(
            f'<text x="{px(vcx)}" y="{px(vcy)}" font-family="sans-serif" font-size="11" text-anchor="middle" fill="#64748b">Terrasse / Patio</text>'
        )
    lines.append("</g>")

    # Layer 1: Rooms (seamlessly mask shared divider lines between composite L/T corridor segments)
    lines.append('<g class="layer-rooms">')
    for sr in fp.rooms:
        b = sr.rect
        lines.append(
            f'<rect x="{px(b.x1)}" y="{px(b.y1)}" width="{b.width * scale}" height="{b.height * scale}" '
            f'fill="{sr.spec.color}" stroke="#1e293b" stroke-width="2.2" class="room-box" data-room-id="{sr.spec.id}"/>'
        )

    # Erase interior boundary line between connected composite corridor segments
    comp_groups = getattr(fp, "composite_groups", {}) or {}
    sr_map = {sr.spec.id: sr for sr in fp.rooms}
    for seg_ids in comp_groups.values():
        if len(seg_ids) < 2:
            continue
        root_sr = sr_map.get(seg_ids[0])
        if not root_sr:
            continue
        for branch_id in seg_ids[1:]:
            br_sr = sr_map.get(branch_id)
            if not br_sr:
                continue
            a, b = root_sr.rect, br_sr.rect
            if abs(a.x2 - b.x1) <= 1e-4 or abs(a.x1 - b.x2) <= 1e-4:
                x_s = a.x2 if abs(a.x2 - b.x1) <= 1e-4 else a.x1
                y1, y2 = max(a.y1, b.y1), min(a.y2, b.y2)
                if y2 > y1 + 0.1:
                    lines.append(
                        f'<line x1="{px(x_s)}" y1="{px(y1) + 2}" x2="{px(x_s)}" y2="{px(y2) - 2}" '
                        f'stroke="{root_sr.spec.color}" stroke-width="3.2"/>'
                    )
            elif abs(a.y2 - b.y1) <= 1e-4 or abs(a.y1 - b.y2) <= 1e-4:
                y_s = a.y2 if abs(a.y2 - b.y1) <= 1e-4 else a.y1
                x1, x2 = max(a.x1, b.x1), min(a.x2, b.x2)
                if x2 > x1 + 0.1:
                    lines.append(
                        f'<line x1="{px(x1) + 2}" y1="{px(y_s)}" x2="{px(x2) - 2}" y2="{px(y_s)}" '
                        f'stroke="{root_sr.spec.color}" stroke-width="3.2"/>'
                    )
    lines.append("</g>")

    # Map SolvedRoom -> matching Room key in scored_house.rooms_by_id
    def _room_key_for(sr_id: str) -> str:
        f_key = f"{sr_id}_f{fp.floor_index}"
        if f_key in scored_house.rooms_by_id:
            return f_key
        return sr_id

    # Layer 2 & 3: Clearances + Fixtures (supporting multiple interior variants per room)
    lines.append('<g class="layer-clearances">')
    for sr in fp.rooms:
        rid = _room_key_for(sr.spec.id)
        layouts = scored_house.room_layouts.get(rid, [])
        sel = scored_house.selected_layout_idx.get(rid, 0)
        ox, oy = sr.rect.x1, sr.rect.y1
        iter_layouts = enumerate(layouts) if embed_all_room_variants else ([(sel, layouts[sel])] if layouts else [])
        for l_idx, sl in iter_layouts:
            disp = "inline" if l_idx == sel else "none"
            lines.append(f'<g class="room-clearance-opt" data-room-id="{rid}" data-layout-idx="{l_idx}" style="display:{disp}">')
            for pf in sl.placements:
                for c in pf.all_clearances():
                    lines.append(
                        f'<rect x="{px(ox + c.x1)}" y="{px(oy + c.y1)}" width="{c.width * scale}" height="{c.height * scale}" '
                        f'fill="#94a3b8" fill-opacity="0.14" stroke="#94a3b8" stroke-width="0.9" stroke-dasharray="3,3"/>'
                    )
            lines.append("</g>")
    lines.append("</g>")

    lines.append('<g class="layer-fixtures">')
    for sr in fp.rooms:
        rid = _room_key_for(sr.spec.id)
        layouts = scored_house.room_layouts.get(rid, [])
        sel = scored_house.selected_layout_idx.get(rid, 0)
        ox, oy = sr.rect.x1, sr.rect.y1
        iter_layouts = enumerate(layouts) if embed_all_room_variants else ([(sel, layouts[sel])] if layouts else [])
        for l_idx, sl in iter_layouts:
            disp = "inline" if l_idx == sel else "none"
            lines.append(f'<g class="room-fixture-opt" data-room-id="{rid}" data-layout-idx="{l_idx}" style="display:{disp}">')
            for pf in sl.placements:
                lines.extend(_draw_fixture_symbol(pf, ox, oy, px, scale))
            lines.append("</g>")
    lines.append("</g>")

    # Layer 4: PMR 1.50m circles
    lines.append('<g class="layer-pmr">')
    for sr in fp.rooms:
        rid = _room_key_for(sr.spec.id)
        layouts = scored_house.room_layouts.get(rid, [])
        sel = scored_house.selected_layout_idx.get(rid, 0)
        if layouts and 0 <= sel < len(layouts) and layouts[sel].pmr_circle_center:
            cx_pmr, cy_pmr = layouts[sel].pmr_circle_center
            ox, oy = sr.rect.x1, sr.rect.y1
            lines.append(
                f'<circle cx="{px(ox + cx_pmr)}" cy="{px(oy + cy_pmr)}" r="{0.75 * scale}" '
                f'fill="#10b981" fill-opacity="0.08" stroke="#10b981" stroke-width="1.4" stroke-dasharray="5,4"/>'
            )
    lines.append("</g>")

    # Layer 5: Plumbing
    lines.append('<g class="layer-plumbing">')
    for sr in fp.rooms:
        rid = _room_key_for(sr.spec.id)
        rm = scored_house.rooms_by_id.get(rid)
        if not rm:
            continue
        ox, oy = sr.rect.x1, sr.rect.y1
        risers = [u for u in rm.utilities if u.kind in ("water_riser", "drain_stack")]
        for u in risers:
            lines.append(f'<circle cx="{px(ox + u.x)}" cy="{px(oy + u.y)}" r="5" fill="#2563eb"/>')
        if risers:
            rx, ry = risers[0].x, risers[0].y
            layouts = scored_house.room_layouts.get(rid, [])
            sel = scored_house.selected_layout_idx.get(rid, 0)
            if layouts and 0 <= sel < len(layouts):
                for pf in layouts[sel].placements:
                    if pf.spec.requires_water or pf.spec.requires_drain:
                        fx, fy = pf.body.center
                        lines.append(
                            f'<polyline points="{px(ox + rx)},{px(oy + ry)} {px(ox + rx)},{px(oy + fy)} {px(ox + fx)},{px(oy + fy)}" '
                            f'fill="none" stroke="#2563eb" stroke-width="1.8" stroke-dasharray="5,4"/>'
                        )
    lines.append("</g>")

    # Layer 6: Electrical
    lines.append('<g class="layer-electrical">')
    if scored_house.electrical_schedule:
        for sr in fp.rooms:
            rid = _room_key_for(sr.spec.id)
            ep = scored_house.electrical_schedule.room_plans.get(rid)
            if not ep:
                continue
            ox, oy = sr.rect.x1, sr.rect.y1
            for pt in ep.points:
                gx, gy = px(ox + pt.x), px(oy + pt.y)
                if pt.kind == "dcl_ceiling":
                    lines.append(f'<circle cx="{gx}" cy="{gy}" r="5" fill="none" stroke="#a855f7" stroke-width="1.5"/>')
                    lines.append(f'<line x1="{gx - 4}" y1="{gy - 4}" x2="{gx + 4}" y2="{gy + 4}" stroke="#a855f7" stroke-width="1.3"/>')
                    lines.append(f'<line x1="{gx - 4}" y1="{gy + 4}" x2="{gx + 4}" y2="{gy - 4}" stroke="#a855f7" stroke-width="1.3"/>')
                elif pt.kind == "switch":
                    lines.append(f'<circle cx="{gx}" cy="{gy}" r="3.5" fill="#f59e0b" stroke="#92400e" stroke-width="1"/>')
                elif pt.kind == "rj45":
                    lines.append(f'<rect x="{gx - 3}" y="{gy - 3}" width="6" height="6" fill="#10b981" stroke="#065f46" stroke-width="1"/>')
                else:
                    col = "#dc2626" if pt.kind in ("socket_32a", "irve_32a") else "#ef4444"
                    lines.append(f'<circle cx="{gx}" cy="{gy}" r="3.5" fill="{col}"/>')
    lines.append("</g>")

    # Layer 7: Openings
    lines.append('<g class="layer-openings">')
    for sr in fp.rooms:
        rid = _room_key_for(sr.spec.id)
        rm = scored_house.rooms_by_id.get(rid)
        if not rm:
            continue
        ox, oy = sr.rect.x1, sr.rect.y1
        for op in rm.openings:
            lines.extend(_draw_opening_svg(op, ox, oy, rm.width, rm.height, px, scale))
    lines.append("</g>")

    # Layer 7b: Structural beams & transfer lintels
    lines.append('<g class="layer-structure">')
    if scored_house.structural_audit:
        for bm in scored_house.structural_audit.beams:
            if bm.floor_index != fp.floor_index:
                continue
            bx1, by1, bx2, by2 = px(bm.x1), px(bm.y1), px(bm.x2), px(bm.y2)
            lines.append(
                f'<line x1="{bx1}" y1="{by1}" x2="{bx2}" y2="{by2}" '
                f'stroke="#dc2626" stroke-width="3.2" stroke-dasharray="8,4" opacity="0.85"/>'
            )
            mx, my = (bx1 + bx2) / 2.0, (by1 + by2) / 2.0
            lines.append(
                f'<rect x="{mx - 34}" y="{my - 9}" width="68" height="16" rx="3" fill="#fef2f2" stroke="#dc2626" stroke-width="1"/>'
            )
            lines.append(
                f'<text x="{mx}" y="{my + 3}" font-family="sans-serif" font-size="8.5" font-weight="bold" '
                f'text-anchor="middle" fill="#991b1b">{bm.profile}</text>'
            )
    lines.append("</g>")

    # Layer 7c: Non-occluded room labels above fixtures
    lines.append('<g class="layer-labels" pointer-events="none">')
    for sr in fp.rooms:
        b = sr.rect
        cx, cy = b.center
        px_c, py_c = px(cx), px(cy)
        label_w = max(72, min(145, int(len(sr.spec.label) * 6.8 + 18)))
        lines.append(
            f'<rect x="{px_c - label_w / 2}" y="{py_c - 18}" width="{label_w}" height="28" '
            f'rx="5" fill="#ffffff" fill-opacity="0.82" stroke="#cbd5e1" stroke-width="0.8"/>'
        )
        lines.append(
            f'<text x="{px_c}" y="{py_c - 5}" font-family="sans-serif" font-size="10.5" font-weight="bold" '
            f'text-anchor="middle" fill="#0f172a">{sr.spec.label}</text>'
        )
        lines.append(
            f'<text x="{px_c}" y="{py_c + 7}" font-family="sans-serif" font-size="9" '
            f'text-anchor="middle" fill="#334155">{sr.area_m2:.1f} m² ({b.width:.1f}×{b.height:.1f})</text>'
        )
    lines.append("</g>")

    # Layer 8: Outer perimeter & dimensions + North arrow
    lines.append('<g class="layer-dimensions">')
    lines.append(
        f'<line x1="{px(0)}" y1="{px(fp.height_m) + 22}" x2="{px(fp.width_m)}" y2="{px(fp.height_m) + 22}" stroke="#475569" stroke-width="1.2"/>'
    )
    lines.append(
        f'<text x="{px(fp.width_m / 2.0)}" y="{px(fp.height_m) + 37}" font-family="sans-serif" font-size="11" text-anchor="middle" fill="#0f172a">{fp.width_m:.1f} m</text>'
    )
    lines.append(
        f'<line x1="{px(0) - 22}" y1="{px(0)}" x2="{px(0) - 22}" y2="{px(fp.height_m)}" stroke="#475569" stroke-width="1.2"/>'
    )
    lines.append(
        f'<text x="{px(0) - 34}" y="{px(fp.height_m / 2.0)}" font-family="sans-serif" font-size="11" text-anchor="middle" transform="rotate(-90 {px(0) - 34} {px(fp.height_m / 2.0)})" fill="#0f172a">{fp.height_m:.1f} m</text>'
    )
    # Compass North arrow at top-right rotated by real north_angle_deg
    north_deg = next((rm.north_angle_deg for rm in scored_house.rooms_by_id.values()), 0.0)
    nx, ny = svg_w - 28, 30
    lines.append(f'<circle cx="{nx}" cy="{ny}" r="14" fill="#ffffff" stroke="#0f172a" stroke-width="1.5"/>')
    lines.append(
        f'<g transform="rotate({north_deg} {nx} {ny})">'
        f'<polygon points="{nx},{ny - 11} {nx - 5},{ny + 4} {nx + 5},{ny + 4}" fill="#dc2626"/>'
        f'<text x="{nx}" y="{ny + 12}" font-family="sans-serif" font-size="8" font-weight="bold" text-anchor="middle" fill="#0f172a">N</text>'
        f'</g>'
    )
    lines.append("</g>")

    lines.append("</svg>")
    return "\n".join(lines)


def export_house_svg(
    scored_house: ScoredHouse,
    output_path: str | Path,
    floor_index: int = 0,
    scale: int = 75,
) -> Path:
    """Write a complete floor SVG drawing to disk."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render_floor_svg_string(scored_house, floor_index=floor_index, scale=scale, embed_all_room_variants=False),
        encoding="utf-8",
    )
    return out
