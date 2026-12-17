from __future__ import annotations

from dataclasses import replace

from ..core.models import FixtureSpec, Opening, Room, ScoredLayout
from ..scoring.criteria import evaluate_room_layout
from .floorplan_cpsat import SolvedFloorplan
from .interior_solver import SolverMode, optimize_room
from .openings import shared_wall_segment


def optimize_doors_with_furniture(
    floorplan: SolvedFloorplan,
    rooms_by_id: dict[str, Room],
    fixtures_by_room: dict[str, list[FixtureSpec]],
    room_layouts: dict[str, list[ScoredLayout]],
    mode: SolverMode = "fast",
    interior_step_m: float = 0.20,
    room_top_k: int = 3,
    room_id_map: dict[str, str] | None = None,
) -> tuple[dict[str, Room], dict[str, list[ScoredLayout]], list[str]]:
    """Jointly optimize interior door offsets (and sliding options) with both rooms' furniture layouts.

    Creates a micro->openings feedback loop: shifts each shared door along its wall (start/mid/end)
    and tests sliding-door conversion in tight rooms, keeping positions that increase the combined
    interior score of both connected rooms while maintaining exact wall synchronization.
    """
    id_map = room_id_map or {sr.spec.id: sr.spec.id for sr in floorplan.rooms}
    sr_by_uid = {id_map[sr.spec.id]: sr for sr in floorplan.rooms if sr.spec.id in id_map}
    updated_rooms = dict(rooms_by_id)
    updated_layouts = dict(room_layouts)
    notes: list[str] = []

    processed_pairs: set[tuple[str, str]] = set()

    for uid_a, rm_a in list(updated_rooms.items()):
        sr_a = sr_by_uid.get(uid_a)
        if sr_a is None:
            continue

        for op_idx_a, op_a in enumerate(rm_a.openings):
            if op_a.kind not in ("door", "sliding_door") or op_a.is_exterior or not op_a.target_room_id:
                continue
            uid_b = id_map.get(op_a.target_room_id, op_a.target_room_id)
            if uid_b not in updated_rooms or uid_b not in sr_by_uid:
                continue

            pair_key = (min(uid_a, uid_b), max(uid_a, uid_b))
            if pair_key in processed_pairs:
                continue
            processed_pairs.add(pair_key)

            rm_b = updated_rooms[uid_b]
            sr_b = sr_by_uid[uid_b]
            contact = shared_wall_segment(sr_a, sr_b)
            if not contact:
                continue
            wall_a, off_a_start, wall_b, off_b_start, shared_len = contact
            if shared_len < op_a.width + 0.50:
                continue

            # Find corresponding opening index in room_b
            op_idx_b = next(
                (
                    idx
                    for idx, ob in enumerate(rm_b.openings)
                    if ob.wall == wall_b
                    and ob.kind in ("door", "sliding_door")
                    and ob.target_room_id == sr_a.spec.id
                ),
                None,
            )
            if op_idx_b is None:
                continue
            op_b = rm_b.openings[op_idx_b]

            fixs_a = fixtures_by_room.get(uid_a, [])
            fixs_b = fixtures_by_room.get(uid_b, [])
            if not fixs_a and not fixs_b:
                continue

            has_a = bool(updated_layouts.get(uid_a))
            has_b = bool(updated_layouts.get(uid_b))
            cur_a_ok = updated_layouts[uid_a][0].circulation_ok if (has_a or not fixs_a) else False
            cur_b_ok = updated_layouts[uid_b][0].circulation_ok if (has_b or not fixs_b) else False
            cur_score_a = updated_layouts[uid_a][0].total_score if has_a else (80.0 if not fixs_a else 0.0)
            cur_score_b = updated_layouts[uid_b][0].total_score if has_b else (80.0 if not fixs_b else 0.0)
            # Fast-skip already well-performing & unobstructed room pairs to keep exploration snappy
            skip_thresh = 78.0 if mode == "fast" else 86.0
            if cur_a_ok and cur_b_ok and cur_score_a >= skip_thresh and cur_score_b >= skip_thresh:
                continue

            best_combined = cur_score_a + cur_score_b
            best_state: tuple[Room, Room, list[ScoredLayout], list[ScoredLayout], str] | None = None

            door_w = op_a.width
            margin_min = 0.15
            max_rel = max(margin_min, round(shared_len - door_w - margin_min, 3))
            mid_rel = round((shared_len - door_w) / 2.0, 3)

            candidate_rel_offsets = []
            raw_rels = (margin_min, max_rel) if (mode == "fast" and cur_a_ok and cur_b_ok) else (margin_min, mid_rel, max_rel)
            for rel in raw_rels:
                if all(abs(rel - prev) > 0.35 for prev in candidate_rel_offsets):
                    candidate_rel_offsets.append(rel)

            # Candidate swing styles (keep current + sliding only if compact or obstructed)
            swing_options: list[tuple[str, str, str]] = [
                (op_a.kind, op_a.swing, op_b.swing),
            ]
            if op_a.kind == "door" and (
                not cur_a_ok or not cur_b_ok or min(rm_a.width, rm_a.height) <= 2.8 or min(rm_b.width, rm_b.height) <= 2.8
            ):
                swing_options.append(("sliding_door", "sliding", "sliding"))

            search_mode: SolverMode = "fast"
            search_step = max(0.20, interior_step_m)

            for rel in candidate_rel_offsets:
                new_off_a = round(off_a_start + rel, 3)
                new_off_b = round(off_b_start + rel, 3)
                for k_str, sw_a, sw_b in swing_options:
                    if (
                        abs(new_off_a - op_a.offset) < 0.05
                        and k_str == op_a.kind
                    ):
                        continue

                    new_op_a = replace(op_a, kind=k_str, offset=new_off_a, swing=sw_a)  # type: ignore[arg-type]
                    new_op_b = replace(op_b, kind=k_str, offset=new_off_b, swing=sw_b)  # type: ignore[arg-type]
                    ops_a = list(rm_a.openings)
                    ops_a[op_idx_a] = new_op_a
                    ops_b = list(rm_b.openings)
                    ops_b[op_idx_b] = new_op_b

                    cand_rm_a = replace(rm_a, openings=ops_a)
                    cand_rm_b = replace(rm_b, openings=ops_b)

                    lays_a = (
                        optimize_room(cand_rm_a, fixs_a, mode=search_mode, step_m=search_step, top_k=1, score_fn=evaluate_room_layout)
                        if fixs_a
                        else updated_layouts.get(uid_a, [])
                    )
                    lays_b = (
                        optimize_room(cand_rm_b, fixs_b, mode=search_mode, step_m=search_step, top_k=1, score_fn=evaluate_room_layout)
                        if fixs_b
                        else updated_layouts.get(uid_b, [])
                    )
                    if (fixs_a and not lays_a) or (fixs_b and not lays_b):
                        continue

                    sc_a = lays_a[0].total_score if lays_a else 80.0
                    sc_b = lays_b[0].total_score if lays_b else 80.0
                    circ_bonus = (10.0 if (not lays_a or lays_a[0].circulation_ok) and (not lays_b or lays_b[0].circulation_ok) else -30.0)
                    comb = sc_a + sc_b + circ_bonus

                    if comb > best_combined + 0.8:
                        best_combined = comb
                        desc = f"{sr_a.spec.id}<->{sr_b.spec.id} ({k_str} @ +{rel:.2f}m: {sc_a + sc_b:.1f} vs {cur_score_a + cur_score_b:.1f})"
                        best_state = (cand_rm_a, cand_rm_b, lays_a, lays_b, desc)

            if best_state is not None:
                cand_rm_a, cand_rm_b, _, _, desc = best_state
                # Re-run at requested mode/top_k for final winning door placement
                final_a = (
                    optimize_room(cand_rm_a, fixs_a, mode=mode, step_m=interior_step_m, top_k=room_top_k, score_fn=evaluate_room_layout)
                    if fixs_a
                    else updated_layouts.get(uid_a, [])
                )
                final_b = (
                    optimize_room(cand_rm_b, fixs_b, mode=mode, step_m=interior_step_m, top_k=room_top_k, score_fn=evaluate_room_layout)
                    if fixs_b
                    else updated_layouts.get(uid_b, [])
                )
                updated_rooms[uid_a] = cand_rm_a
                updated_rooms[uid_b] = cand_rm_b
                if final_a:
                    updated_layouts[uid_a] = final_a
                if final_b:
                    updated_layouts[uid_b] = final_b
                notes.append(desc)
                # Update rm_a reference for remaining openings on rm_a
                rm_a = cand_rm_a

    return updated_rooms, updated_layouts, notes
