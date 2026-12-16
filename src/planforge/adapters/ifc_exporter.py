from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import TYPE_CHECKING
import uuid

from ..core.models import Opening, PlacedFixture, Room

if TYPE_CHECKING:
    from ..scoring.engine import ScoredHouse


def _ifc_guid() -> str:
    """Generate a deterministic-length 22-char IFC Base64-like GlobalId."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
    val = uuid.uuid4().int
    out = []
    for _ in range(22):
        out.append(chars[val % 64])
        val //= 64
    return "".join(reversed(out))


def _esc(text: str) -> str:
    return text.replace("'", "''")


class _StepBuilder:
    """Pure-Python ISO 10303-21 STEP IFC4 entity accumulator."""

    def __init__(self) -> None:
        self._next_id = 1
        self._lines: list[str] = []

    def add(self, entity: str, *args: str) -> str:
        eid = f"#{self._next_id}"
        self._next_id += 1
        joined = ",".join(args)
        self._lines.append(f"{eid}={entity}({joined});")
        return eid

    def pt2(self, x: float, y: float) -> str:
        return self.add("IFCCARTESIANPOINT", f"({x:.4f},{y:.4f})")

    def pt3(self, x: float, y: float, z: float) -> str:
        return self.add("IFCCARTESIANPOINT", f"({x:.4f},{y:.4f},{z:.4f})")

    def dir3(self, x: float, y: float, z: float) -> str:
        return self.add("IFCDIRECTION", f"({x:.4f},{y:.4f},{z:.4f})")

    def placement3d(self, x: float, y: float, z: float, angle_deg: float = 0.0) -> str:
        import math

        p = self.pt3(x, y, z)
        z_dir = self.dir3(0.0, 0.0, 1.0)
        rad = math.radians(angle_deg)
        x_dir = self.dir3(math.cos(rad), math.sin(rad), 0.0)
        return self.add("IFCAXIS2PLACEMENT3D", p, z_dir, x_dir)

    def local_placement(self, rel_to: str, x: float, y: float, z: float, angle_deg: float = 0.0) -> str:
        ax = self.placement3d(x, y, z, angle_deg)
        return self.add("IFCLOCALPLACEMENT", rel_to, ax)

    def box_solid(self, cx: float, cy: float, width: float, depth: float, height: float) -> str:
        p = self.pt2(cx, cy)
        dx = self.add("IFCDIRECTION", "(1.,0.)")
        ax2 = self.add("IFCAXIS2PLACEMENT2D", p, dx)
        prof = self.add("IFCRECTANGLEPROFILEDEF", ".AREA.", "$", ax2, f"{width:.4f}", f"{depth:.4f}")
        ax3 = self.placement3d(0.0, 0.0, 0.0)
        up = self.dir3(0.0, 0.0, 1.0)
        return self.add("IFCEXTRUDEDAREASOLID", prof, ax3, up, f"{height:.4f}")

    def product_shape(self, context_ref: str, solid_ref: str) -> str:
        rep = self.add("IFCSHAPEREPRESENTATION", context_ref, "'Body'", "'SweptSolid'", f"({solid_ref})")
        return self.add("IFCPRODUCTDEFINITIONSHAPE", "$", "$", f"({rep})")

    def render(self, model_name: str = "planforge_house.ifc") -> str:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        header = [
            "ISO-10303-21;",
            "HEADER;",
            "FILE_DESCRIPTION(('ViewDefinition [CoordinationView_V2.0]'),'2;1');",
            f"FILE_NAME('{_esc(model_name)}','{ts}',('PlanForge'),('PlanForge Open-Source'),'PlanForge IFC4 Pure-Python Generator','PlanForge','');",
            "FILE_SCHEMA(('IFC4'));",
            "ENDSEC;",
            "DATA;",
        ]
        footer = ["ENDSEC;", "END-ISO-10303-21;"]
        return "\n".join(header + self._lines + footer)


def _same_composite(rid_a: str, rid_b: str | None, comp_groups: dict[str, list[str]]) -> bool:
    if not rid_b:
        return False
    for segs in comp_groups.values():
        if rid_a in segs and rid_b in segs:
            return True
    return False


def export_house_ifc(
    scored_house: ScoredHouse,
    output_path: str | Path,
    ceiling_height_m: float = 2.50,
    slab_thickness_m: float = 0.20,
) -> Path:
    """Export a complete multi-story house (slabs, walls, openings, doors, windows, furniture) as IFC4 STEP."""
    sb = _StepBuilder()

    # Ownership & Units
    person = sb.add("IFCPERSON", "$", "'User'", "'PlanForge'", "$", "$", "$", "$", "$")
    org = sb.add("IFCORGANIZATION", "$", "'PlanForge'", "'Open-Source Residential Design'", "$", "$")
    p_org = sb.add("IFCPERSONANDORGANIZATION", person, org, "$")
    app = sb.add("IFCAPPLICATION", org, "'1.0'", "'PlanForge'", "'PlanForge'")
    owner_hist = sb.add("IFCOWNERHISTORY", p_org, app, "$", ".ADDED.", "$", p_org, app, "0")

    unit_len = sb.add("IFCSIUNIT", "*", ".LENGTHUNIT.", "$", ".METRE.")
    unit_area = sb.add("IFCSIUNIT", "*", ".AREAUNIT.", "$", ".SQUARE_METRE.")
    unit_vol = sb.add("IFCSIUNIT", "*", ".VOLUMEUNIT.", "$", ".CUBIC_METRE.")
    unit_assign = sb.add("IFCUNITASSIGNMENT", f"({unit_len},{unit_area},{unit_vol})")

    world_ax = sb.placement3d(0.0, 0.0, 0.0)
    north_dir = sb.add("IFCDIRECTION", "(0.,1.)")
    geom_ctx = sb.add("IFCGEOMETRICREPRESENTATIONCONTEXT", "$", "'Model'", "3", "1.E-05", world_ax, north_dir)
    body_subctx = sb.add(
        "IFCGEOMETRICREPRESENTATIONSUBCONTEXT", "'Body'", "'Model'", "*", "*", "*", "*", geom_ctx, "$", ".MODEL_VIEW.", "$"
    )

    project = sb.add(
        "IFCPROJECT",
        f"'{_ifc_guid()}'",
        owner_hist,
        f"'{_esc(scored_house.footprint_label)}'",
        "$",
        "$",
        "$",
        "$",
        f"({geom_ctx})",
        unit_assign,
    )

    site_pl = sb.local_placement("$", 0.0, 0.0, 0.0)
    site = sb.add(
        "IFCSITE", f"'{_ifc_guid()}'", owner_hist, "'Parcelle'", "$", "$", site_pl, "$", "$", ".ELEMENT.", "$", "$", "$", "$", "$"
    )
    bldg_pl = sb.local_placement(site_pl, 0.0, 0.0, 0.0)
    building = sb.add(
        "IFCBUILDING",
        f"'{_ifc_guid()}'",
        owner_hist,
        f"'{_esc(scored_house.variant_id)}'",
        "$",
        "$",
        bldg_pl,
        "$",
        "$",
        ".ELEMENT.",
        "$",
        "$",
        "$",
    )

    sb.add("IFCRELAGGREGATES", f"'{_ifc_guid()}'", owner_hist, "$", "$", project, f"({site})")
    sb.add("IFCRELAGGREGATES", f"'{_ifc_guid()}'", owner_hist, "$", "$", site, f"({building})")

    # Attach PlanForge summary property set to IfcBuilding
    props = [
        sb.add("IFCPROPERTYSINGLEVALUE", "'VariantId'", "$", f"IFCLABEL('{_esc(scored_house.variant_id)}')", "$"),
        sb.add("IFCPROPERTYSINGLEVALUE", "'TotalScore'", "$", f"IFCREAL({scored_house.total_score:.1f})", "$"),
        sb.add(
            "IFCPROPERTYSINGLEVALUE",
            "'EstimatedCostEUR'",
            "$",
            f"IFCREAL({scored_house.cost_breakdown.total_eur if scored_house.cost_breakdown else 0.0:.0f})",
            "$",
        ),
        sb.add(
            "IFCPROPERTYSINGLEVALUE",
            "'NFC15100Compliant'",
            "$",
            f"IFCBOOLEAN(.{'T' if scored_house.electrical_schedule and scored_house.electrical_schedule.compliant else 'F'}.)",
            "$",
        ),
    ]
    pset = sb.add("IFCPROPERTYSET", f"'{_ifc_guid()}'", owner_hist, "'Pset_PlanForgeSummary'", "$", f"({','.join(props)})")
    sb.add("IFCRELDEFINESBYPROPERTIES", f"'{_ifc_guid()}'", owner_hist, "$", "$", f"({building})", pset)

    storey_refs: list[str] = []
    floors = sorted(scored_house.house.floors, key=lambda f: f.floor_index)

    for fp in floors:
        z_storey = fp.floor_index * (ceiling_height_m + slab_thickness_m)
        st_pl = sb.local_placement(bldg_pl, 0.0, 0.0, z_storey)
        st_label = "RDC" if fp.floor_index == 0 else f"Etage_{fp.floor_index}"
        storey = sb.add(
            "IFCBUILDINGSTOREY",
            f"'{_ifc_guid()}'",
            owner_hist,
            f"'{st_label}'",
            "$",
            "$",
            st_pl,
            "$",
            "$",
            ".ELEMENT.",
            f"{z_storey:.4f}",
        )
        storey_refs.append(storey)

        contained_elements: list[str] = []
        space_refs: list[str] = []
        comp_groups = getattr(fp, "composite_groups", {}) or {}

        def _room_key(sr_id: str) -> str:
            fk = f"{sr_id}_f{fp.floor_index}"
            return fk if fk in scored_house.rooms_by_id else sr_id

        # 1. Floor slabs + IfcSpaces (Note: IFC Y-up = building height_m - room_y)
        for sr in fp.rooms:
            b = sr.rect
            # Slab under each room rectangle (clean L/U/T footprint support)
            slab_pl = sb.local_placement(st_pl, b.x1, fp.height_m - b.y2, -slab_thickness_m)
            slab_solid = sb.box_solid(b.width / 2.0, b.height / 2.0, b.width, b.height, slab_thickness_m)
            slab_shape = sb.product_shape(body_subctx, slab_solid)
            slab = sb.add(
                "IFCSLAB",
                f"'{_ifc_guid()}'",
                owner_hist,
                f"'Slab_{_esc(sr.spec.id)}'",
                "$",
                "$",
                slab_pl,
                slab_shape,
                "$",
                ".FLOOR.",
            )
            contained_elements.append(slab)

            # Space volume
            sp_pl = sb.local_placement(st_pl, b.x1, fp.height_m - b.y2, 0.0)
            sp_solid = sb.box_solid(b.width / 2.0, b.height / 2.0, b.width, b.height, ceiling_height_m)
            sp_shape = sb.product_shape(body_subctx, sp_solid)
            space = sb.add(
                "IFCSPACE",
                f"'{_ifc_guid()}'",
                owner_hist,
                f"'{_esc(sr.spec.label)}'",
                "$",
                "$",
                sp_pl,
                sp_shape,
                f"'{_esc(sr.spec.id)}'",
                ".ELEMENT.",
                ".INTERNAL.",
                "0.0",
            )
            space_refs.append(space)

        # 2. Deduplicated walls + Openings (IfcOpeningElement + IfcDoor / IfcWindow)
        # Emit perimeter walls along each room edge, deduplicating interior shared partitions
        emitted_edges: set[tuple[str, float, float, float]] = set()

        def _is_exterior_edge(wall_side: str, sr_rect_x1: float, sr_rect_y1: float, sr_rect_x2: float, sr_rect_y2: float) -> bool:
            tol = 1e-4
            if wall_side == "north" and abs(sr_rect_y1) <= tol:
                return True
            if wall_side == "south" and abs(sr_rect_y2 - fp.height_m) <= tol:
                return True
            if wall_side == "west" and abs(sr_rect_x1) <= tol:
                return True
            if wall_side == "east" and abs(sr_rect_x2 - fp.width_m) <= tol:
                return True
            for vr in fp.footprint_voids:
                if wall_side == "north" and abs(sr_rect_y1 - vr.y2) <= tol and sr_rect_x2 > vr.x1 + tol and vr.x2 > sr_rect_x1 + tol:
                    return True
                if wall_side == "south" and abs(sr_rect_y2 - vr.y1) <= tol and sr_rect_x2 > vr.x1 + tol and vr.x2 > sr_rect_x1 + tol:
                    return True
                if wall_side == "west" and abs(sr_rect_x1 - vr.x2) <= tol and sr_rect_y2 > vr.y1 + tol and vr.y2 > sr_rect_y1 + tol:
                    return True
                if wall_side == "east" and abs(sr_rect_x2 - vr.x1) <= tol and sr_rect_y2 > vr.y1 + tol and vr.y2 > sr_rect_y1 + tol:
                    return True
            return False

        sr_by_id = {sr.spec.id: sr for sr in fp.rooms}
        for sr in fp.rooms:
            b = sr.rect
            rid = _room_key(sr.spec.id)
            rm: Room | None = scored_house.rooms_by_id.get(rid)
            room_ops: list[Opening] = rm.openings if rm else []

            wall_specs = [
                ("north", b.x1, fp.height_m - b.y1, b.width, 0.0, ("H", round(b.y1, 2), round(b.x1, 2), round(b.x2, 2))),
                ("south", b.x1, fp.height_m - b.y2, b.width, 0.0, ("H", round(b.y2, 2), round(b.x1, 2), round(b.x2, 2))),
                ("west", b.x1, fp.height_m - b.y2, b.height, 90.0, ("V", round(b.x1, 2), round(b.y1, 2), round(b.y2, 2))),
                ("east", b.x2, fp.height_m - b.y2, b.height, 90.0, ("V", round(b.x2, 2), round(b.y1, 2), round(b.y2, 2))),
            ]

            for w_side, wx, wy, w_len, ang, edge_key in wall_specs:
                # Check if this wall edge only borders a sister segment in same composite L/T corridor
                ops_on_wall = [op for op in room_ops if op.wall == w_side]
                if any(_same_composite(sr.spec.id, op.target_room_id, comp_groups) for op in ops_on_wall):
                    continue
                if edge_key in emitted_edges:
                    continue
                emitted_edges.add(edge_key)

                is_ext = _is_exterior_edge(w_side, b.x1, b.y1, b.x2, b.y2)
                thick = 0.30 if is_ext else 0.10
                wall_pl = sb.local_placement(st_pl, wx, wy, 0.0, angle_deg=ang)
                wall_solid = sb.box_solid(w_len / 2.0, 0.0, w_len, thick, ceiling_height_m)
                wall_shape = sb.product_shape(body_subctx, wall_solid)
                wall_ent = sb.add(
                    "IFCWALLSTANDARDCASE",
                    f"'{_ifc_guid()}'",
                    owner_hist,
                    f"'Wall_{_esc(sr.spec.id)}_{w_side}'",
                    "$",
                    "$",
                    wall_pl,
                    wall_shape,
                    "$",
                    ".STANDARD.",
                )
                contained_elements.append(wall_ent)

                # Attach openings on this wall
                for op in ops_on_wall:
                    op_h = op.height if op.height is not None else (2.10 if op.is_door_like or op.kind == "bay_window" else max(0.95, 2.15 - op.sill_height))
                    op_z = 0.0 if (op.is_door_like or op.kind == "bay_window") else op.sill_height
                    # Local along wall: for N/S offset increases left->right (+X), for W/E room Y increases top->bottom so IFC local X goes bottom->top
                    if w_side in ("north", "south"):
                        local_x = op.offset + op.width / 2.0
                    else:
                        local_x = (w_len - op.offset - op.width) + op.width / 2.0

                    op_pl = sb.local_placement(wall_pl, local_x, 0.0, op_z)
                    op_solid = sb.box_solid(0.0, 0.0, op.width, thick + 0.04, op_h)
                    op_shape = sb.product_shape(body_subctx, op_solid)
                    opening_ent = sb.add(
                        "IFCOPENINGELEMENT",
                        f"'{_ifc_guid()}'",
                        owner_hist,
                        f"'Opening_{op.kind}'",
                        "$",
                        "$",
                        op_pl,
                        op_shape,
                        "$",
                        ".OPENING.",
                    )
                    sb.add("IFCRELVOIDSELEMENT", f"'{_ifc_guid()}'", owner_hist, "$", "$", wall_ent, opening_ent)

                    if op.kind == "archway":
                        continue

                    fill_pl = sb.local_placement(op_pl, 0.0, 0.0, 0.0)
                    fill_solid = sb.box_solid(0.0, 0.0, op.width, 0.06, op_h)
                    fill_shape = sb.product_shape(body_subctx, fill_solid)
                    if op.is_door_like:
                        fill_ent = sb.add(
                            "IFCDOOR",
                            f"'{_ifc_guid()}'",
                            owner_hist,
                            f"'Door_{_esc(sr.spec.id)}'",
                            "$",
                            "$",
                            fill_pl,
                            fill_shape,
                            "$",
                            f"{op_h:.4f}",
                            f"{op.width:.4f}",
                            ".DOOR.",
                            ".SINGLE_SWING_LEFT.",
                            "$",
                        )
                    else:
                        fill_ent = sb.add(
                            "IFCWINDOW",
                            f"'{_ifc_guid()}'",
                            owner_hist,
                            f"'Window_{_esc(sr.spec.id)}'",
                            "$",
                            "$",
                            fill_pl,
                            fill_shape,
                            "$",
                            f"{op_h:.4f}",
                            f"{op.width:.4f}",
                            ".WINDOW.",
                            ".SINGLE_PANEL.",
                            "$",
                        )
                    contained_elements.append(fill_ent)
                    sb.add("IFCRELFILLSELEMENT", f"'{_ifc_guid()}'", owner_hist, "$", "$", opening_ent, fill_ent)

            # 3. Furnishing elements inside room
            layouts = scored_house.room_layouts.get(rid, [])
            sel = scored_house.selected_layout_idx.get(rid, 0)
            if layouts and 0 <= sel < len(layouts):
                for pf in layouts[sel].placements:
                    fb = pf.body
                    fx_w = fb.width
                    fx_d = fb.height
                    fx_h = max(0.10, pf.spec.height)
                    # Convert room Y (top-down) to IFC Y (bottom-up)
                    ifc_cx = b.x1 + fb.x1 + fx_w / 2.0
                    ifc_cy = fp.height_m - (b.y1 + fb.y2) + fx_d / 2.0
                    fz = pf.spec.elevation_z
                    f_pl = sb.local_placement(st_pl, ifc_cx, ifc_cy, fz)
                    f_solid = sb.box_solid(0.0, 0.0, fx_w, fx_d, fx_h)
                    f_shape = sb.product_shape(body_subctx, f_solid)
                    furn = sb.add(
                        "IFCFURNISHINGELEMENT",
                        f"'{_ifc_guid()}'",
                        owner_hist,
                        f"'{_esc(pf.spec.label)}'",
                        "$",
                        "$",
                        f_pl,
                        f_shape,
                        f"'{_esc(pf.spec.id)}'",
                    )
                    contained_elements.append(furn)

        # Top floor roof slab
        if fp.floor_index == floors[-1].floor_index:
            for sr in fp.rooms:
                b = sr.rect
                r_pl = sb.local_placement(st_pl, b.x1, fp.height_m - b.y2, ceiling_height_m)
                r_solid = sb.box_solid(b.width / 2.0, b.height / 2.0, b.width, b.height, slab_thickness_m)
                r_shape = sb.product_shape(body_subctx, r_solid)
                roof = sb.add(
                    "IFCSLAB",
                    f"'{_ifc_guid()}'",
                    owner_hist,
                    f"'Roof_{_esc(sr.spec.id)}'",
                    "$",
                    "$",
                    r_pl,
                    r_shape,
                    "$",
                    ".ROOF.",
                )
                contained_elements.append(roof)

        if contained_elements:
            sb.add(
                "IFCRELCONTAINEDINSPATIALSTRUCTURE",
                f"'{_ifc_guid()}'",
                owner_hist,
                "$",
                "$",
                f"({','.join(contained_elements)})",
                storey,
            )
        if space_refs:
            sb.add(
                "IFCRELAGGREGATES",
                f"'{_ifc_guid()}'",
                owner_hist,
                "$",
                "$",
                storey,
                f"({','.join(space_refs)})",
            )

    if storey_refs:
        sb.add("IFCRELAGGREGATES", f"'{_ifc_guid()}'", owner_hist, "$", "$", building, f"({','.join(storey_refs)})")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(sb.render(out.name), encoding="utf-8")
    return out


def validate_ifc_step(ifc_path: str | Path) -> tuple[bool, list[str]]:
    """Validate STEP IFC4 file syntax, entity ID uniqueness, referential integrity, and core types."""
    text = Path(ifc_path).read_text(encoding="utf-8")
    errors: list[str] = []

    if not text.startswith("ISO-10303-21;"):
        errors.append("Missing ISO-10303-21; header.")
    if "FILE_SCHEMA(('IFC4'));" not in text:
        errors.append("Missing FILE_SCHEMA(('IFC4')).")
    if not text.rstrip().endswith("END-ISO-10303-21;"):
        errors.append("Missing END-ISO-10303-21; footer.")

    defined_ids: set[str] = set()
    entity_types: set[str] = set()
    referenced_ids: set[str] = set()

    def_pat = re.compile(r"^(#\d+)\s*=\s*(IFC[A-Z0-9_]+)\((.*)\);$")
    ref_pat = re.compile(r"#\d+")

    for lineno, line in enumerate(text.splitlines(), start=1):
        line_s = line.strip()
        if not line_s.startswith("#"):
            continue
        m = def_pat.match(line_s)
        if not m:
            errors.append(f"Line {lineno}: invalid STEP entity syntax: {line_s[:60]}")
            continue
        eid, etype, args_str = m.groups()
        if eid in defined_ids:
            errors.append(f"Duplicate entity ID {eid} at line {lineno}.")
        defined_ids.add(eid)
        entity_types.add(etype)
        # Strip quoted strings before scanning #refs
        no_str = re.sub(r"'[^']*'", "", args_str)
        for ref in ref_pat.findall(no_str):
            referenced_ids.add(ref)

    missing_refs = sorted(referenced_ids - defined_ids)
    if missing_refs:
        errors.append(f"Dangling STEP references: {missing_refs[:10]}")

    for required in (
        "IFCPROJECT",
        "IFCBUILDINGSTOREY",
        "IFCSLAB",
        "IFCWALLSTANDARDCASE",
        "IFCFURNISHINGELEMENT",
    ):
        if required not in entity_types:
            errors.append(f"Missing required IFC4 entity type: {required}")

    return (len(errors) == 0, errors)
