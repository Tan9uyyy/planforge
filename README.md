# PlanForge

**PlanForge** is an open-source generative design and residential floorplan optimization engine driven by code or AI agents (via MCP).

Unlike image-based generators, PlanForge models buildings using exact vector geometry, explores hundreds of configurations under physical and regulatory constraints, assigns a **multi-criteria score** to every valid layout, and compiles **multi-layer technical drawings** (architecture, electrical, plumbing) ready for CAD/BIM workflows.

---

## Key Features

- **Declarative Geometric Modeling:** Define rooms, walls, openings (doors, windows, sill heights), utility risers, and fixtures in Python or JSON.
- **Constraint Solver & Weighted Scoring:** Generate collision-free layouts respecting door swings and clearance zones, ranked by configurable criteria:
  - ergonomics and movement flow (e.g., kitchen work triangle),
  - natural daylight exposure on work surfaces,
  - utility compactness (minimizing supply pipe runs and drainage slopes).
- **Modular Rule Plugins:** Extensible rule architecture supporting regional building codes and standards (e.g., French **NF C 15-100** electrical code, NEC/IEC rule sets).
- **Multi-Format Exports:** Fast vector preview in **SVG**, multi-layer CAD export in **DXF** (compatible with CADCraft, AutoCAD, LibreCAD), and OpenBIM **IFC** interoperability.
- **AI-Agent Ready:** Exposes layout generation, scoring, and compliance auditing tools over the **Model Context Protocol (MCP)**.

---

## Project Structure

```text
planforge/
├── pyproject.toml               # Package configuration (Python >= 3.11)
├── README.md                    # Project documentation
├── .gitignore
├── src/
│   └── planforge/
│       ├── core/
│       │   ├── geometry.py      # 2D primitives (Rect, distances, collision checks)
│       │   └── models.py        # Declarative models (Room, Opening, Fixture, Utility)
│       ├── solver/
│       │   ├── generator.py     # Constraint-based layout generation
│       │   └── scorer.py        # Weighted multi-criteria evaluation engine
│       ├── rules/
│       │   ├── ergonomics.py    # Ergonomics, clearances, natural light
│       │   ├── plumbing.py      # Supply manifold distances, drainage slopes
│       │   └── nfc15100.py      # Regional electrical code rules (outlets, circuits, wet zones)
│       ├── adapters/
│       │   ├── svg_renderer.py  # Multi-layer vector rendering (SVG)
│       │   └── dxf_exporter.py  # Multi-layer CAD export (DXF)
│       └── mcp/
│           └── server.py        # MCP server for AI agents
└── examples/
    └── demo_kitchen.py          # Single-room kitchen optimization demo
