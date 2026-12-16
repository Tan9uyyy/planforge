from __future__ import annotations

from dataclasses import replace
from typing import Literal

from ..core.models import FixtureSpec
from .fixtures import get_fixture

RoomTier = Literal["compact", "standard", "confort", "famille", "pmr"]

ROOM_TEMPLATES: dict[str, dict[str, list[str]]] = {
    "kitchen": {
        "compact": ["frigo", "evier", "cuisson", "plan_travail"],
        "standard": ["frigo", "evier", "lave_vaisselle", "cuisson", "plan_travail"],
        "confort": ["frigo", "evier_double", "lave_vaisselle", "cuisson", "four_colonne", "plan_travail", "ilot_central"],
        "famille": ["frigo_americain", "evier_double", "lave_vaisselle", "cuisson", "four_colonne", "plan_travail_grand", "ilot_central"],
        "pmr": ["frigo", "evier", "lave_vaisselle", "cuisson", "plan_travail"],
    },
    "living": {
        "compact": ["canape_3p", "table_basse", "meuble_tv", "table_manger_6"],
        "standard": ["canape_3p", "table_basse", "meuble_tv", "table_manger_6", "buffet"],
        "confort": ["canape_angle", "fauteuil", "table_basse", "meuble_tv", "bibliotheque", "table_manger_6", "buffet"],
        "famille": ["canape_angle", "fauteuil", "table_basse", "meuble_tv", "table_manger_8", "buffet", "poele_bois"],
        "pmr": ["canape_3p", "table_basse", "meuble_tv", "table_manger_6"],
    },
    "bedroom": {
        "compact": ["lit_140", "armoire_150"],
        "standard": ["lit_140", "chevet_g", "chevet_d", "armoire_150"],
        "confort": ["lit_160", "chevet_g", "chevet_d", "armoire_200", "commode"],
        "famille": ["lit_160", "chevet_g", "chevet_d", "armoire_200", "bureau_chambre"],
        "pmr": ["lit_140", "chevet_g", "armoire_150"],
    },
    "bedroom_child": {
        "compact": ["lit_90", "armoire_150"],
        "standard": ["lit_90", "bureau_chambre", "armoire_150"],
        "confort": ["lit_90", "bureau_chambre", "armoire_150", "commode"],
        "famille": ["lit_90", "bureau_chambre", "armoire_150"],
        "pmr": ["lit_90", "bureau_chambre", "armoire_150"],
    },
    "bathroom": {
        "compact": ["douche_90", "vasque_simple", "wc_suspendu"],
        "standard": ["douche_90", "vasque_simple", "seche_serviettes"],
        "confort": ["douche_italienne_140", "baignoire_170", "vasque_double", "seche_serviettes"],
        "famille": ["douche_italienne_140", "baignoire_170", "vasque_double", "seche_serviettes", "colonne_sdb"],
        "pmr": ["douche_italienne_140", "vasque_simple", "wc_suspendu", "seche_serviettes"],
    },
    "wc": {
        "compact": ["wc_suspendu"],
        "standard": ["wc_suspendu", "lave_mains"],
        "confort": ["wc_suspendu", "lave_mains"],
        "famille": ["wc_suspendu", "lave_mains"],
        "pmr": ["wc_suspendu", "lave_mains"],
    },
    "office": {
        "compact": ["bureau_140", "bibliotheque"],
        "standard": ["bureau_140", "chaise_bureau", "bibliotheque", "caisson_rangement"],
        "confort": ["bureau_angle", "chaise_bureau", "bibliotheque", "canape_convertible"],
        "famille": ["bureau_140", "chaise_bureau", "bibliotheque", "canape_convertible"],
        "pmr": ["bureau_140", "chaise_bureau", "bibliotheque"],
    },
    "utility": {
        "compact": ["lave_linge", "ballon_ecs", "etagere_cellier"],
        "standard": ["lave_linge", "seche_linge", "ballon_ecs", "etagere_cellier"],
        "confort": ["lave_linge", "seche_linge", "ballon_ecs", "pac_interieur", "congelateur", "etagere_cellier"],
        "famille": ["lave_linge", "seche_linge", "ballon_ecs", "congelateur", "evier_utilitaire", "etagere_cellier"],
        "pmr": ["lave_linge", "seche_linge", "ballon_ecs", "etagere_cellier"],
    },
    "circulation": {
        "compact": ["placard_entree"],
        "standard": ["placard_entree", "banc_entree"],
        "confort": ["placard_entree", "banc_entree", "console_entree"],
        "famille": ["placard_entree", "banc_entree"],
        "pmr": ["placard_entree"],
    },
    "garage": {
        "compact": ["voiture_standard", "etabli_garage"],
        "standard": ["voiture_standard", "etabli_garage", "rack_velos", "borne_irve"],
        "confort": ["voiture_suv", "etabli_garage", "rack_velos", "borne_irve"],
        "famille": ["voiture_suv", "etabli_garage", "rack_velos", "borne_irve"],
        "pmr": ["voiture_standard", "borne_irve"],
    },
}


def infer_room_type(room_id: str, category: str = "", label: str = "") -> str:
    """Infer normalized room_type from id, label, and category."""
    text = f"{room_id} {label}".lower()
    if any(k in text for k in ("cuis", "kitchen")):
        return "kitchen"
    if any(k in text for k in ("sejour", "salon", "living", "sam", "repas")):
        return "living"
    if any(k in text for k in ("wc", "toilet")):
        return "wc"
    if any(k in text for k in ("sdb", "sde", "bain", "eau", "bath", "douche")):
        return "bathroom"
    if any(k in text for k in ("buand", "cellier", "ling", "tech", "utility")):
        return "utility"
    if any(k in text for k in ("bureau", "office", "teletravail")):
        return "office"
    if any(k in text for k in ("garage", "atelier", "carport")):
        return "garage"
    if any(k in text for k in ("entree", "degag", "couloir", "hall", "palier", "circ")):
        return "circulation"
    if any(k in text for k in ("enfant", "ami", "chambre_2", "chambre_3", "ch_2", "ch_3")):
        return "bedroom_child"
    if any(k in text for k in ("chambre", "suite", "parent", "bed", "master")):
        return "bedroom"

    cat_map = {
        "living": "living",
        "bedroom": "bedroom",
        "wet": "bathroom",
        "circulation": "circulation",
        "utility": "utility",
    }
    return cat_map.get(category, "living")


def get_room_fixtures(
    room_type: str,
    tier: RoomTier = "standard",
    pmr: bool = False,
) -> list[FixtureSpec]:
    """Return a list of FixtureSpec tailored to the room_type and comfort tier."""
    effective_tier = "pmr" if pmr else tier
    bundle = ROOM_TEMPLATES.get(room_type, {})
    ids = bundle.get(effective_tier) or bundle.get("standard") or []
    specs = [get_fixture(fid) for fid in ids]
    if pmr:
        # Ensure minimum 0.90m frontal clearance on key fixtures for PMR comfort
        specs = [
            replace(s, clearance=max(s.clearance, 0.90)) if s.clearance < 0.90 else s
            for s in specs
        ]
    return specs


def default_adjacencies_for_rooms(room_ids: list[str]) -> list[dict[str, object]]:
    """Suggest sensible architectural adjacencies and acoustic separations from room IDs."""
    id_set = set(room_ids)
    rules: list[dict[str, object]] = []

    def add_if_both(a: str, b: str, relation: str = "required", min_w: float = 1.0, kind: str = "door") -> None:
        if a in id_set and b in id_set:
            rules.append(
                {
                    "room_a": a,
                    "room_b": b,
                    "min_shared_wall_m": min_w,
                    "relation": relation,
                    "connection_kind": kind,
                }
            )

    add_if_both("sejour", "cuisine", "required", 2.0, "archway")
    add_if_both("cuisine", "buanderie", "required", 1.0, "door")
    add_if_both("cuisine", "cellier", "required", 1.0, "door")
    add_if_both("sejour", "degagement", "required", 1.0, "door")
    add_if_both("sejour", "entree", "required", 1.2, "archway")
    add_if_both("entree", "degagement", "required", 1.0, "archway")
    add_if_both("entree", "garage", "preferred", 1.0, "door")

    circ = "degagement" if "degagement" in id_set else ("entree" if "entree" in id_set else "")
    if circ:
        for rid in room_ids:
            if rid.startswith(("chambre", "sdb", "sde", "wc", "bureau")):
                add_if_both(circ, rid, "required", 1.0, "door")

    # Acoustic separations
    for rid in room_ids:
        if rid.startswith("chambre"):
            add_if_both(rid, "wc", "forbidden", 0.0, "none")
            add_if_both(rid, "garage", "forbidden", 0.0, "none")

    return rules
