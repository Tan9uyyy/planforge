# PlanForge

**PlanForge** is an open-source generative residential floorplan and interior-spacing optimization engine driven by Python, declarative JSON configs, CLI, or AI agents via **MCP**.

Unlike image-based generators, PlanForge models houses with exact 2D/3D geometry and occupancy grids, explores **both macro room partitions** (Rectangle, L/U/T shapes, L/T corridors, multi-story R+1/R+2) **and micro interior object spacing combinations in every room**, evaluates each solution across **42 customizable criteria** spanning **9 domains**, computes the **Pareto front**, and outputs **interactive HTML dashboards (with 3D isometric view)**, **layered SVG drawings**, **multi-layer DXF R2010**, and **OpenBIM IFC4 models**.

---

## Key Features

- **Declarative Customization (`core/models.py`, `core/project_io.py`):** Define plots, orientations, multiple footprint shapes (`rectangle`, `l_shape`, `u_shape`, `t_shape`, `custom_voids`), multi-story floor programs, required/preferred/forbidden adjacencies, custom furniture, and fine-grained criterion weights in JSON or Python.
- **62+ Residential Objects & 7 Intention Profiles (`catalog/`):** Pre-configured catalog covering kitchen, living/dining, bedrooms, bathrooms, WC, offices, utility rooms, staircases, garages, and outdoor terraces, plus 7 weight profiles (`balanced`, `bioclimatic_re2020`, `budget_optimizer`, `family_life`, `pmr_aging_in_place`, `architect_luxury`, `remote_work`).
- **Hierarchical Combinatorial Optimization (`solver/`):**
  - **Macro-Solver (`floorplan_cpsat.py`, `multi_story.py`, `openings.py`, `door_optimizer.py`):** OR-Tools CP-SAT generating Top-K diverse partitions, L/U/T cutouts, L/T multi-segment corridors (`corridor_segments`), joint R+1/R+2 stairwell & bearing-wall alignment, real solar azimuth (`north_angle_deg`), PLU setbacks/CES, BFS-verified door connectivity + joint door/furniture optimization loop.
  - **Micro-Solver (`interior_solver.py`):** Combines CP-SAT 2D (AABB conflict filtering & functional adjacency pairs), MRV branch-and-bound, and fine spacing refinement (`0.05m` sliding, centering, zero-crevice packing, stretchable counters/wardrobes) across `wall`, `corner`, `freestanding`, `island`, and `ceiling` modes, verified by a NumPy-accelerated `OccupancyGrid` BFS & distance transform.
- **7 Engineering & Regulatory Engines (`rules/`):**
  - **NF C 15-100 (`nfc15100.py`):** All residential rooms + strict bathroom Volume 0/1/2 exclusion + complete GTL electrical panel (30mA Type A/AC RCDs).
  - **Plumbing (`plumbing.py`):** EF/ECS/PVC routing, gravity slope checks, and hot-water wait time.
  - **Accessibility (`accessibility.py`):** PMR Ø 1.50m turning circles, passage widths, and lateral transfer zones.
  - **PLU & Solar Orientation (`plu.py`):** Parcel setbacks (street + property lines), CES, max height, green space ratio, and continuous compass azimuth rotation (`north_angle_deg`).
  - **Structural Load-Path (`structure.py`):** Eurocode ELU beam/lintel sizing (`IPE`/`HEA`/`BA`) for spans > 5.0m & wide openings, plus R+1/RDC vertical bearing wall alignment checks.
  - **Thermal RE2020 & Bioclimatic (`bioclimatic.py`, `thermal_re2020.py`):** ≥ 1/6 glazing ratio, `S/V` compactness, `Ubat`, 12-month heating vs solar gains (zones `H1`/`H2`/`H3`), `Bbio`, `Cep`, annual cost estimate, and summer discomfort `DH`.
  - **Ergonomics (`ergonomics.py`):** Activity triangles, TV sightlines, bilateral bed access, privacy, dead-crevice detection, and storage capacity.
- **42-Criterion MCDA, Cost & Pareto (`scoring/`):** Normalized `[0, 100]` scores across 9 domains, parametric construction cost breakdown (€, €/m², and structural beam surcharges), Pareto front extraction, and instant weight re-ranking.
- **Interactive Dashboard & CAD/BIM Exports (`adapters/`):** Standalone single-file HTML dashboard (live weight sliders, 2D layered SVG + interactive multi-story 3D Isometric view, thermal/structure/PLU panels, per-room interior variant switcher, radar & Pareto charts), layered SVG (`layer-structure`, non-occluded labels), DXF R2010, OpenBIM **IFC4** (`ifc_exporter.py`), JSON, CSV, and Markdown.

---

## Quick Start (CLI)

```bash
# 1. Generate a starter JSON project (plain_pied | l_shape | r1_family)
.venv/bin/python -m planforge.cli init my_house.json --template plain_pied

# 2. Explore combinations and export Dashboard HTML, SVG, DXF, JSON, CSV, Markdown
.venv/bin/python -m planforge.cli solve my_house.json --variants 3 --mode balanced --output out/my_house

# 3. Serve the interactive dashboard locally
.venv/bin/python -m planforge.cli serve out/my_house --port 8765

# 4. Re-rank saved results instantly under a different intention profile
.venv/bin/python -m planforge.cli compare out/my_house/report.json --profile bioclimatic_re2020

# 5. Inspect catalog objects and profiles
.venv/bin/python -m planforge.cli catalog --room-type kitchen --profiles
```

Or run the full demonstration script:

```bash
.venv/bin/python examples/demo_full_exploration.py --project examples/house_plain_pied_110m2.json --out out/demo
```

---

## Project Structure

```text
planforge/
├── docs/
│   └── MASTER_PLAN.md              # Full architectural & algorithmic Master Plan
├── examples/
│   ├── house_plain_pied_110m2.json # Rectangle vs L-shape comparison project
│   ├── house_l_shape_bioclimatic.json
│   ├── house_r1_family_145m2.json  # Multi-story R+1 family house
│   ├── house_v3_complete_showcase.json # V2/V3 showcase (PLU, 35° North, L-corridor, RE2020 H2)
│   └── demo_full_exploration.py
├── src/planforge/
│   ├── core/                       # geometry.py (OccupancyGrid, BFS), models.py, project_io.py
│   ├── catalog/                    # fixtures.py (62+ objects), room_templates.py, profiles.py
│   ├── solver/                     # floorplan_cpsat.py, multi_story.py, openings.py, door_optimizer.py, interior_solver.py, pipeline.py
│   ├── rules/                      # nfc15100.py, plumbing.py, accessibility.py, plu.py, structure.py, bioclimatic.py, thermal_re2020.py, ergonomics.py
│   ├── scoring/                    # cost_estimator.py, criteria.py, engine.py (42 criteria), pareto.py
│   ├── adapters/                   # svg_renderer.py, dxf_exporter.py, ifc_exporter.py, html_report.py, report_exporter.py
│   ├── mcp/                        # server.py (7 MCP tools)
│   └── cli.py                      # planforge CLI
└── tests/                          # Comprehensive unittest suite
```

---

## Running Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
