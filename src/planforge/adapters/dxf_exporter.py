from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..core.models import Opening, Room, ScoredLayout
from ..rules.nfc15100 import ElectricalPlan

if TYPE_CHECKING:
    from ..scoring.engine import ScoredHouse


def _draw_opening_dxf(
    msp: object,
    op: Opening,
    ox_mm: float,
    oy_bot_mm: float,
    room_w_mm: float,
    room_h_mm: float,
    wall_t: float,
) -> None:
    m = msp  # type: ignore[assignment]
    w_mm = round(op.width * 1000.0, 2)
    off_mm = round(op.offset * 1000.0, 2)

    if op.wall in ("north", "south"):
        x0 = ox_mm + off_mm
        x1 = x0 + w_mm
        y_base = oy_bot_mm + room_h_mm if op.wall == "north" else oy_bot_mm - wall_t
        m.add_lwpolyline(
            [(x0, y_base), (x1, y_base), (x1, y_base + wall_t), (x0, y_base + wall_t)],
            close=True,
            dxfattribs={"layer": "ARCH_OPENINGS"},
        )
        if op.kind == "door" and op.swing in ("inward_left", "inward_right"):
            hinge_y = oy_bot_mm + room_h_mm if op.wall == "north" else oy_bot_mm
            start_ang, end_ang = (270, 360) if op.wall == "north" else (0, 90)
            m.add_arc(
                center=(x0, hinge_y),
                radius=w_mm,
                start_angle=start_ang,
                end_angle=end_ang,
                dxfattribs={"layer": "ARCH_OPENINGS", "linetype": "DASHED"},
            )
    else:
        # Room Y increases downward, CAD Y increases upward
        y1 = oy_bot_mm + room_h_mm - off_mm
        y0 = y1 - w_mm
        x_base = ox_mm - wall_t if op.wall == "west" else ox_mm + room_w_mm
        m.add_lwpolyline(
            [(x_base, y0), (x_base + wall_t, y0), (x_base + wall_t, y1), (x_base, y1)],
            close=True,
            dxfattribs={"layer": "ARCH_OPENINGS"},
        )
        if op.kind == "door" and op.swing in ("inward_left", "inward_right"):
            hinge_x = ox_mm if op.wall == "west" else ox_mm + room_w_mm
            start_ang, end_ang = (270, 360) if op.wall == "west" else (180, 270)
            m.add_arc(
                center=(hinge_x, y1),
                radius=w_mm,
                start_angle=start_ang,
                end_angle=end_ang,
                dxfattribs={"layer": "ARCH_OPENINGS", "linetype": "DASHED"},
            )


def export_layout_dxf(
    room: Room,
    layout: ScoredLayout,
    output_path: str | Path,
    electrical_plan: ElectricalPlan | None = None,
) -> Path:
    """Export a multi-layer CAD drawing (DXF R2010, millimeters) compatible with CADCraft."""
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError(
            "The 'ezdxf' package is required for DXF export. Install it with: pip install 'planforge[cad]'"
        ) from exc

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[12.0, 6.0, -6.0])

    layers: list[tuple[str, int, str]] = [
        ("ARCH_WALLS", 7, "CONTINUOUS"),
        ("ARCH_OPENINGS", 4, "CONTINUOUS"),
        ("ARCH_FIXTURES", 2, "CONTINUOUS"),
        ("ARCH_CLEARANCES", 8, "DASHED"),
        ("ARCH_DIMENSIONS", 3, "CONTINUOUS"),
        ("ELEC_OUTLETS", 1, "CONTINUOUS"),
        ("ELEC_LIGHTING", 6, "CONTINUOUS"),
        ("ELEC_ROUTING", 30, "DASHED"),
        ("PLUMB_WATER", 5, "DASHED"),
        ("ANNOTATIONS", 7, "CONTINUOUS"),
    ]
    for name, color, linetype in layers:
        if name not in doc.layers:
            doc.layers.add(name, color=color, linetype=linetype)

    def mm(val_m: float) -> float:
        return round(val_m * 1000.0, 2)

    room_w_mm = mm(room.width)
    room_h_mm = mm(room.height)

    def cad_y(y_m: float) -> float:
        return round(room_h_mm - mm(y_m), 2)

    wall_t = 200.0
    msp.add_lwpolyline(
        [(0, 0), (room_w_mm, 0), (room_w_mm, room_h_mm), (0, room_h_mm)],
        close=True,
        dxfattribs={"layer": "ARCH_WALLS", "lineweight": 50},
    )
    msp.add_lwpolyline(
        [
            (-wall_t, -wall_t),
            (room_w_mm + wall_t, -wall_t),
            (room_w_mm + wall_t, room_h_mm + wall_t),
            (-wall_t, room_h_mm + wall_t),
        ],
        close=True,
        dxfattribs={"layer": "ARCH_WALLS", "lineweight": 50},
    )

    for op in room.openings:
        _draw_opening_dxf(msp, op, 0.0, 0.0, room_w_mm, room_h_mm, wall_t)

    for p in layout.placements:
        b = p.body
        c = p.clearance_zone
        msp.add_lwpolyline(
            [
                (mm(b.x1), cad_y(b.y1)),
                (mm(b.x2), cad_y(b.y1)),
                (mm(b.x2), cad_y(b.y2)),
                (mm(b.x1), cad_y(b.y2)),
            ],
            close=True,
            dxfattribs={"layer": "ARCH_FIXTURES", "lineweight": 30},
        )
        msp.add_lwpolyline(
            [
                (mm(c.x1), cad_y(c.y1)),
                (mm(c.x2), cad_y(c.y1)),
                (mm(c.x2), cad_y(c.y2)),
                (mm(c.x1), cad_y(c.y2)),
            ],
            close=True,
            dxfattribs={"layer": "ARCH_CLEARANCES"},
        )
        cx, cy = b.center
        txt = msp.add_text(p.spec.label, dxfattribs={"layer": "ANNOTATIONS", "height": 90.0})
        txt.dxf.insert = (mm(cx) - 220.0, cad_y(cy) - 45.0)

    by_id = {p.spec.id: p for p in layout.placements}
    for u in room.utilities:
        ux, uy = mm(u.x), cad_y(u.y)
        if u.kind in ("water_riser", "drain_stack"):
            msp.add_circle((ux, uy), radius=75.0, dxfattribs={"layer": "PLUMB_WATER"})
            sink = by_id.get("evier") or by_id.get("evier_double") or by_id.get("vasque_simple")
            if sink:
                sx, sy = sink.body.center
                msp.add_lwpolyline(
                    [(ux, uy), (ux, cad_y(sy)), (mm(sx), cad_y(sy))],
                    dxfattribs={"layer": "PLUMB_WATER", "lineweight": 25},
                )

    if electrical_plan:
        panels = [u for u in room.utilities if u.kind == "electrical_panel"]
        panel_pt = (mm(panels[0].x), cad_y(panels[0].y)) if panels else (0.0, room_h_mm)

        for pt in electrical_plan.points:
            px, py = mm(pt.x), cad_y(pt.y)
            if pt.kind == "dcl_ceiling":
                msp.add_circle((px, py), radius=90.0, dxfattribs={"layer": "ELEC_LIGHTING"})
                msp.add_line((px - 90, py - 90), (px + 90, py + 90), dxfattribs={"layer": "ELEC_LIGHTING"})
                msp.add_line((px - 90, py + 90), (px + 90, py - 90), dxfattribs={"layer": "ELEC_LIGHTING"})
            elif pt.kind == "switch":
                msp.add_circle((px, py), radius=55.0, dxfattribs={"layer": "ELEC_LIGHTING"})
                msp.add_line((px, py), (px + 85, py + 85), dxfattribs={"layer": "ELEC_LIGHTING"})
            else:
                radius = 75.0 if pt.kind in ("socket_32a", "irve_32a") else 55.0
                msp.add_circle((px, py), radius=radius, dxfattribs={"layer": "ELEC_OUTLETS"})
                msp.add_line((px - radius, py), (px + radius, py), dxfattribs={"layer": "ELEC_OUTLETS"})
                msp.add_lwpolyline([panel_pt, (panel_pt[0], py), (px, py)], dxfattribs={"layer": "ELEC_ROUTING"})

            lbl = msp.add_text(f"{pt.id} (z={pt.z:.2f}m)", dxfattribs={"layer": "ELEC_OUTLETS", "height": 55.0})
            lbl.dxf.insert = (px + 80.0, py + 40.0)

    dim_bottom = msp.add_linear_dim(
        base=(0, -550.0), p1=(0, 0), p2=(room_w_mm, 0), dxfattribs={"layer": "ARCH_DIMENSIONS"}
    )
    dim_bottom.render()

    dim_left = msp.add_linear_dim(
        base=(-550.0, 0), p1=(0, 0), p2=(0, room_h_mm), angle=90, dxfattribs={"layer": "ARCH_DIMENSIONS"}
    )
    dim_left.render()

    title = msp.add_text(
        f"{room.name} | Score: {layout.total_score}/100",
        dxfattribs={"layer": "ANNOTATIONS", "height": 130.0},
    )
    title.dxf.insert = (0.0, room_h_mm + 450.0)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    return out


def export_full_house_dxf(
    scored_house: ScoredHouse,
    output_path: str | Path,
    floor_index: int = 0,
) -> Path:
    """Export an entire house floor (all rooms, walls, openings, fixtures, PMR, plumbing, electrical) to DXF R2010."""
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError(
            "The 'ezdxf' package is required for DXF export. Install it with: pip install 'planforge[cad]'"
        ) from exc

    floors = scored_house.house.floors
    fp = next((f for f in floors if f.floor_index == floor_index), floors[0])

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[12.0, 6.0, -6.0])

    layers: list[tuple[str, int, str]] = [
        ("ARCH_WALLS_EXT", 7, "CONTINUOUS"),
        ("ARCH_WALLS_INT", 8, "CONTINUOUS"),
        ("ARCH_OPENINGS", 4, "CONTINUOUS"),
        ("ARCH_FIXTURES", 2, "CONTINUOUS"),
        ("ARCH_CLEARANCES", 9, "DASHED"),
        ("ARCH_PMR", 3, "DASHED"),
        ("ARCH_DIMENSIONS", 3, "CONTINUOUS"),
        ("ELEC_OUTLETS", 1, "CONTINUOUS"),
        ("ELEC_LIGHTING", 6, "CONTINUOUS"),
        ("ELEC_ROUTING", 30, "DASHED"),
        ("PLUMB_WATER", 5, "DASHED"),
        ("ANNOTATIONS", 7, "CONTINUOUS"),
    ]
    for name, color, linetype in layers:
        if name not in doc.layers:
            doc.layers.add(name, color=color, linetype=linetype)

    def mm(val_m: float) -> float:
        return round(val_m * 1000.0, 2)

    b_w_mm = mm(fp.width_m)
    b_h_mm = mm(fp.height_m)

    def cad_y(y_m: float) -> float:
        return round(b_h_mm - mm(y_m), 2)

    # Outer building perimeter
    ext_t = 300.0
    if not fp.footprint_voids:
        msp.add_lwpolyline(
            [(-ext_t, -ext_t), (b_w_mm + ext_t, -ext_t), (b_w_mm + ext_t, b_h_mm + ext_t), (-ext_t, b_h_mm + ext_t)],
            close=True,
            dxfattribs={"layer": "ARCH_WALLS_EXT", "lineweight": 50},
        )

    def _room_key_for(sr_id: str) -> str:
        fk = f"{sr_id}_f{fp.floor_index}"
        return fk if fk in scored_house.rooms_by_id else sr_id

    for sr in fp.rooms:
        b = sr.rect
        rid = _room_key_for(sr.spec.id)
        rm = scored_house.rooms_by_id.get(rid)
        msp.add_lwpolyline(
            [(mm(b.x1), cad_y(b.y1)), (mm(b.x2), cad_y(b.y1)), (mm(b.x2), cad_y(b.y2)), (mm(b.x1), cad_y(b.y2))],
            close=True,
            dxfattribs={"layer": "ARCH_WALLS_INT", "lineweight": 30},
        )
        cx, cy = b.center
        lbl = msp.add_text(f"{sr.spec.label} ({sr.area_m2:.1f} m2)", dxfattribs={"layer": "ANNOTATIONS", "height": 110.0})
        lbl.dxf.insert = (mm(cx) - 450.0, cad_y(cy) + 60.0)

        if not rm:
            continue

        ox_mm = mm(b.x1)
        oy_bot_mm = cad_y(b.y2)
        rw_mm = mm(b.width)
        rh_mm = mm(b.height)
        for op in rm.openings:
            _draw_opening_dxf(msp, op, ox_mm, oy_bot_mm, rw_mm, rh_mm, 120.0)

        layouts = scored_house.room_layouts.get(rid, [])
        sel = scored_house.selected_layout_idx.get(rid, 0)
        if layouts and 0 <= sel < len(layouts):
            sl = layouts[sel]
            for pf in sl.placements:
                fb = pf.body
                msp.add_lwpolyline(
                    [
                        (mm(b.x1 + fb.x1), cad_y(b.y1 + fb.y1)),
                        (mm(b.x1 + fb.x2), cad_y(b.y1 + fb.y1)),
                        (mm(b.x1 + fb.x2), cad_y(b.y1 + fb.y2)),
                        (mm(b.x1 + fb.x1), cad_y(b.y1 + fb.y2)),
                    ],
                    close=True,
                    dxfattribs={"layer": "ARCH_FIXTURES", "lineweight": 25},
                )
                fcx, fcy = fb.center
                ftxt = msp.add_text(pf.spec.label, dxfattribs={"layer": "ANNOTATIONS", "height": 75.0})
                ftxt.dxf.insert = (mm(b.x1 + fcx) - 200.0, cad_y(b.y1 + fcy) - 35.0)
                for cz in pf.all_clearances():
                    msp.add_lwpolyline(
                        [
                            (mm(b.x1 + cz.x1), cad_y(b.y1 + cz.y1)),
                            (mm(b.x1 + cz.x2), cad_y(b.y1 + cz.y1)),
                            (mm(b.x1 + cz.x2), cad_y(b.y1 + cz.y2)),
                            (mm(b.x1 + cz.x1), cad_y(b.y1 + cz.y2)),
                        ],
                        close=True,
                        dxfattribs={"layer": "ARCH_CLEARANCES"},
                    )
            if sl.pmr_circle_center:
                px_c, py_c = sl.pmr_circle_center
                msp.add_circle(
                    (mm(b.x1 + px_c), cad_y(b.y1 + py_c)),
                    radius=750.0,
                    dxfattribs={"layer": "ARCH_PMR"},
                )

        # Plumbing & Electrical
        for u in rm.utilities:
            if u.kind in ("water_riser", "drain_stack"):
                msp.add_circle((mm(b.x1 + u.x), cad_y(b.y1 + u.y)), radius=80.0, dxfattribs={"layer": "PLUMB_WATER"})

        if scored_house.electrical_schedule and rid in scored_house.electrical_schedule.room_plans:
            ep = scored_house.electrical_schedule.room_plans[rid]
            for pt in ep.points:
                ex, ey = mm(b.x1 + pt.x), cad_y(b.y1 + pt.y)
                if pt.kind == "dcl_ceiling":
                    msp.add_circle((ex, ey), radius=85.0, dxfattribs={"layer": "ELEC_LIGHTING"})
                elif pt.kind == "switch":
                    msp.add_circle((ex, ey), radius=50.0, dxfattribs={"layer": "ELEC_LIGHTING"})
                else:
                    msp.add_circle((ex, ey), radius=55.0, dxfattribs={"layer": "ELEC_OUTLETS"})

    dim_b = msp.add_linear_dim(base=(0, -700.0), p1=(0, 0), p2=(b_w_mm, 0), dxfattribs={"layer": "ARCH_DIMENSIONS"})
    dim_b.render()
    dim_l = msp.add_linear_dim(base=(-700.0, 0), p1=(0, 0), p2=(0, b_h_mm), angle=90, dxfattribs={"layer": "ARCH_DIMENSIONS"})
    dim_l.render()

    title = msp.add_text(
        f"PlanForge {scored_house.footprint_label} ({scored_house.variant_id}) | Score: {scored_house.total_score}/100",
        dxfattribs={"layer": "ANNOTATIONS", "height": 160.0},
    )
    title.dxf.insert = (0.0, b_h_mm + 550.0)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    return out
