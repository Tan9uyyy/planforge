from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

DOMAIN_KEYS: tuple[str, ...] = (
    "ergonomics",
    "circulation",
    "bioclimatic",
    "technical",
    "acoustics",
    "compliance",
    "cost",
    "adaptability",
    "spatial",
)


@dataclass(frozen=True)
class WeightProfile:
    id: str
    label: str
    description: str
    domain_weights: dict[str, float]
    criterion_weights: dict[str, float] = field(default_factory=dict)
    pmr_required: bool = False
    target_budget_eur: float | None = None
    prefer_open_kitchen: bool = True
    isolate_master_suite: bool = False
    min_passage_width_m: float = 0.85


def normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    """Normalize positive domain weights so they sum to 1.0."""
    cleaned = {k: max(0.0, float(weights.get(k, 0.0))) for k in DOMAIN_KEYS}
    total = sum(cleaned.values())
    if total <= 1e-9:
        uniform = round(1.0 / len(DOMAIN_KEYS), 6)
        return {k: uniform for k in DOMAIN_KEYS}
    return {k: round(v / total, 6) for k, v in cleaned.items()}


PROFILE_CATALOG: dict[str, WeightProfile] = {
    "balanced": WeightProfile(
        id="balanced",
        label="Équilibré (Généraliste)",
        description="Compromis équilibré entre ergonomie, lumière naturelle, budget, acoustique et normes.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.16,
                "circulation": 0.14,
                "bioclimatic": 0.14,
                "technical": 0.10,
                "acoustics": 0.11,
                "compliance": 0.12,
                "cost": 0.10,
                "adaptability": 0.05,
                "spatial": 0.08,
            }
        ),
    ),
    "bioclimatic_re2020": WeightProfile(
        id="bioclimatic_re2020",
        label="Bioclimatique & RE2020",
        description="Maximise le solaire passif Sud, la compacité thermique, la ventilation traversante et les réseaux courts.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.11,
                "circulation": 0.09,
                "bioclimatic": 0.34,
                "technical": 0.14,
                "acoustics": 0.07,
                "compliance": 0.10,
                "cost": 0.07,
                "adaptability": 0.03,
                "spatial": 0.05,
            }
        ),
    ),
    "budget_optimizer": WeightProfile(
        id="budget_optimizer",
        label="Maîtrise du Budget",
        description="Minimise le coût de construction au m², la complexité structurelle, la surface de couloir et la longueur des réseaux.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.11,
                "circulation": 0.12,
                "bioclimatic": 0.10,
                "technical": 0.18,
                "acoustics": 0.06,
                "compliance": 0.10,
                "cost": 0.25,
                "adaptability": 0.04,
                "spatial": 0.04,
            }
        ),
    ),
    "family_life": WeightProfile(
        id="family_life",
        label="Vie de Famille",
        description="Privilégie l'ergonomie quotidienne, les rangements, les circulations fluides et la séparation acoustique jour/nuit.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.22,
                "circulation": 0.16,
                "bioclimatic": 0.11,
                "technical": 0.07,
                "acoustics": 0.17,
                "compliance": 0.10,
                "cost": 0.06,
                "adaptability": 0.05,
                "spatial": 0.06,
            }
        ),
        isolate_master_suite=True,
    ),
    "pmr_aging_in_place": WeightProfile(
        id="pmr_aging_in_place",
        label="Accessibilité PMR & Évolutif",
        description="Exige cercles de giration 1.50m, passages >= 0.90m, chambre + SDB au RDC et modularité future.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.15,
                "circulation": 0.20,
                "bioclimatic": 0.09,
                "technical": 0.06,
                "acoustics": 0.07,
                "compliance": 0.24,
                "cost": 0.04,
                "adaptability": 0.11,
                "spatial": 0.04,
            }
        ),
        pmr_required=True,
        min_passage_width_m=0.90,
    ),
    "architect_luxury": WeightProfile(
        id="architect_luxury",
        label="Qualité Architecturale & Espace",
        description="Valorise les proportions harmonieuses, les vues longues, la luminosité et l'intimité des suites.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.16,
                "circulation": 0.11,
                "bioclimatic": 0.16,
                "technical": 0.05,
                "acoustics": 0.14,
                "compliance": 0.08,
                "cost": 0.02,
                "adaptability": 0.07,
                "spatial": 0.21,
            }
        ),
        isolate_master_suite=True,
    ),
    "remote_work": WeightProfile(
        id="remote_work",
        label="Télétravail & Calme",
        description="Met l'accent sur l'isolation acoustique, le confort lumineux des bureaux/plans de travail et la modularité.",
        domain_weights=normalize_weights(
            {
                "ergonomics": 0.18,
                "circulation": 0.10,
                "bioclimatic": 0.15,
                "technical": 0.09,
                "acoustics": 0.22,
                "compliance": 0.10,
                "cost": 0.05,
                "adaptability": 0.06,
                "spatial": 0.05,
            }
        ),
    ),
}


def get_profile(
    name: str = "balanced",
    overrides: dict[str, Any] | None = None,
) -> WeightProfile:
    """Retrieve a preset WeightProfile and optionally apply custom overrides."""
    base = PROFILE_CATALOG.get(name)
    if base is None:
        raise KeyError(
            f"Unknown weight profile '{name}'. Available: {sorted(PROFILE_CATALOG.keys())}"
        )
    if not overrides:
        return base

    merged_domains = dict(base.domain_weights)
    if "domain_weights" in overrides and isinstance(overrides["domain_weights"], dict):
        merged_domains.update(overrides["domain_weights"])
    merged_domains = normalize_weights(merged_domains)

    merged_criteria = dict(base.criterion_weights)
    if "criterion_weights" in overrides and isinstance(overrides["criterion_weights"], dict):
        merged_criteria.update(overrides["criterion_weights"])

    kwargs: dict[str, Any] = {
        "domain_weights": merged_domains,
        "criterion_weights": merged_criteria,
    }
    for attr in (
        "pmr_required",
        "target_budget_eur",
        "prefer_open_kitchen",
        "isolate_master_suite",
        "min_passage_width_m",
    ):
        if attr in overrides:
            kwargs[attr] = overrides[attr]

    return replace(base, **kwargs)
