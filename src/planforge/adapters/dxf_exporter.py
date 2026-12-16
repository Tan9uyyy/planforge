from __future__ import annotations
from pathlib import Path
from ..core.models import Room, ScoredLayout
from ..rules.nfc15100 import ElectricalPlan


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
    doc.header["$INSUNITS"] = 4  # Millimeters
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

    # Note: CAD Y-axis points upward (0 at bottom-left), whereas Room Y points downward
    room_w_mm = mm(room.width)
    room_h_mm = mm(room.height)

    def cad_y(y_m: float) -> float:
        return round(room_h_mm - mm(y_m), 2)

    # 1. Outer & inner wall perimeter (200mm wall thickness)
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

    # 2. Openings (Windows & Doors)
    for op in room.openings:
        x0, x1 = mm(op.offset), mm(op.offset + op.width)
        if op.wall in ("north", "south"):
            y_base = room_h_mm if op.wall == "north" else -wall_t
            msp.add_lwpolyline(
                [(x0, y_base), (x1, y_base), (x1, y_base + wall_t), (x0, y_base + wall_t)],
                close=True,
                dxfattribs={"layer": "ARCH_OPENINGS"},
            )
            if op.kind == "door":
                hinge_y = room_h_mm if op.wall == "north" else 0.0
                radius = mm(op.width)
                start_ang, end_ang = (270, 360) if op.wall == "north" else (0, 90)
                msp.add_arc(
                    center=(x0, hinge_y),
                    radius=radius,
                    start_angle=start_ang,
                    end_angle=end_ang,
                    dxfattribs={"layer": "ARCH_OPENINGS", "linetype": "DASHED"},
                )

    # 3. Fixtures & clearance zones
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
        txt = msp.add_text(
            p.spec.label,
            dxfattribs={"layer": "ANNOTATIONS", "height": 90.0},
        )
        txt.dxf.insert = (mm(cx) - 220.0, cad_y(cy) - 45.0)

    # 4. Plumbing risers & supply routing to sink
    by_id = {p.spec.id: p for p in layout.placements}
    for u in room.utilities:
        ux, uy = mm(u.x), cad_y(u.y)
        if u.kind == "water_riser":
            msp.add_circle((ux, uy), radius=75.0, dxfattribs={"layer": "PLUMB_WATER"})
            if "evier" in by_id:
                sx, sy = by_id["evier"].body.center
                msp.add_lwpolyline(
                    [(ux, uy), (ux, cad_y(sy)), (mm(sx), cad_y(sy))],
                    dxfattribs={"layer": "PLUMB_WATER", "lineweight": 25},
                )

    # 5. Electrical layer (NF C 15-100 outlets, DCL lighting & conduit routing)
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
                radius = 75.0 if pt.kind == "socket_32a" else 55.0
                msp.add_circle((px, py), radius=radius, dxfattribs={"layer": "ELEC_OUTLETS"})
                msp.add_line((px - radius, py), (px + radius, py), dxfattribs={"layer": "ELEC_OUTLETS"})
                msp.add_lwpolyline(
                    [panel_pt, (panel_pt[0], py), (px, py)],
                    dxfattribs={"layer": "ELEC_ROUTING"},
                )

            lbl = msp.add_text(
                f"{pt.id} (z={pt.z:.2f}m)",
                dxfattribs={"layer": "ELEC_OUTLETS", "height": 55.0},
            )
            lbl.dxf.insert = (px + 80.0, py + 40.0)

    # 6. Overall dimensions & title block
    dim_bottom = msp.add_linear_dim(
        base=(0, -550.0),
        p1=(0, 0),
        p2=(room_w_mm, 0),
        dxfattribs={"layer": "ARCH_DIMENSIONS"},
    )
    dim_bottom.render()

    dim_left = msp.add_linear_dim(
        base=(-550.0, 0),
        p1=(0, 0),
        p2=(0, room_h_mm),
        angle=90,
        dxfattribs={"layer": "ARCH_DIMENSIONS"},
    )
    dim_left.render()

    title = msp.add_text(
        f"{room.name} | Score: {layout.total_score}/100",
        dxfattribs={"layer": "ANNOTATIONS", "height": 130.0},
    )
    title.dxf.insert = (0.0, room_h_mm + 450.0)

    out = Path(output_path)
    doc.saveas(out)
    return out