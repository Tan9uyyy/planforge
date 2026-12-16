# PlanForge

**PlanForge** is an open-source generative residential floorplan and interior-spacing optimization engine driven by Python, declarative JSON configs, CLI, or AI agents via **MCP**.

Unlike image-based generators, PlanForge models houses with exact 2D geometry and occupancy grids, explores **both macro room partitions** (Rectangle, L/U/T shapes, multi-story R+1/R+2) **and micro interior object spacing combinations in every room**, evaluates each solution across **38 customizable criteria** spanning **9 domains**, computes the **Pareto front**, and outputs **interactive HTML dashboards**, **layered SVG drawings**, and **multi-layer DXF R2010 CAD files**.

---

## Key Features

- **Declarative Customization (`core/models.py`, `core/project_io.py`):** Define plots, orientations, multiple footprint shapes (`rectangle`, `l_shape`, `u_shape`, `t_shape`, `custom_voids`), multi-story floor programs, required/preferred/forbidden adjacencies, custom furniture, and fine-grained criterion weights in JSON or Python.
- **62+ Residential Objects & 7 Intention Profiles (`catalog/`):** Pre-configured catalog covering kitchen, living/dining, bedrooms, bathrooms, WC, offices, utility rooms, staircases, garages, and outdoor terraces, plus 7 weight profiles (`balanced`, `bioclimatic_re2020`, `budget_optimizer`, `family_life`, `pmr_aging_in_place`, `architect_luxury`, `remote_work`).
- **Hierarchical Combinatorial Optimization (`solver/`):**
  - **Macro-Solver (`floorplan_cpsat.py`, `multi_story.py`, `openings.py`):** OR-Tools CP-SAT generating Top-K diverse partitions, L/U/T cutouts, joint R+1/R+2 stairwell alignment, BFS-verified door connectivity, and RE2020 window sizing.
  - **Micro-Solver (`interior_solver.py`):** Combines CP-SAT 2D, MRV branch-and-bound, and fine spacing refinement (`0.05m` sliding, centering, zero-crevice packing, stretchable counters/wardrobes) across `wall`, `corner`, `freestanding`, `island`, and `ceiling` modes, verified by an `OccupancyGrid` BFS & distance transform.
- **5 Engineering & Regulatory Engines (`rules/`):**
  - **NF C 15-100 (`nfc15100.py`):** All residential rooms + strict bathroom Volume 0/1/2 exclusion + complete GTL electrical panel (30mA Type A/AC RCDs).
  - **Plumbing (`plumbing.py`):** EF/ECS/PVC routing, gravity slope checks, and hot-water wait time.
  - **Accessibility (`accessibility.py`):** PMR Ø 1.50m turning circles, passage widths, and lateral transfer zones.
  - **Bioclimatic RE2020 (`bioclimatic.py`):** ≥ 1/6 glazing ratio, solar orientation, `S/V` compactness, cross-ventilation, and screen glare checks.
  - **Ergonomics (`ergonomics.py`):** Activity triangles, TV sightlines, bilateral bed access, privacy, dead-crevice detection, and storage capacity.
- **38-Criterion MCDA, Cost & Pareto (`scoring/`):** Normalized `[0, 100]` scores across 9 domains, parametric construction cost breakdown (€ and €/m²), Pareto front extraction, and instant weight re-ranking.
- **Interactive Dashboard & CAD Exports (`adapters/`):** Standalone single-file HTML dashboard (live weight sliders, layer toggles, per-room interior variant switcher, radar & Pareto charts), layered SVG with architectural symbols, DXF R2010, JSON, CSV, and Markdown.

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
│   └── demo_full_exploration.py
├── src/planforge/
│   ├── core/                       # geometry.py (OccupancyGrid, BFS), models.py, project_io.py
│   ├── catalog/                    # fixtures.py (62+ objects), room_templates.py, profiles.py
│   ├── solver/                     # floorplan_cpsat.py, multi_story.py, openings.py, interior_solver.py, pipeline.py
│   ├── rules/                      # nfc15100.py, plumbing.py, accessibility.py, bioclimatic.py, ergonomics.py
│   ├── scoring/                    # cost_estimator.py, criteria.py, engine.py (38 criteria), pareto.py
│   ├── adapters/                   # svg_renderer.py, dxf_exporter.py, html_report.py, report_exporter.py
│   ├── mcp/                        # server.py (7 MCP tools)
│   └── cli.py                      # planforge CLI
└── tests/                          # Comprehensive unittest suite
```

---

## Running Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
