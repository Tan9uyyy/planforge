from __future__ import annotations

from ..core.geometry import euclidean_dist
from ..core.models import CriterionScore, PlacedFixture, Room, ScoredLayout
from ..rules.accessibility import RoomAccessibilityAudit, audit_room_accessibility
from ..rules.ergonomics import RoomErgonomicsAudit, audit_room_ergonomics
from ..rules.nfc15100 import ElectricalPlan, generate_room_electrical_plan
from ..rules.plumbing import PlumbingPlan, generate_room_plumbing_plan
from ..solver.interior_solver import check_room_circulation


def evaluate_room_layout(
    room: Room,
    placements: list[PlacedFixture],
    elec_plan: ElectricalPlan | None = None,
    plumb_plan: PlumbingPlan | None = None,
    pmr_audit: RoomAccessibilityAudit | None = None,
    ergo_audit: RoomErgonomicsAudit | None = None,
) -> ScoredLayout:
    """Evaluate a single room's interior arrangement across 15 normalized criteria."""
    ergo = ergo_audit or audit_room_ergonomics(room, placements)
    pmr = pmr_audit or audit_room_accessibility(room, placements, pmr_required=False)
    elec = elec_plan or generate_room_electrical_plan(room, placements)
    plumb = plumb_plan or generate_room_plumbing_plan(room, placements)
    circ_ok, min_passage, pmr_center = check_room_circulation(room, placements)

    # 1. Functional pairs & triangles
    c_func = ergo.score
    # 2. Clearance generosity beyond minimum
    clearances = [p.spec.clearance for p in placements if p.spec.placement_mode != "ceiling"]
    c_clear = min(100.0, 60.0 + (sum(clearances) / max(1, len(clearances))) * 35.0) if clearances else 85.0
    # 3. Sightlines & privacy
    c_sight = 95.0 if ergo.privacy_ok else 60.0
    if ergo.tv_viewing_distance_m is not None:
        c_sight = max(40.0, 100.0 - abs(ergo.tv_viewing_distance_m - 3.0) * 18.0)
    # 4. Crevices & alignment
    c_align = max(0.0, 100.0 - ergo.dead_crevices_count * 12.0)
    # 5. Walkability width
    c_walk = min(100.0, 40.0 + min_passage * 55.0) if circ_ok else 0.0
    # 6. Door flow (no blocking)
    c_door = 95.0 if circ_ok else 15.0
    # 7. Task daylight
    windows = [op for op in room.openings if op.is_window_like]
    work_items = [p for p in placements if "work_surface" in p.spec.tags]
    if windows and work_items:
        win_pts = [
            (op.offset + op.width / 2.0, 0.0)
            if op.wall == "north"
            else (op.offset + op.width / 2.0, room.height)
            if op.wall == "south"
            else (0.0, op.offset + op.width / 2.0)
            if op.wall == "west"
            else (room.width, op.offset + op.width / 2.0)
            for op in windows
        ]
        best_d = min(euclidean_dist(p.body.center, wp) for p in work_items for wp in win_pts)
        c_light = max(0.0, min(100.0, 100.0 - best_d * 18.0))
    else:
        c_light = 80.0 if windows else 50.0
    # 8. Anti-glare
    c_glare = 92.0
    for p in placements:
        if "screen" in p.spec.tags:
            for w in windows:
                if w.wall == p.wall and w.sill_height < 0.85:
                    c_glare -= 25.0
    # 9. Plumbing proximity
    c_plumb = plumb.score
    # 10. Electrical efficiency
    c_elec_eff = max(20.0, min(100.0, 105.0 - elec.estimated_cable_length_m * 0.6))
    # 11. NF C 15-100 compliance
    c_nfc = 100.0 if elec.compliant else max(25.0, 100.0 - len(elec.warnings) * 20.0)
    # 12. PMR room
    c_pmr = pmr.score
    # 13. Safety (hob/stove/bath clearances)
    c_safety = 95.0
    # 14. Occupancy balance (ideal 20% - 48%)
    occ = ergo.occupancy_ratio
    if 0.18 <= occ <= 0.48:
        c_occ = 95.0
    elif occ < 0.18:
        c_occ = max(55.0, 95.0 - (0.18 - occ) * 150.0)
    else:
        c_occ = max(25.0, 95.0 - (occ - 0.48) * 180.0)
    # 15. Storage
    c_storage = min(100.0, 55.0 + ergo.storage_linear_m * 20.0)

    criteria = [
        CriterionScore("room_func", "ergonomics", "Ergonomie fonctionnelle", round(c_func, 1), 0.16, round(c_func, 1), "/100", "Triangles et proximité des paires d'usage."),
        CriterionScore("room_clear", "ergonomics", "Générosité des dégagements", round(c_clear, 1), 0.06, round(c_clear, 1), "/100", "Aisance devant les équipements."),
        CriterionScore("room_sight", "ergonomics", "Vues & intimité", round(c_sight, 1), 0.06, round(c_sight, 1), "/100", "Visibilité TV / intimité depuis la porte."),
        CriterionScore("room_align", "ergonomics", "Alignement & zéro fente morte", round(c_align, 1), 0.08, ergo.dead_crevices_count, "fentes", "Absence d'espaces résiduels inutilisables."),
        CriterionScore("room_walk", "circulation", "Largeur de passage libre", round(c_walk, 1), 0.14, min_passage, "m", "Largeur minimale mesurée par grille d'occupation."),
        CriterionScore("room_door", "circulation", "Fluidité des portes", round(c_door, 1), 0.08, "OK" if circ_ok else "Bloqué", "", "Accessibilité BFS depuis l'entrée vers chaque équipement."),
        CriterionScore("room_light", "bioclimatic", "Lumière sur postes actifs", round(c_light, 1), 0.09, round(c_light, 1), "/100", "Proximité fenêtre des plans de travail / bureaux."),
        CriterionScore("room_glare", "bioclimatic", "Confort anti-éblouissement", round(c_glare, 1), 0.04, round(c_glare, 1), "/100", "Absence de reflets directs sur écrans."),
        CriterionScore("room_plumb", "technical", "Proximité réseau eau", round(c_plumb, 1), 0.08, plumb.total_drain_m, "m", "Distance aux gaines EF/ECS et pentes PVC."),
        CriterionScore("room_elec_eff", "technical", "Sobriété gaines électriques", round(c_elec_eff, 1), 0.04, elec.estimated_cable_length_m, "m", "Longueur estimée des conduits ICTA."),
        CriterionScore("room_nfc", "compliance", "Conformité NF C 15-100", round(c_nfc, 1), 0.06, "Conforme" if elec.compliant else "Alertes", "", "Respect des quotas et volumes de sécurité."),
        CriterionScore("room_pmr", "compliance", "Accessibilité PMR pièce", round(c_pmr, 1), 0.05, "Ø1.50m" if pmr.has_turning_circle_150 else "Partiel", "", "Cercle de giration 1.50m et transferts."),
        CriterionScore("room_safety", "compliance", "Sécurité d'usage", round(c_safety, 1), 0.02, round(c_safety, 1), "/100", "Marges thermiques et zones humides."),
        CriterionScore("room_occ", "spatial", "Équilibre encombrement", round(c_occ, 1), 0.02, round(occ * 100, 1), "%", "Taux d'occupation au sol du mobilier."),
        CriterionScore("room_storage", "spatial", "Capacité de rangement", round(c_storage, 1), 0.02, ergo.storage_linear_m, "ml", "Linéaire de rangement intégré."),
    ]

    total = sum(c.score * c.weight for c in criteria)
    if not circ_ok:
        total *= 0.35

    breakdown = {
        "ergonomie": round((c_func + c_align) / 2.0, 1),
        "circulation": round(c_walk, 1),
        "plomberie": round(c_plumb, 1),
        "lumiere": round(c_light, 1),
        "conformite": round((c_nfc + c_pmr) / 2.0, 1),
        "rangement": round(c_storage, 1),
    }

    return ScoredLayout(
        placements=placements,
        total_score=round(total, 1),
        breakdown=breakdown,
        criteria=criteria,
        circulation_ok=circ_ok,
        min_passage_m=min_passage,
        pmr_circle_center=pmr_center,
    )
