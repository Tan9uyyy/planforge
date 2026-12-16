from __future__ import annotations

from dataclasses import dataclass, field

from ..catalog.profiles import DOMAIN_KEYS, WeightProfile, get_profile
from ..core.geometry import euclidean_dist
from ..core.models import CriterionScore, PlacedFixture, Room, ScoredLayout, SiteSpec
from ..rules.accessibility import HouseAccessibilityAudit, audit_house_accessibility
from ..rules.bioclimatic import BioclimaticAudit, audit_house_bioclimatic
from ..rules.ergonomics import audit_room_ergonomics
from ..rules.nfc15100 import HouseElectricalSchedule, compile_house_electrical_panel, generate_room_electrical_plan
from ..rules.plu import PLUAudit, audit_site_plu
from ..rules.plumbing import HousePlumbingReport, compile_house_plumbing_plan, generate_room_plumbing_plan
from ..rules.structure import StructuralAudit, audit_house_structure
from ..rules.thermal_re2020 import ThermalRE2020Audit, audit_house_thermal_re2020
from ..solver.multi_story import SolvedHouse
from ..solver.openings import shared_wall_segment
from .cost_estimator import CostBreakdown, estimate_house_cost


@dataclass
class ScoredHouse:
    variant_id: str
    footprint_label: str
    house: SolvedHouse
    rooms_by_id: dict[str, Room]
    room_layouts: dict[str, list[ScoredLayout]] = field(default_factory=dict)
    selected_layout_idx: dict[str, int] = field(default_factory=dict)
    electrical_schedule: HouseElectricalSchedule | None = None
    plumbing_report: HousePlumbingReport | None = None
    accessibility_audit: HouseAccessibilityAudit | None = None
    bioclimatic_audit: BioclimaticAudit | None = None
    plu_audit: PLUAudit | None = None
    structural_audit: StructuralAudit | None = None
    thermal_audit: ThermalRE2020Audit | None = None
    cost_breakdown: CostBreakdown | None = None
    criteria: list[CriterionScore] = field(default_factory=list)
    domain_scores: dict[str, float] = field(default_factory=dict)
    total_score: float = 0.0
    pareto_optimal: bool = False

    def active_placements(self) -> dict[str, list[PlacedFixture]]:
        out: dict[str, list[PlacedFixture]] = {}
        for rid, layouts in self.room_layouts.items():
            idx = self.selected_layout_idx.get(rid, 0)
            if layouts and 0 <= idx < len(layouts):
                out[rid] = layouts[idx].placements
            else:
                out[rid] = []
        return out


def _clamp(val: float) -> float:
    return round(max(0.0, min(100.0, val)), 1)


def _compute_weighted_totals(
    criteria: list[CriterionScore],
    profile: WeightProfile,
) -> tuple[dict[str, float], float]:
    by_domain: dict[str, list[CriterionScore]] = {d: [] for d in DOMAIN_KEYS}
    for c in criteria:
        if c.domain in by_domain:
            by_domain[c.domain].append(c)

    domain_scores: dict[str, float] = {}
    for d in DOMAIN_KEYS:
        items = by_domain[d]
        if not items:
            domain_scores[d] = 75.0
            continue
        w_sum = 0.0
        v_sum = 0.0
        for c in items:
            cw = profile.criterion_weights.get(c.criterion_id, c.weight)
            w_sum += cw
            v_sum += c.score * cw
        domain_scores[d] = round(v_sum / max(1e-9, w_sum), 1)

    total = sum(domain_scores[d] * profile.domain_weights.get(d, 0.0) for d in DOMAIN_KEYS)
    return domain_scores, round(total, 1)


def evaluate_house(
    variant_id: str,
    footprint_label: str,
    house: SolvedHouse,
    rooms_by_id: dict[str, Room],
    room_layouts: dict[str, list[ScoredLayout]],
    profile: WeightProfile | None = None,
    selected_layout_idx: dict[str, int] | None = None,
    site: SiteSpec | None = None,
) -> ScoredHouse:
    """Evaluate a complete house across 42 criteria spanning 9 domains."""
    prof = profile or get_profile("balanced")
    sel_idx = dict(selected_layout_idx or {rid: 0 for rid in rooms_by_id})
    placements_by_room: dict[str, list[PlacedFixture]] = {}
    active_scored: dict[str, ScoredLayout] = {}

    for rid, rm in rooms_by_id.items():
        layouts = room_layouts.get(rid, [])
        idx = sel_idx.get(rid, 0)
        if layouts and 0 <= idx < len(layouts):
            active_scored[rid] = layouts[idx]
            placements_by_room[rid] = layouts[idx].placements
        else:
            placements_by_room[rid] = []

    # 1. Run domain compliance & engineering audits
    elec_plans = {}
    plumb_plans = {}
    ergo_audits = {}
    panel_room = next((r for r in rooms_by_id.values() if any(u.kind == "electrical_panel" for u in r.utilities)), None)
    all_solved_rooms = {sr.spec.id: sr for fp in house.floors for sr in fp.rooms}
    panel_global = all_solved_rooms[panel_room.id].rect.center if panel_room and panel_room.id in all_solved_rooms else (0.0, 0.0)

    for rid, rm in rooms_by_id.items():
        p_dist = (
            euclidean_dist(panel_global, all_solved_rooms[rid].rect.center)
            if rid in all_solved_rooms
            else 3.0
        )
        elec_plans[rid] = generate_room_electrical_plan(rm, placements_by_room[rid], panel_distance_m=p_dist)
        plumb_plans[rid] = generate_room_plumbing_plan(rm, placements_by_room[rid])
        ergo_audits[rid] = audit_room_ergonomics(rm, placements_by_room[rid])

    elec_schedule = compile_house_electrical_panel(elec_plans)
    wet_span = sum(fp.wet_cluster_span_m for fp in house.floors)
    plumb_report = compile_house_plumbing_plan(plumb_plans, wet_cluster_span_m=wet_span, wet_vertical_alignment_m=house.wet_vertical_alignment_m)
    eff_site = site or SiteSpec()
    pmr_audit = audit_house_accessibility([(rooms_by_id[rid], placements_by_room[rid]) for rid in rooms_by_id], pmr_required=prof.pmr_required)
    bio_audit = audit_house_bioclimatic(house.floors, rooms_by_id, placements_by_room)
    plu_audit = audit_site_plu(eff_site, house.floors) if house.floors else None
    struct_audit = audit_house_structure(house, rooms_by_id=rooms_by_id)
    thermal_audit = audit_house_thermal_re2020(
        house.floors,
        rooms_by_id,
        climate_zone=eff_site.climate_zone,
        north_angle_deg=eff_site.north_angle_deg,
    )
    cost = estimate_house_cost(
        house.floors,
        rooms_by_id,
        placements_by_room,
        elec_schedule,
        plumb_report,
        structural_surcharge_eur=struct_audit.structural_surcharge_eur,
    )

    # Helper lookups
    all_sr_list = [sr for fp in house.floors for sr in fp.rooms]

    # --- BUILD 42 CRITERIA ACROSS 9 DOMAINS ---
    criteria: list[CriterionScore] = []

    # Domain 1: ERGONOMICS (5)
    room_ergo_scores = [a.score for a in ergo_audits.values()]
    c_ergo_avg = sum(room_ergo_scores) / len(room_ergo_scores) if room_ergo_scores else 80.0

    # Key functional links (kitchen<->living, kitchen<->utility, entry<->garage, bath<->bedrooms)
    link_dists: list[float] = []
    for a_id, b_id, ideal in (("sejour", "cuisine", 4.5), ("cuisine", "buanderie", 3.5), ("sdb", "chambre_1", 4.5), ("entree", "cuisine", 6.0)):
        if a_id in all_solved_rooms and b_id in all_solved_rooms:
            d = euclidean_dist(all_solved_rooms[a_id].rect.center, all_solved_rooms[b_id].rect.center)
            link_dists.append(max(0.0, 100.0 - max(0.0, d - ideal) * 14.0))
    c_func_links = sum(link_dists) / len(link_dists) if link_dists else 85.0

    area_devs: list[float] = []
    for sr in all_sr_list:
        tgt = getattr(sr.spec, "target_area_m2", None)
        if tgt is None:
            tgt = (sr.spec.min_area_m2 + sr.spec.max_area_m2) / 2.0
        area_devs.append(abs(sr.area_m2 - tgt) / max(1.0, tgt))
    avg_dev = sum(area_devs) / len(area_devs) if area_devs else 0.0
    c_area_adeq = _clamp(100.0 - avg_dev * 120.0)

    fit_rates = [
        len(placements_by_room[rid]) / max(1, len(placements_by_room[rid]))
        if active_scored.get(rid) is None or active_scored[rid].circulation_ok
        else 0.5
        for rid in rooms_by_id
    ]
    c_furn_fit = _clamp((sum(fit_rates) / max(1, len(fit_rates))) * 95.0)
    total_crevices = sum(a.dead_crevices_count for a in ergo_audits.values())
    c_crevices = _clamp(100.0 - total_crevices * 6.0)

    criteria.extend([
        CriterionScore("ergo_room_avg", "ergonomics", "Ergonomie intérieure moyenne", _clamp(c_ergo_avg), 0.30, round(c_ergo_avg, 1), "/100", "Moyenne des audits ergonomiques par pièce."),
        CriterionScore("ergo_functional_links", "ergonomics", "Proximité liens fonctionnels", _clamp(c_func_links), 0.25, round(c_func_links, 1), "/100", "Distance séjour-cuisine, cuisine-cellier, SDB-chambres."),
        CriterionScore("ergo_area_adequacy", "ergonomics", "Respect des surfaces cibles", c_area_adeq, 0.20, round(avg_dev * 100, 1), "% écart", "Écart moyen aux surfaces visées par pièce."),
        CriterionScore("ergo_furniture_fit", "ergonomics", "Accueil du mobilier souhaité", c_furn_fit, 0.15, round(c_furn_fit, 1), "/100", "Capacité des pièces à loger tous les objets sans gêne."),
        CriterionScore("ergo_crevices_free", "ergonomics", "Absence de fentes mortes", c_crevices, 0.10, total_crevices, "fentes", "Nombre d'interstices inutilisables (5–28 cm)."),
    ])

    # Domain 2: CIRCULATION (5)
    total_area = max(1.0, house.total_area_m2)
    circ_area = sum(sr.area_m2 for sr in all_sr_list if sr.spec.category == "circulation")
    circ_ratio = circ_area / total_area
    # Architectural sweet spot: 8% - 14%
    if 0.07 <= circ_ratio <= 0.14:
        c_circ_ratio = 98.0
    else:
        c_circ_ratio = _clamp(98.0 - abs(circ_ratio - 0.11) * 450.0)

    trips: list[float] = []
    entry_sr = next((sr for sr in all_sr_list if sr.spec.category == "circulation"), all_sr_list[0])
    if "cuisine" in all_solved_rooms:
        trips.append(euclidean_dist(entry_sr.rect.center, all_solved_rooms["cuisine"].rect.center))
    bed_srs = [sr for sr in all_sr_list if sr.spec.category == "bedroom"]
    wet_baths = [sr for sr in all_sr_list if sr.spec.id.startswith(("sdb", "sde", "wc"))]
    for b in bed_srs:
        if wet_baths:
            trips.append(min(euclidean_dist(b.rect.center, wb.rect.center) for wb in wet_baths))
    avg_trip = sum(trips) / len(trips) if trips else 4.0
    c_key_trips = _clamp(110.0 - avg_trip * 9.5)

    # Passthrough check: bedroom should only connect to circulation/sdb/dressing, not living room directly if avoidable
    passthrough_penalties = 0
    for rid, rm in rooms_by_id.items():
        if rm.room_type in ("bedroom", "bedroom_child"):
            targets = {op.target_room_id for op in rm.openings if op.target_room_id}
            if "sejour" in targets or "cuisine" in targets:
                passthrough_penalties += 1
    c_no_pass = _clamp(100.0 - passthrough_penalties * 25.0)

    min_pass_all = min((a.min_passage_m for a in pmr_audit.room_audits.values()), default=1.0)
    c_min_w = _clamp(40.0 + min_pass_all * 55.0)
    circ_ok_count = sum(1 for sl in active_scored.values() if sl.circulation_ok)
    c_conn = _clamp((circ_ok_count / max(1, len(active_scored))) * 100.0) if active_scored else 100.0

    criteria.extend([
        CriterionScore("circ_ratio", "circulation", "Efficacité surface de dégagement", c_circ_ratio, 0.25, round(circ_ratio * 100, 1), "%", "Part de l'entrée/couloirs (optimum 8–14%)."),
        CriterionScore("circ_key_trips", "circulation", "Courte distance trajets clés", c_key_trips, 0.25, round(avg_trip, 2), "m", "Trajets courses entrée→cuisine et nuit chambre→SDB."),
        CriterionScore("circ_no_passthrough", "circulation", "Zéro pièce commandée", c_no_pass, 0.20, passthrough_penalties, "conflits", "Chambres non traversantes depuis le séjour."),
        CriterionScore("circ_min_width", "circulation", "Largeur libre minimale", c_min_w, 0.15, round(min_pass_all, 2), "m", "Passage libre le plus étroit mesuré sur grille 10cm."),
        CriterionScore("circ_connectivity", "circulation", "Accessibilité BFS complète", c_conn, 0.15, f"{circ_ok_count}/{max(1, len(active_scored))}", "pièces", "Accès continu vérifié vers chaque objet."),
    ])

    # Domain 3: BIOCLIMATIC (9)
    daylight_scores = [c.score for sl in active_scored.values() for c in sl.criteria if c.criterion_id == "room_light"]
    c_day_work = sum(daylight_scores) / len(daylight_scores) if daylight_scores else 75.0
    criteria.extend([
        CriterionScore("bio_south_living", "bioclimatic", "Exposition Sud pièces de vie", bio_audit.details["s_south"], 0.18, round(bio_audit.south_living_ratio * 100, 0), "%", "Séjour et cuisine orientés au Sud."),
        CriterionScore("bio_east_bedrooms", "bioclimatic", "Exposition Est/Sud chambres", bio_audit.details["s_east"], 0.10, round(bio_audit.east_bedroom_ratio * 100, 0), "%", "Lumière matinale agréable sur les chambres."),
        CriterionScore("bio_north_buffers", "bioclimatic", "Zones tampons au Nord", bio_audit.details["s_north"], 0.08, round(bio_audit.north_buffer_ratio * 100, 0), "%", "Buanderie, garage, WC placés en tampon Nord."),
        CriterionScore("bio_glazing_ratio", "bioclimatic", "Ratio vitrage RE2020 (>= 1/6)", bio_audit.details["s_glazing"], 0.18, round(bio_audit.glazing_ratio * 100, 1), "%", "Surface vitrée totale / surface habitable."),
        CriterionScore("bio_compactness", "bioclimatic", "Compacité thermique (S/V)", bio_audit.details["s_compact"], 0.10, bio_audit.envelope_compactness_sv, "m⁻¹", "Ratio surface déperditive sur volume chauffé."),
        CriterionScore("bio_cross_ventilation", "bioclimatic", "Ventilation traversante", bio_audit.details["s_vent"], 0.08, round(bio_audit.cross_ventilation_ratio * 100, 0), "%", "Pièces principales avec double orientation."),
        CriterionScore("bio_daylight_work", "bioclimatic", "Lumière sur zones de travail", _clamp(c_day_work), 0.08, round(c_day_work, 1), "/100", "Éclairement naturel sur plans de travail & bureaux."),
        CriterionScore("bio_ubat_re2020", "bioclimatic", "Performance Ubat RE2020", thermal_audit.ubat_score, 0.10, thermal_audit.ubat_w_m2k, "W/m²K", f"Déperditions enveloppe ({thermal_audit.heating_kwh_m2:.0f} kWh/m²·an en zone {thermal_audit.climate_zone})."),
        CriterionScore("bio_summer_comfort_dh", "bioclimatic", "Confort d'été (DH RE2020)", thermal_audit.summer_comfort_score, 0.10, int(thermal_audit.summer_discomfort_dh), "°C·h", f"Degrés-heures d'inconfort estival (seuil <= 1250 °C·h en zone {thermal_audit.climate_zone})."),
    ])

    # Domain 4: TECHNICAL (4)
    c_wet_comp = _clamp(105.0 - wet_span * 6.5 - house.wet_vertical_alignment_m * 5.0)
    c_plumb_runs = plumb_report.score
    c_elec_eff = _clamp(105.0 - elec_schedule.total_cable_length_m * 0.28)
    vmc_span = wet_span * 0.8 + len(rooms_by_id) * 1.2
    c_vmc = _clamp(105.0 - vmc_span * 1.5)
    criteria.extend([
        CriterionScore("tech_wet_compactness", "technical", "Compacité du noyau humide", c_wet_comp, 0.30, round(wet_span, 2), "m", "Regroupement des pièces d'eau (EF/ECS/PVC)."),
        CriterionScore("tech_plumbing_runs", "technical", "Longueur réseaux & pentes PVC", c_plumb_runs, 0.30, plumb_report.total_supply_m + plumb_report.total_drain_m, "m", "Linéaire EF/ECS/PVC et conformité des pentes."),
        CriterionScore("tech_electrical_efficiency", "technical", "Sobriété câblage électrique", c_elec_eff, 0.25, elec_schedule.total_cable_length_m, "m", "Longueur totale des gaines ICTA depuis GTL."),
        CriterionScore("tech_vmc_compactness", "technical", "Compacité réseau VMC", c_vmc, 0.15, round(vmc_span, 1), "m", "Longueur estimée des gaines d'extraction."),
    ])

    # Domain 5: ACOUSTICS & PRIVACY (4)
    day_pts = [sr.rect.center for sr in all_sr_list if sr.spec.category == "living"]
    night_pts = [sr.rect.center for sr in all_sr_list if sr.spec.category == "bedroom"]
    if day_pts and night_pts:
        dn_dist = sum(euclidean_dist(d, n) for d in day_pts for n in night_pts) / (len(day_pts) * len(night_pts))
        c_dn_sep = _clamp(35.0 + dn_dist * 10.5)
    else:
        c_dn_sep = 80.0

    noisy_shared = 0
    for fp in house.floors:
        for i in range(len(fp.rooms)):
            for j in range(i + 1, len(fp.rooms)):
                ra, rb = fp.rooms[i], fp.rooms[j]
                cats = {ra.spec.category, rb.spec.category}
                ids = {ra.spec.id, rb.spec.id}
                if "bedroom" in cats and (
                    any("wc" in x or "garage" in x or "buand" in x for x in ids) or "living" in cats
                ):
                    if shared_wall_segment(ra, rb) is not None:
                        noisy_shared += 1 if "living" in cats else 2
    c_bed_walls = _clamp(100.0 - noisy_shared * 18.0)

    # Entry privacy: bedrooms/WC not opening directly on exterior front door sightline
    c_entry_priv = 92.0
    if "sejour" in all_solved_rooms and any(sr.spec.id == "wc" for sr in all_sr_list):
        wc_sr = next(sr for sr in all_sr_list if sr.spec.id == "wc")
        if shared_wall_segment(all_solved_rooms["sejour"], wc_sr) is not None:
            c_entry_priv -= 20.0
    c_suite = 90.0 if prof.isolate_master_suite and noisy_shared == 0 else 82.0
    criteria.extend([
        CriterionScore("acou_day_night_sep", "acoustics", "Séparation Jour / Nuit", c_dn_sep, 0.35, round(c_dn_sep, 1), "/100", "Éloignement entre pièces de vie et chambres."),
        CriterionScore("acou_bedroom_walls", "acoustics", "Isolation murs des chambres", c_bed_walls, 0.35, noisy_shared, "contacts", "Absence de mitoyenneté bruit (WC, garage, séjour)."),
        CriterionScore("acou_entry_privacy", "acoustics", "Intimité visuelle entrée", _clamp(c_entry_priv), 0.15, round(c_entry_priv, 1), "/100", "Préservation de l'intimité des pièces privées."),
        CriterionScore("acou_suite_isolation", "acoustics", "Calme suite / bureau", _clamp(c_suite), 0.15, round(c_suite, 1), "/100", "Indépendance acoustique de la chambre principale."),
    ])

    # Domain 6: COMPLIANCE & SAFETY (5)
    small_beds = sum(1 for sr in all_sr_list if sr.spec.category == "bedroom" and (sr.area_m2 < 9.0 or min(sr.rect.width, sr.rect.height) < 2.4))
    c_min_areas = _clamp(100.0 - small_beds * 25.0)
    c_safety = 95.0 if elec_schedule.compliant and plumb_report.compliant else 72.0
    plu_score = plu_audit.score if plu_audit else 95.0
    plu_raw = "Conforme" if (plu_audit is None or plu_audit.compliant) else f"{len(plu_audit.warnings)} alerte(s)"
    criteria.extend([
        CriterionScore("comp_nfc15100", "compliance", "Conformité NF C 15-100", elec_schedule.compliance_score, 0.30, "Conforme" if elec_schedule.compliant else f"{len(elec_schedule.warnings)} alerte(s)", "", "Quotas prises, différentiels 30mA et volumes SDB."),
        CriterionScore("comp_pmr", "compliance", "Accessibilité PMR", pmr_audit.overall_score, 0.25, "Conforme" if pmr_audit.compliant else f"{len(pmr_audit.issues)} point(s)", "", "Cercles Ø 1.50m, passages >= 0.90m et transferts."),
        CriterionScore("comp_min_areas", "compliance", "Surfaces minimales CCH", c_min_areas, 0.15, small_beds, "anomalies", "Chambres >= 9 m² et largeur >= 2.40 m."),
        CriterionScore("comp_safety", "compliance", "Sécurité incendie & technique", c_safety, 0.15, round(c_safety, 1), "/100", "Pentes gravitaires, séparation feu et circuits dédiés."),
        CriterionScore("comp_plu", "compliance", "Conformité PLU & Retraits", plu_score, 0.15, plu_raw, "", "Emprise CES, retraits limites séparatives et hauteur PLU."),
    ])

    # Domain 7: STRUCTURE & COST (4)
    budget = prof.target_budget_eur or (total_area * 2150.0)
    budget_ratio = cost.total_eur / max(1.0, budget)
    c_budget = _clamp(100.0 - max(0.0, budget_ratio - 0.85) * 140.0)
    c_cost_m2 = _clamp(125.0 - (cost.cost_per_m2_eur - 1500.0) / 16.0)
    max_span = struct_audit.max_clear_span_m
    void_count = sum(len(fp.footprint_voids) for fp in house.floors)
    c_struct = _clamp(98.0 - max(0.0, max_span - 5.0) * 12.0 - void_count * 8.0)
    criteria.extend([
        CriterionScore("cost_budget_fit", "cost", "Adéquation budget cible", c_budget, 0.40, int(cost.total_eur), "€", f"Budget estimé vs cible ({int(budget)} €)."),
        CriterionScore("cost_per_m2", "cost", "Coût au m² habitable", c_cost_m2, 0.30, int(cost.cost_per_m2_eur), "€/m²", "Ratio coût global de construction / m²."),
        CriterionScore("cost_structural_simplicity", "cost", "Simplicité structurelle", c_struct, 0.15, round(max_span, 1), "m portée", "Portées de plancher et géométrie de façade."),
        CriterionScore("cost_structural_loadpath", "cost", "Descente de charges & IPN", struct_audit.load_path_score, 0.15, int(round(struct_audit.vertical_wall_alignment_ratio * 100.0)), "% aplomb", f"Alignement R+1/RDC et {len(struct_audit.beams)} poutre(s) dimensionnée(s)."),
    ])

    # Domain 8: ADAPTABILITY (3)
    reversibles = sum(
        1
        for sr in all_sr_list
        if sr.spec.category in ("bedroom", "office") and sr.area_m2 >= 9.5 and sr.rect.aspect_ratio <= 2.0
    )
    c_revers = _clamp(60.0 + reversibles * 12.0)
    rdc_bed = any(sr.spec.category == "bedroom" and fp.floor_index == 0 for fp in house.floors[:1] for sr in fp.rooms)
    rdc_bath = any(sr.spec.category == "wet" and "sdb" in sr.spec.id and fp.floor_index == 0 for fp in house.floors[:1] for sr in fp.rooms)
    c_aging = 98.0 if (rdc_bed and rdc_bath) else (72.0 if (rdc_bed or rdc_bath) else 45.0)
    c_non_lb = _clamp(88.0 - (len(house.floors) - 1) * 8.0)
    criteria.extend([
        CriterionScore("adapt_room_reversibility", "adaptability", "Réversibilité bureau/chambre", c_revers, 0.35, reversibles, "pièces", "Pièces polyvalentes >= 9.5 m² bien proportionnées."),
        CriterionScore("adapt_aging_rdc", "adaptability", "Autonomie de plain-pied (RDC)", c_aging, 0.40, "Oui" if (rdc_bed and rdc_bath) else "Partiel", "", "Présence chambre + salle d'eau au RDC."),
        CriterionScore("adapt_non_loadbearing", "adaptability", "Potentiel de décloisonnement", c_non_lb, 0.25, round(c_non_lb, 1), "/100", "Facilité de modification des cloisons légères."),
    ])

    # Domain 9: SPATIAL QUALITY (3)
    ratios = [sr.rect.aspect_ratio for sr in all_sr_list if sr.spec.category != "circulation"]
    avg_ar = sum(ratios) / len(ratios) if ratios else 1.5
    c_prop = _clamp(115.0 - max(1.0, avg_ar) * 18.0)
    total_storage = sum(a.storage_linear_m for a in ergo_audits.values())
    c_stor_rat = _clamp(45.0 + (total_storage / max(1.0, total_area / 20.0)) * 35.0)
    living_sr = next((sr for sr in all_sr_list if sr.spec.category == "living"), None)
    max_view = max(living_sr.rect.width, living_sr.rect.height) if living_sr else 5.0
    c_views = _clamp(50.0 + max_view * 7.5)
    criteria.extend([
        CriterionScore("spat_proportions", "spatial", "Harmonie des proportions", c_prop, 0.35, round(avg_ar, 2), "ratio", "Ratio longueur/largeur moyen des pièces."),
        CriterionScore("spat_storage_ratio", "spatial", "Capacité de rangement globale", c_stor_rat, 0.35, round(total_storage, 1), "ml", "Linéaire total de placards, armoires et rayonnages."),
        CriterionScore("spat_openness_views", "spatial", "Profondeur de vue pièce de vie", c_views, 0.30, round(max_view, 1), "m", "Plus grande perspective intérieure continue."),
    ])

    domain_scores, total_score = _compute_weighted_totals(criteria, prof)

    return ScoredHouse(
        variant_id=variant_id,
        footprint_label=footprint_label,
        house=house,
        rooms_by_id=rooms_by_id,
        room_layouts=room_layouts,
        selected_layout_idx=sel_idx,
        electrical_schedule=elec_schedule,
        plumbing_report=plumb_report,
        accessibility_audit=pmr_audit,
        bioclimatic_audit=bio_audit,
        plu_audit=plu_audit,
        structural_audit=struct_audit,
        thermal_audit=thermal_audit,
        cost_breakdown=cost,
        criteria=criteria,
        domain_scores=domain_scores,
        total_score=total_score,
    )


def rerank_houses(
    houses: list[ScoredHouse],
    profile: WeightProfile,
) -> list[ScoredHouse]:
    """Recalculate weighted domain & global scores for a new WeightProfile without re-solving."""
    for sh in houses:
        domain_scores, total_score = _compute_weighted_totals(sh.criteria, profile)
        sh.domain_scores = domain_scores
        sh.total_score = total_score
    return sorted(houses, key=lambda h: h.total_score, reverse=True)
