from __future__ import annotations
from ..core.geometry import euclidean_dist, manhattan_dist
from ..core.models import PlacedFixture, Room, ScoredLayout


def score_kitchen_layout(room: Room, placements: list[PlacedFixture]) -> ScoredLayout:
    by_id = {p.spec.id: p for p in placements}

    # 1. Triangle d'activité (Évier - Plaques - Frigo) : idéal ~4.5 m
    p_sink = by_id["evier"].body.center
    p_cook = by_id["cuisson"].body.center
    p_fridge = by_id["frigo"].body.center
    perimeter = (
        euclidean_dist(p_sink, p_cook)
        + euclidean_dist(p_cook, p_fridge)
        + euclidean_dist(p_fridge, p_sink)
    )
    score_triangle = max(0.0, 100.0 - abs(perimeter - 4.5) * 22.0)

    # 2. Proximité gaine technique eau (minimiser les longueurs EF/ECS/PVC)
    water_risers = [u for u in room.utilities if u.kind == "water_riser"]
    if water_risers:
        dist_water = min(manhattan_dist(p_sink, (u.x, u.y)) for u in water_risers)
        score_plumbing = max(0.0, 100.0 - dist_water * 20.0)
    else:
        score_plumbing = 50.0

    # 3. Lumière naturelle sur le plan de préparation ou l'évier
    windows = [op for op in room.openings if op.kind == "window"]
    if windows:
        w = windows[0]
        win_center = (
            (w.offset + w.width / 2, 0.0) if w.wall == "north"
            else (w.offset + w.width / 2, room.height) if w.wall == "south"
            else (0.0, w.offset + w.width / 2) if w.wall == "west"
            else (room.width, w.offset + w.width / 2)
        )
        p_prep = by_id["plan_travail"].body.center
        best_win_dist = min(euclidean_dist(p_sink, win_center), euclidean_dist(p_prep, win_center))
        score_light = max(0.0, 100.0 - best_win_dist * 22.0)
    else:
        score_light = 50.0

    # 4. Ergonomie de préparation (plan de travail proche de la cuisson et de l'évier)
    p_prep = by_id["plan_travail"].body.center
    dist_prep = (euclidean_dist(p_prep, p_sink) + euclidean_dist(p_prep, p_cook)) / 2.0
    score_ergo = max(0.0, 100.0 - max(0.0, dist_prep - 1.1) * 35.0)

    weights = {
        "triangle_activite": 0.35,
        "reseau_plomberie": 0.30,
        "lumiere_naturelle": 0.20,
        "ergonomie_prep": 0.15,
    }
    breakdown = {
        "triangle_activite": round(score_triangle, 1),
        "reseau_plomberie": round(score_plumbing, 1),
        "lumiere_naturelle": round(score_light, 1),
        "ergonomie_prep": round(score_ergo, 1),
    }
    total = sum(breakdown[k] * weights[k] for k in weights)
    return ScoredLayout(placements=placements, total_score=round(total, 1), breakdown=breakdown)


def score_any_room(room: Room, placements: list[PlacedFixture]) -> ScoredLayout:
    """Bridge to the full 15-criterion room evaluator in planforge.scoring."""
    from ..scoring.criteria import evaluate_room_layout

    return evaluate_room_layout(room, placements)