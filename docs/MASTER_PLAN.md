# Plan Directeur — PlanForge

> **Plateforme Open-Source de Conception Générative, Combinatoire et Multi-Critères de Plans de Maison**

---

## 1. Vision & Ambition

PlanForge a pour objectif de permettre à toute personne souhaitant concevoir ou faire construire sa maison de **modéliser son intention exacte**, d'**explorer systématiquement l'espace des combinaisons architecturales et d'aménagement intérieur**, et d'**évaluer objectivement chaque solution sur plus de 35 critères** dont les poids s'adaptent dynamiquement au profil du porteur de projet.

Contrairement aux outils de dessin 2D manuels (où l'on dessine une seule idée figée) ou aux générateurs d'images IA (qui ignorent les cotes réelles, les débattements, la plomberie et les normes), PlanForge repose sur :
1. **Une géométrie vectorielle exacte** et une grille d'occupation haute résolution pour prouver l'accessibilité et l'absence de collisions.
2. **Un solveur hiérarchique à deux niveaux** :
   - **Macro-Solver (Enveloppe & Pièces)** : explore les formes (rectangle, L, U, T), les étages (plain-pied, R+1, R+2) et génère des variantes topologiques diversifiées.
   - **Micro-Solver (Objets & Espacements par Pièce)** : teste toutes les combinaisons d'orientation, de placement (mural, angle, îlot, libre) et d'espacement fin (`0.05m`–`0.15m`) dans **chaque pièce**.
3. **Des moteurs réglementaires et techniques** (NF C 15-100 toutes pièces + volumes SDB, plomberie EF/ECS/PVC et pentes, accessibilité PMR Ø 1.50m, bioclimatique RE2020, ergonomie).
4. **Un moteur MCDA (Multi-Criteria Decision Analysis)** à 9 domaines / 35+ critères pondérables en temps réel, couplé à l'extraction du **Front de Pareto** et à l'analyse de sensibilité.
5. **Des exports complets** : SVG multi-calques, DXF R2010 CAD/BIM, Dashboard HTML interactif autonome, CLI et serveur MCP pour agents IA.

---

## 2. Architecture Cible Multi-Couches

```mermaid
flowchart TD
    A["Intention Utilisateur (JSON / Python / CLI / MCP)"] --> B["Catalogue Objets & Profils de Poids"]
    A --> C["Macro-Solver CP-SAT (Multi-Formes L/U/T, R+1/R+2, Top-K Diversifié)"]
    B --> C
    C --> D["Générateur Ouvertures & Réseaux (Portes, Baies RE2020, Gaines, GTL)"]
    D --> E["Micro-Solver Combinatoire par Pièce (CP-SAT + Backtracking + Espacement Fin)"]
    B --> E
    E --> F["Moteurs Réglementaires & Physiques"]
    F --> F1["NF C 15-100 (Toutes pièces + Volumes SDB)"]
    F --> F2["Plomberie (EF/ECS/PVC & Pentes)"]
    F --> F3["Accessibilité PMR (Cercle 1.50m, BFS)"]
    F --> F4["Bioclimatique RE2020 (Vitrage >= 1/6, Compacité)"]
    F --> F5["Ergonomie (Triangles, Vues, Fentes mortes)"]
    F1 & F2 & F3 & F4 & F5 --> G["Moteur MCDA (35+ Critères) + Estimateur Coût + Front de Pareto"]
    G --> H["Exports & Restitution"]
    H --> H1["Dashboard HTML Interactif (Sliders live, Calques, Radar, Pareto)"]
    H --> H2["SVG Multi-Calques & Symboles Archi"]
    H --> H3["DXF R2010 Multi-Calques (AutoCAD/LibreCAD)"]
    H --> H4["JSON / CSV / Markdown / Serveur MCP"]
```

---

## 3. Spécification des 9 Domaines & 35+ Critères d'Évaluation

Tous les critères sont normalisés sur `[0, 100]` et accompagnés d'une valeur brute mesurée, d'une unité et d'une explication lisible.

### 3.1 Ergonomie (`ergonomics`)
1. `ergo_room_avg` — Moyenne pondérée des scores ergonomiques intérieurs des pièces.
2. `ergo_functional_links` — Proximité réelle des paires fonctionnelles inter-pièces (cuisine↔séjour, cuisine↔cellier, entrée↔garage, SDB↔chambres).
3. `ergo_area_adequacy` — Adéquation des surfaces obtenues par rapport aux surfaces cibles souhaitées (`target_area_m2`).
4. `ergo_furniture_fit` — Qualité d'accueil du mobilier souhaité dans chaque pièce (zéro objet critique manquant, dégagements généreux).
5. `ergo_crevices_free` — Absence de fentes mortes inutilisables (0.05m–0.30m) entre meubles ou murs.

### 3.2 Circulation & Flux (`circulation`)
6. `circ_ratio` — Ratio surface de dégagement / surface habitable (optimum architectural 8%–14%).
7. `circ_key_trips` — Longueur des trajets quotidiens clés (courses entrée→cuisine, nuit chambre→WC/SDB).
8. `circ_no_passthrough` — Absence de pièce de vie/chambre servant de couloir forcé (« pièce commandée »).
9. `circ_min_width` — Largeur libre minimale mesurée par transformée de distance (`OccupancyGrid`) dans toutes les pièces.
10. `circ_connectivity` — Taux d'accessibilité vérifié par BFS depuis l'entrée vers chaque porte et chaque équipement.

### 3.3 Bioclimatique & RE2020 (`bioclimatic`)
11. `bio_south_living` — Part des pièces de vie (séjour, cuisine) exposées au Sud ou Sud-Ouest.
12. `bio_east_bedrooms` — Exposition matinale (Est/Sud-Est) des chambres.
13. `bio_north_buffers` — Positionnement des espaces tampons (garage, cellier, buanderie, WC) au Nord.
14. `bio_glazing_ratio` — Ratio surface vitrée / surface habitable (seuil réglementaire RE2020 ≥ 1/6 = 16.7%).
15. `bio_compactness` — Compacité thermique de l'enveloppe (`S_deperditive / V_chauffe`).
16. `bio_cross_ventilation` — Part des pièces principales bénéficiant d'une double orientation / ventilation traversante.
17. `bio_daylight_work` — Éclairement naturel sur les postes d'activité (plan de travail, évier, bureau, table à manger) et absence d'éblouissement écran.

### 3.4 Technique & Réseaux (`technical`)
18. `tech_wet_compactness` — Compacité horizontale et verticale du noyau humide (cuisine, SDB, WC, buanderie).
19. `tech_plumbing_runs` — Longueur totale estimée des réseaux EF/ECS/PVC et respect des pentes gravitaires.
20. `tech_electrical_efficiency` — Longueur totale des gaines ICTA depuis la GTL et rationalisation des circuits.
21. `tech_vmc_compactness` — Longueur de réseau VMC double-flux / simple-flux vers pièces humides et sèches.

### 3.5 Acoustique & Intimité (`acoustics`)
22. `acou_day_night_sep` — Séparation spatiale entre zone Jour (séjour/cuisine) et zone Nuit (chambres).
23. `acou_bedroom_walls` — Absence de mitoyenneté directe entre chambres et sources de bruit (WC, garage, buanderie, mur TV).
24. `acou_entry_privacy` — Intimité visuelle depuis l'entrée vers les chambres, SDB et WC.
25. `acou_suite_isolation` — Indépendance acoustique de la suite parentale vis-à-vis des chambres enfants / séjour.

### 3.6 Conformité & Sécurité (`compliance`)
26. `comp_nfc15100` — Conformité globale NF C 15-100 (quotas prises, circuits spécialisés, respect strict Volumes 0/1/2 SDB).
27. `comp_pmr` — Score d'accessibilité PMR (cercles Ø 1.50m, passages ≥ 0.90m, espaces d'usage latéraux).
28. `comp_min_areas` — Respect des surfaces minimales réglementaires (chambres ≥ 9 m², largeur ≥ 2.40m).
29. `comp_safety` — Distances de sécurité (poêle à bois, plaques/évier, évacuation).

### 3.7 Structure & Coût (`cost`)
30. `cost_budget_fit` — Adéquation du coût estimé total (€) par rapport au budget cible utilisateur.
31. `cost_per_m2` — Efficacité économique (€/m² habitable).
32. `cost_structural_simplicity` — Simplicité structurelle (portées ≤ 5.5m, alignement porteur R+1, faible facteur périmètre/surface).

### 3.8 Évolutivité & Flexibilité (`adaptability`)
33. `adapt_room_reversibility` — Proportions permettant de reconvertir un bureau en chambre, un garage en studio, etc.
34. `adapt_aging_rdc` — Potentiel de vie de plain-pied (présence chambre + SDB accessibles au RDC).
35. `adapt_non_loadbearing` — Potentiel de décloisonnement futur (faible contrainte structurelle interne).

### 3.9 Qualité Spatiale & Rangement (`spatial`)
36. `spat_proportions` — Harmonie des proportions des pièces (ratio longueur/largeur proche de 1.0–1.8).
37. `spat_storage_ratio` — Capacité de rangement linéaire (placards, armoires, cellier) rapportée à la surface.
38. `spat_openness_views` — Ouverture visuelle et profondeur de vue dans l'espace de vie.

---

## 4. Profils d'Intention Prédéfinis

- `balanced` : Équilibre généraliste pour un premier comparatif neutre.
- `bioclimatic_re2020` : Priorité forte au solaire passif Sud, compacité thermique, ventilation traversante, sobriété réseau.
- `budget_optimizer` : Minimisation coût de gros-œuvre, réseaux regroupés, compacité surface/circulation.
- `family_life` : Ergonomie quotidienne, séparation jour/nuit, acoustique chambres, rangements, fluidité entrée-cuisine.
- `pmr_aging_in_place` : Exigence PMR stricte (cercles 1.50m, passages ≥ 0.90m, vie au RDC).
- `architect_luxury` : Qualité spatiale, vues longues, proportions généreuses, suite parentale isolée, lumière.
- `remote_work` : Bureau calme isolé acoustiquement, lumière naturelle sans éblouissement, RJ45.

---

## 5. Algorithmes Clés

1. **Macro-Solver CP-SAT (`floorplan_cpsat.py` + `multi_story.py`)** :
   - Partitionnement exact 2D avec `add_no_overlap_2d` + couverture exacte `sum(area) == total - void_cells`.
   - Support des **voids rectangulaires** permettant L, U, T et patios.
   - Génération **Top-K diversifiée** par coupes de diversité + variation des poids d'objectifs.
   - Couplage R+1/R+2 avec alignement vertical strict des escaliers et bonus d'alignement des gaines humides.
2. **Micro-Solver Combinatoire (`interior_solver.py`)** :
   - **CP-SAT 2D** sur grille fine (`0.10m`–`0.15m`) pour le placement simultané mural, d'angle et libre.
   - **Branch-and-Bound MRV** pour énumérer des topologies variées (y compris objets optionnels comme un îlot).
   - **Raffinement d'espacement fin (`0.05m`)** : glissement, centrage, espacement équidistant, suppression des fentes mortes, étirement des meubles extensibles (`stretchable_max_width`).
   - **Preuve physique de circulation** via `OccupancyGrid` (BFS + transformée de distance + cercle 1.50m).

---

## 6. Roadmap & Suivi d'Implémentation

- [x] **Jalon 1** : Plan Directeur (`docs/MASTER_PLAN.md`), géométrie avancée & grille d'occupation (`core/geometry.py`), modèles déclaratifs enrichis (`core/models.py`), I/O JSON validé (`core/project_io.py`), tests `core`.
- [x] **Jalon 2** : Catalogue universel 60+ objets (`catalog/fixtures.py`), templates de pièces (`catalog/room_templates.py`), 7 profils d'intention (`catalog/profiles.py`), tests `catalog`.
- [x] **Jalon 3** : Moteur combinatoire de placement & d'espacement par pièce (`solver/interior_solver.py`, `solver/generator.py`), tests `interior_solver`.
- [ ] **Jalon 4** : Solveur macro multi-variantes, enveloppes L/U/T, ouvertures intelligentes & multi-étages (`solver/floorplan_cpsat.py`, `solver/openings.py`, `solver/multi_story.py`), tests `floorplan_solver`.
- [ ] **Jalon 5** : Moteurs réglementaires & techniques (`rules/nfc15100.py`, `rules/plumbing.py`, `rules/accessibility.py`, `rules/bioclimatic.py`, `rules/ergonomics.py`), tests `rules`.
- [ ] **Jalon 6** : Estimateur de coût (`scoring/cost_estimator.py`), moteur 35+ critères (`scoring/criteria.py`, `scoring/engine.py`), Front de Pareto & sensibilité (`scoring/pareto.py`), tests `scoring`.
- [ ] **Jalon 7** : Pipeline complet multi-enveloppes/multi-variantes (`solver/pipeline.py`), SVG symboles & calques (`adapters/svg_renderer.py`), DXF maison complète (`adapters/dxf_exporter.py`), Dashboard HTML interactif (`adapters/html_report.py`), exports JSON/CSV/MD (`adapters/report_exporter.py`), tests `adapters` & `pipeline_e2e`.
- [ ] **Jalon 8** : CLI `planforge` (`cli.py`), MCP enrichi (`mcp/server.py`), projets exemples JSON/Python (`examples/`), mise à jour `README.md`, audit complet et résumé final.

---

## 7. Perspectives V2 / V3 (Après le Socle V1)

- **Export OpenBIM IFC (`ifcopenshell`)** : génération de maquettes 3D IFC4 (murs, dalles, fenêtres, équipements sanitaires et réseaux MEP).
- **Simulation Thermique Dynamique (STD)** : couplage énergétique horaire (météo locale, apports solaires selon masques, besoin chauffage kWh/m²/an).
- **Calcul Structurel Avancé** : dimensionnement automatique des linteaux, poutres IPN/lamellé-collé et descente de charges sur fondations.
- **Éditeur Web Temps Réel (FastAPI + WebSockets + Canvas/SVG)** : modification interactive des contraintes et ré-optimisation en direct.
- **Import Cadastre / PLU** : lecture directe d'une parcelle GeoJSON, règles de prospect/recul des limites séparatives, emprise au sol max (CES) et coefficient de pleine terre.
