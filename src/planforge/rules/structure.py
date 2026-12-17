from __future__ import annotations

from dataclasses import dataclass, field

from ..core.models import Room
from ..solver.floorplan_cpsat import SolvedFloorplan
from ..solver.multi_story import SolvedHouse


@dataclass
class BeamRecommendation:
    floor_index: int
    zone_id: str
    zone_label: str
    x1: float
    y1: float
    x2: float
    y2: float
    span_m: float
    kind: str  # "long_span_floor" | "open_concept_lintel" | "transfer_beam"
    profile: str
    bending_moment_knm: float
    estimated_cost_eur: float
    note: str


@dataclass
class StructuralAudit:
    max_clear_span_m: float
    long_span_count: int
    vertical_wall_alignment_ratio: float
    transfer_beam_count: int
    beams: list[BeamRecommendation] = field(default_factory=list)
    structural_surcharge_eur: float = 0.0
    load_path_score: float = 0.0
    warnings: list[str] = field(default_factory=list)
    details: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class _WallSeg:
    axis: str  # "h" (constant y) or "v" (constant x)
    coord: float
    start: float
    end: float

    @property
    def length(self) -> float:
        return max(0.0, self.end - self.start)


def _select_beam_profile(span_m: float, kind: str) -> tuple[str, float, float]:
    """Size steel/concrete beam using Eurocode ELU residential floor loads (G=5.0, Q=1.5 kN/m²)."""
    tributary_m = 3.8 if kind == "long_span_floor" else (3.0 if kind == "transfer_beam" else 2.5)
    g_kn_m2 = 5.0
    q_kn_m2 = 1.5
    q_elu_kn_m = (1.35 * g_kn_m2 + 1.5 * q_kn_m2) * tributary_m
    m_ed = round(q_elu_kn_m * (span_m ** 2) / 8.0, 1)

    if span_m <= 5.0 and m_ed <= 95.0:
        profile = "IPE 180"
        cost = 420.0 + span_m * 195.0
    elif span_m <= 5.8 and m_ed <= 145.0:
        profile = "HEA 160"
        cost = 520.0 + span_m * 265.0
    elif span_m <= 6.8 and m_ed <= 220.0:
        profile = "HEA 200"
        cost = 640.0 + span_m * 340.0
    else:
        profile = "HEA 240 / BA 20×40"
        cost = 780.0 + span_m * 435.0
    return profile, m_ed, round(cost, 0)


def _extract_interior_segments(fp: SolvedFloorplan) -> list[_WallSeg]:
    """Extract unique interior wall segments (>= 1.2 m) for load-path alignment checks."""
    raw: list[_WallSeg] = []
    eps = 0.08
    # Ignore virtual partitions inside a composite L/T corridor
    grouped_pairs: set[tuple[str, str]] = set()
    for ids in fp.composite_groups.values():
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                grouped_pairs.add((ids[i], ids[j]))
                grouped_pairs.add((ids[j], ids[i]))

    n = len(fp.rooms)
    for i in range(n):
        ra = fp.rooms[i]
        for j in range(i + 1, n):
            rb = fp.rooms[j]
            if (ra.spec.id, rb.spec.id) in grouped_pairs:
                continue
            # Shared vertical boundary
            for xa, xb in ((ra.rect.x2, rb.rect.x1), (ra.rect.x1, rb.rect.x2)):
                if abs(xa - xb) <= eps:
                    y1 = max(ra.rect.y1, rb.rect.y1)
                    y2 = min(ra.rect.y2, rb.rect.y2)
                    if y2 - y1 >= 1.2:
                        raw.append(_WallSeg("v", round((xa + xb) * 0.5, 3), round(y1, 3), round(y2, 3)))
            # Shared horizontal boundary
            for ya, yb in ((ra.rect.y2, rb.rect.y1), (ra.rect.y1, rb.rect.y2)):
                if abs(ya - yb) <= eps:
                    x1 = max(ra.rect.x1, rb.rect.x1)
                    x2 = min(ra.rect.x2, rb.rect.x2)
                    if x2 - x1 >= 1.2:
                        raw.append(_WallSeg("h", round((ya + yb) * 0.5, 3), round(x1, 3), round(x2, 3)))

    # Deduplicate overlapping segments on same axis & coord
    raw.sort(key=lambda s: (s.axis, round(s.coord, 2), s.start))
    merged: list[_WallSeg] = []
    for seg in raw:
        if (
            merged
            and merged[-1].axis == seg.axis
            and abs(merged[-1].coord - seg.coord) <= 0.12
            and seg.start <= merged[-1].end + 0.05
        ):
            merged[-1] = _WallSeg(
                seg.axis,
                round((merged[-1].coord + seg.coord) * 0.5, 3),
                merged[-1].start,
                max(merged[-1].end, seg.end),
            )
        else:
            merged.append(seg)
    return merged


def audit_house_structure(
    house: SolvedHouse,
    rooms_by_id: dict[str, Room] | None = None,
) -> StructuralAudit:
    """Analyze floor spans (> 5m), open-concept lintels, and R+1 vertical bearing wall load paths."""
    beams: list[BeamRecommendation] = []
    warnings: list[str] = []
    max_span = 0.0
    long_span_count = 0

    for fp in house.floors:
        seen_composite: set[str] = {
            sid for ids in fp.composite_groups.values() for sid in ids[1:]
        }
        for sr in fp.rooms:
            # Skip repeated span warnings for sub-segments of a narrow corridor
            if sr.spec.category == "circulation" and sr.spec.id in seen_composite:
                continue
            span_m = round(min(sr.rect.width, sr.rect.height), 2)
            max_span = max(max_span, span_m)
            if span_m > 5.0:
                long_span_count += 1
                profile, m_ed, cost = _select_beam_profile(span_m, "long_span_floor")
                if sr.rect.width >= sr.rect.height:
                    # Short span along Y at midpoint X
                    bx1 = bx2 = round(sr.rect.center[0], 2)
                    by1, by2 = round(sr.rect.y1, 2), round(sr.rect.y2, 2)
                else:
                    by1 = by2 = round(sr.rect.center[1], 2)
                    bx1, bx2 = round(sr.rect.x1, 2), round(sr.rect.x2, 2)
                beams.append(
                    BeamRecommendation(
                        floor_index=fp.floor_index,
                        zone_id=sr.spec.id,
                        zone_label=sr.spec.label,
                        x1=bx1,
                        y1=by1,
                        x2=bx2,
                        y2=by2,
                        span_m=span_m,
                        kind="long_span_floor",
                        profile=profile,
                        bending_moment_knm=m_ed,
                        estimated_cost_eur=cost,
                        note=f"Portée libre {span_m:.2f} m > 5.0 m dans {sr.spec.label} (ELU {m_ed:.0f} kNm).",
                    )
                )
                warnings.append(
                    f"RDC/Étage {fp.floor_index} — {sr.spec.label} : portée libre {span_m:.2f} m -> prévoir {profile}."
                )

        # Detect wide open-concept archways (>= 2.8m) needing reinforced lintels
        if rooms_by_id:
            checked_pairs: set[tuple[str, str]] = set()
            for sr in fp.rooms:
                rid = sr.spec.id if sr.spec.id in rooms_by_id else f"{sr.spec.id}_f{fp.floor_index}"
                room = rooms_by_id.get(rid)
                if room is None:
                    continue
                for op in room.openings:
                    target_id = op.target_room_id
                    if op.kind != "archway" or op.width < 2.8 or not target_id:
                        continue
                    pair: tuple[str, str] = (
                        (sr.spec.id, target_id) if sr.spec.id <= target_id else (target_id, sr.spec.id)
                    )
                    if pair in checked_pairs:
                        continue
                    checked_pairs.add(pair)
                    w_m = round(op.width, 2)
                    profile, m_ed, cost = _select_beam_profile(w_m, "open_concept_lintel")
                    if op.wall in ("north", "south"):
                        wy = sr.rect.y1 if op.wall == "north" else sr.rect.y2
                        x1 = round(sr.rect.x1 + max(0.0, op.offset), 2)
                        x2 = round(min(sr.rect.x2, x1 + w_m), 2)
                        y1 = y2 = round(wy, 2)
                    else:
                        wx = sr.rect.x1 if op.wall == "west" else sr.rect.x2
                        y1 = round(sr.rect.y1 + max(0.0, op.offset), 2)
                        y2 = round(min(sr.rect.y2, y1 + w_m), 2)
                        x1 = x2 = round(wx, 2)
                    beams.append(
                        BeamRecommendation(
                            floor_index=fp.floor_index,
                            zone_id=f"{pair[0]}__{pair[1]}",
                            zone_label=f"Ouverture {sr.spec.label}",
                            x1=x1,
                            y1=y1,
                            x2=x2,
                            y2=y2,
                            span_m=w_m,
                            kind="open_concept_lintel",
                            profile=profile,
                            bending_moment_knm=m_ed,
                            estimated_cost_eur=cost,
                            note=f"Linteau grande ouverture {w_m:.2f} m ({pair[0]} ↔ {pair[1]}).",
                        )
                    )

    # Multi-story vertical bearing wall alignment (R+1 over RDC)
    alignment_ratio = 1.0
    transfer_count = 0
    if len(house.floors) >= 2:
        segs_by_floor = [_extract_interior_segments(fp) for fp in house.floors]
        total_upper_len = 0.0
        aligned_upper_len = 0.0
        tol = 0.16

        for f_idx in range(1, len(house.floors)):
            below_fp = house.floors[f_idx - 1]
            below_segs = segs_by_floor[f_idx - 1]
            upper_segs = segs_by_floor[f_idx]
            for seg in upper_segs:
                if seg.length < 1.8:
                    continue
                total_upper_len += seg.length
                # Check alignment against floor-below interior walls OR outer perimeter walls
                covered = 0.0
                for b in below_segs:
                    if b.axis == seg.axis and abs(b.coord - seg.coord) <= tol:
                        ov = max(0.0, min(seg.end, b.end) - max(seg.start, b.start))
                        covered += ov
                # Also allow resting over perimeter boundaries of floor below
                if seg.axis == "v" and (abs(seg.coord - 0.0) <= tol or abs(seg.coord - below_fp.width_m) <= tol):
                    covered = seg.length
                elif seg.axis == "h" and (abs(seg.coord - 0.0) <= tol or abs(seg.coord - below_fp.height_m) <= tol):
                    covered = seg.length

                covered = min(seg.length, covered)
                aligned_upper_len += covered
                unaligned_len = seg.length - covered
                if unaligned_len >= 2.2:
                    transfer_count += 1
                    span = round(seg.length, 2)
                    profile, m_ed, cost = _select_beam_profile(span, "transfer_beam")
                    if seg.axis == "v":
                        bx1 = bx2 = round(seg.coord, 2)
                        by1, by2 = round(seg.start, 2), round(seg.end, 2)
                    else:
                        by1 = by2 = round(seg.coord, 2)
                        bx1, bx2 = round(seg.start, 2), round(seg.end, 2)
                    beams.append(
                        BeamRecommendation(
                            floor_index=f_idx - 1,
                            zone_id=f"transfer_f{f_idx}_{transfer_count}",
                            zone_label=f"Reprise cloison R+{f_idx}",
                            x1=bx1,
                            y1=by1,
                            x2=bx2,
                            y2=by2,
                            span_m=span,
                            kind="transfer_beam",
                            profile=profile,
                            bending_moment_knm=m_ed,
                            estimated_cost_eur=cost,
                            note=f"Poutre de reprise sous cloison R+{f_idx} ({unaligned_len:.1f} m sans refend dessous).",
                        )
                    )

        if total_upper_len > 0.1:
            alignment_ratio = round(min(1.0, aligned_upper_len / total_upper_len), 3)
        if transfer_count > 0:
            warnings.append(
                f"Descente de charges R+1 : {transfer_count} reprise(s) hors aplomb ({int(alignment_ratio * 100)}% aligné)."
            )

    void_count = sum(len(fp.footprint_voids) for fp in house.floors)
    surcharge = round(sum(b.estimated_cost_eur for b in beams), 0)

    raw_score = (
        96.0
        - max(0.0, max_span - 5.0) * 11.0
        - ((1.0 - alignment_ratio) * 28.0 if len(house.floors) >= 2 else 0.0)
        - transfer_count * 7.5
        - void_count * 4.5
    )
    score = round(max(0.0, min(100.0, raw_score)), 1)

    return StructuralAudit(
        max_clear_span_m=round(max_span, 2),
        long_span_count=long_span_count,
        vertical_wall_alignment_ratio=alignment_ratio,
        transfer_beam_count=transfer_count,
        beams=beams,
        structural_surcharge_eur=surcharge,
        load_path_score=score,
        warnings=warnings,
        details={
            "max_clear_span_m": round(max_span, 2),
            "vertical_wall_alignment_pct": round(alignment_ratio * 100.0, 1),
            "beam_count": float(len(beams)),
            "surcharge_eur": surcharge,
        },
    )
