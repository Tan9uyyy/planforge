from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..catalog.profiles import PROFILE_CATALOG
from ..solver.pipeline import ExplorationReport
from .report_exporter import report_to_dict
from .svg_renderer import render_floor_svg_string


def export_interactive_html(
    report: ExplorationReport,
    output_path: str | Path,
) -> Path:
    """Export a standalone single-file interactive HTML dashboard (zero external network dependencies)."""
    data = report_to_dict(report)

    # Pre-render layered SVGs per variant & floor
    svg_map: dict[str, list[dict[str, Any]]] = {}
    for sh in report.variants:
        floor_svgs: list[dict[str, Any]] = []
        for fp in sh.house.floors:
            floor_svgs.append(
                {
                    "floor_index": fp.floor_index,
                    "label": f"RDC" if fp.floor_index == 0 else f"Étage {fp.floor_index}",
                    "svg": render_floor_svg_string(sh, floor_index=fp.floor_index, scale=75, embed_all_room_variants=True),
                }
            )
        svg_map[sh.variant_id] = floor_svgs

    profiles_payload = {
        pid: {
            "id": p.id,
            "label": p.label,
            "weights": p.domain_weights,
        }
        for pid, p in PROFILE_CATALOG.items()
    }

    # Include electrical RCD summary per variant
    elec_map: dict[str, Any] = {}
    for sh in report.variants:
        if sh.electrical_schedule:
            sched = sh.electrical_schedule
            elec_map[sh.variant_id] = {
                "total_circuits": sched.total_circuits,
                "total_points": sched.total_points,
                "total_cable_m": sched.total_cable_length_m,
                "compliant": sched.compliant,
                "warnings": sched.warnings,
                "rcds": [
                    {
                        "id": g.id,
                        "type": g.rcd_type,
                        "amps": g.rating_amps,
                        "circuits": [f"{c.label} ({c.rating_amps}A / {c.wire_section_mm2}mm²)" for c in g.circuits],
                    }
                    for g in sched.rcd_groups
                ],
            }

    payload_json = json.dumps(data, ensure_ascii=False)
    svgs_json = json.dumps(svg_map, ensure_ascii=False)
    profiles_json = json.dumps(profiles_payload, ensure_ascii=False)
    elec_json = json.dumps(elec_map, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>PlanForge Dashboard — {report.project_name}</title>
<style>
  :root {{
    --bg: #0f172a; --panel: #1e293b; --card: #ffffff; --muted: #64748b;
    --accent: #2563eb; --accent2: #10b981; --warn: #f59e0b; --danger: #ef4444;
    --border: #e2e8f0;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f1f5f9; color: #0f172a; }}
  header {{ background: var(--bg); color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }}
  header h1 {{ margin: 0; font-size: 18px; }}
  header .sub {{ font-size: 12px; color: #94a3b8; }}
  .layout {{ display: grid; grid-template-columns: 330px 1fr; gap: 16px; padding: 16px; max-width: 1680px; margin: 0 auto; }}
  @media (max-width: 1050px) {{ .layout {{ grid-template-columns: 1fr; }} }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; box-shadow: 0 1px 3px rgba(0,0,0,.05); margin-bottom: 14px; }}
  .card h2 {{ margin: 0 0 10px 0; font-size: 14px; text-transform: uppercase; letter-spacing: .04em; color: #334155; }}
  .preset-bar {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
  .btn {{ border: 1px solid #cbd5e1; background: #fff; color: #1e293b; border-radius: 6px; padding: 5px 9px; font-size: 11px; cursor: pointer; font-weight: 600; }}
  .btn:hover {{ background: #f8fafc; }}
  .btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  .slider-row {{ margin-bottom: 8px; font-size: 12px; }}
  .slider-row label {{ display: flex; justify-content: space-between; font-weight: 600; margin-bottom: 2px; }}
  .slider-row input[type=range] {{ width: 100%; accent-color: var(--accent); }}
  .variant-item {{ border: 1px solid var(--border); border-radius: 8px; padding: 10px; margin-bottom: 8px; cursor: pointer; transition: all .15s; background: #fff; }}
  .variant-item:hover {{ border-color: var(--accent); }}
  .variant-item.selected {{ border: 2px solid var(--accent); background: #eff6ff; }}
  .v-head {{ display: flex; justify-content: space-between; align-items: center; font-weight: 700; font-size: 13px; }}
  .v-score {{ font-size: 16px; color: var(--accent); font-weight: 800; }}
  .v-meta {{ font-size: 11px; color: #475569; margin-top: 4px; display: flex; flex-wrap: wrap; gap: 6px; }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 999px; font-size: 10px; font-weight: 700; }}
  .b-pareto {{ background: #fef3c7; color: #92400e; }}
  .b-ok {{ background: #dcfce7; color: #166534; }}
  .b-warn {{ background: #fee2e2; color: #991b1b; }}
  .toolbar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }}
  .layer-toggles {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; }}
  .layer-toggles label {{ display: flex; align-items: center; gap: 4px; cursor: pointer; }}
  .svg-stage {{ border: 1px solid var(--border); border-radius: 8px; background: #f8fafc; overflow: auto; max-height: 620px; position: relative; padding: 8px; }}
  .svg-inner {{ transform-origin: top left; transition: transform .15s; }}
  .tabs {{ display: flex; gap: 6px; border-bottom: 1px solid var(--border); margin-bottom: 12px; flex-wrap: wrap; }}
  .tab-btn {{ padding: 8px 12px; border: none; background: none; cursor: pointer; font-weight: 600; font-size: 12px; color: var(--muted); border-bottom: 2px solid transparent; }}
  .tab-btn.active {{ color: var(--accent); border-bottom-color: var(--accent); }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  @media (max-width: 900px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }}
  th {{ background: #f8fafc; font-weight: 700; color: #334155; }}
  .bar-bg {{ background: #e2e8f0; border-radius: 4px; height: 8px; width: 90px; display: inline-block; vertical-align: middle; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: var(--accent); }}
</style>
</head>
<body>
<header>
  <div>
    <h1>PlanForge — <span id="projTitle"></span></h1>
    <div class="sub" id="projSub"></div>
  </div>
  <div id="topStats" style="font-size:12px;"></div>
</header>

<div class="layout">
  <aside>
    <div class="card">
      <h2>Profils d'intention &amp; Poids</h2>
      <div class="preset-bar" id="presetBar"></div>
      <div id="slidersBox"></div>
    </div>
    <div class="card">
      <h2>Variantes Explorées (<span id="varCount">0</span>)</h2>
      <div id="variantList"></div>
    </div>
  </aside>

  <main>
    <div class="card">
      <div class="toolbar">
        <div style="display:flex; gap:6px; align-items:center;" id="floorTabs"></div>
        <div class="layer-toggles">
          <label><input type="checkbox" checked data-layer="layer-fixtures"/> Mobilier</label>
          <label><input type="checkbox" checked data-layer="layer-clearances"/> Dégagements</label>
          <label><input type="checkbox" checked data-layer="layer-plumbing"/> Plomberie</label>
          <label><input type="checkbox" data-layer="layer-electrical"/> Électricité</label>
          <label><input type="checkbox" checked data-layer="layer-pmr"/> Cercles PMR 1.50m</label>
          <label><input type="checkbox" checked data-layer="layer-dimensions"/> Cotes</label>
        </div>
        <div style="display:flex; gap:4px;">
          <button class="btn" onclick="setZoom(zoom + 0.15)">Zoom +</button>
          <button class="btn" onclick="setZoom(Math.max(0.5, zoom - 0.15))">Zoom -</button>
          <button class="btn" onclick="setZoom(1.0)">100%</button>
        </div>
      </div>

      <div id="roomSwitcherBar" style="margin-bottom:10px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:12px;"></div>

      <div class="svg-stage">
        <div class="svg-inner" id="svgContainer"></div>
      </div>
    </div>

    <div class="card">
      <div class="tabs">
        <button class="tab-btn active" onclick="showTab('overview', this)">Radar &amp; Pareto</button>
        <button class="tab-btn" onclick="showTab('criteria', this)">38 Critères détaillés</button>
        <button class="tab-btn" onclick="showTab('cost', this)">Budget &amp; Lots</button>
        <button class="tab-btn" onclick="showTab('elec', this)">Électricité NF C 15-100</button>
        <button class="tab-btn" onclick="showTab('sensitivity', this)">Sensibilité Multi-Profils</button>
      </div>
      <div id="tab-overview" class="tab-pane">
        <div class="grid-2">
          <div>
            <h3 style="margin:0 0 8px 0; font-size:13px;">Profil des 9 Domaines</h3>
            <div id="radarChart"></div>
          </div>
          <div>
            <h3 style="margin:0 0 8px 0; font-size:13px;">Front de Pareto (Budget € vs Score)</h3>
            <div id="paretoChart"></div>
          </div>
        </div>
      </div>
      <div id="tab-criteria" class="tab-pane" style="display:none;"></div>
      <div id="tab-cost" class="tab-pane" style="display:none;"></div>
      <div id="tab-elec" class="tab-pane" style="display:none;"></div>
      <div id="tab-sensitivity" class="tab-pane" style="display:none;"></div>
    </div>
  </main>
</div>

<script>
const REPORT = {payload_json};
const SVGS = {svgs_json};
const PROFILES = {profiles_json};
const ELEC = {elec_json};

const DOMAIN_LABELS = {{
  ergonomics: "Ergonomie",
  circulation: "Circulation",
  bioclimatic: "Bioclimatique",
  technical: "Technique",
  acoustics: "Acoustique",
  compliance: "Conformité",
  cost: "Budget & Struct.",
  adaptability: "Évolutivité",
  spatial: "Qualité Spatiale"
}};

let activeWeights = {{...REPORT.profile.domain_weights}};
let selectedVarId = REPORT.variants.length ? REPORT.variants[0].variant_id : null;
let selectedFloor = 0;
let zoom = 1.0;
const roomLayoutChoices = {{}};

document.getElementById("projTitle").textContent = REPORT.project_name;
document.getElementById("projSub").textContent = `Profil initial : ${{REPORT.profile.label}} | ${{REPORT.variants.length}} variante(s) évaluée(s)`;

function buildPresetsAndSliders() {{
  const pbar = document.getElementById("presetBar");
  pbar.innerHTML = "";
  Object.values(PROFILES).forEach(p => {{
    const b = document.createElement("button");
    b.className = "btn" + (p.id === REPORT.profile.id ? " active" : "");
    b.textContent = p.label.split(" ")[0];
    b.title = p.label;
    b.onclick = () => {{
      document.querySelectorAll("#presetBar .btn").forEach(x => x.classList.remove("active"));
      b.classList.add("active");
      activeWeights = {{...p.weights}};
      syncSliders();
      recomputeAndRender();
    }};
    pbar.appendChild(b);
  }});

  const sbox = document.getElementById("slidersBox");
  sbox.innerHTML = "";
  Object.keys(DOMAIN_LABELS).forEach(dom => {{
    const row = document.createElement("div");
    row.className = "slider-row";
    row.innerHTML = `<label><span>${{DOMAIN_LABELS[dom]}}</span><span id="lbl-${{dom}}"></span></label>
      <input type="range" min="0" max="40" step="1" id="rng-${{dom}}"/>`;
    sbox.appendChild(row);
    const rng = row.querySelector("input");
    rng.oninput = () => {{
      activeWeights[dom] = parseFloat(rng.value) / 100.0;
      recomputeAndRender();
    }};
  }});
  syncSliders();
}}

function syncSliders() {{
  const sum = Object.values(activeWeights).reduce((a, b) => a + b, 0) || 1;
  Object.keys(DOMAIN_LABELS).forEach(dom => {{
    const pct = Math.round(((activeWeights[dom] || 0) / sum) * 100);
    document.getElementById("rng-" + dom).value = pct;
    document.getElementById("lbl-" + dom).textContent = pct + "%";
  }});
}}

function computeLiveScore(v) {{
  const sum = Object.values(activeWeights).reduce((a, b) => a + b, 0) || 1;
  let tot = 0;
  Object.keys(DOMAIN_LABELS).forEach(d => {{
    tot += (v.domain_scores[d] || 0) * ((activeWeights[d] || 0) / sum);
  }});
  return Math.round(tot * 10) / 10;
}}

function recomputeAndRender() {{
  syncSliders();
  REPORT.variants.forEach(v => {{ v._liveScore = computeLiveScore(v); }});
  const sorted = [...REPORT.variants].sort((a, b) => b._liveScore - a._liveScore);
  if (!selectedVarId && sorted.length) selectedVarId = sorted[0].variant_id;

  document.getElementById("varCount").textContent = sorted.length;
  const vlist = document.getElementById("variantList");
  vlist.innerHTML = "";
  sorted.forEach((v, idx) => {{
    const el = document.createElement("div");
    el.className = "variant-item" + (v.variant_id === selectedVarId ? " selected" : "");
    const costTxt = v.cost_eur ? Math.round(v.cost_eur).toLocaleString("fr-FR") + " €" : "-";
    el.innerHTML = `
      <div class="v-head">
        <span>#${{idx + 1}} ${{v.footprint_label}} (${{v.variant_id}})</span>
        <span class="v-score">${{v._liveScore.toFixed(1)}}</span>
      </div>
      <div class="v-meta">
        <span>${{v.total_area_m2}} m²</span>
        <span>${{costTxt}}</span>
        ${{v.pareto_optimal ? '<span class="badge b-pareto">★ Pareto</span>' : ''}}
        <span class="badge ${{v.nfc15100_compliant ? 'b-ok' : 'b-warn'}}">NF C 15-100</span>
        <span class="badge ${{v.re2020_glazing_ok ? 'b-ok' : 'b-warn'}}">RE2020</span>
      </div>
    `;
    el.onclick = () => {{ selectedVarId = v.variant_id; selectedFloor = 0; renderSelected(); }};
    vlist.appendChild(el);
  }});
  renderSelected();
}}

function renderSelected() {{
  const v = REPORT.variants.find(x => x.variant_id === selectedVarId) || REPORT.variants[0];
  if (!v) return;

  document.querySelectorAll(".variant-item").forEach(el => {{
    el.classList.toggle("selected", el.textContent.includes("(" + v.variant_id + ")"));
  }});

  const floorSvgs = SVGS[v.variant_id] || [];
  const fTabs = document.getElementById("floorTabs");
  fTabs.innerHTML = "";
  floorSvgs.forEach(fl => {{
    const b = document.createElement("button");
    b.className = "btn" + (fl.floor_index === selectedFloor ? " active" : "");
    b.textContent = fl.label;
    b.onclick = () => {{ selectedFloor = fl.floor_index; renderSelected(); }};
    fTabs.appendChild(b);
  }});

  const activeFl = floorSvgs.find(fl => fl.floor_index === selectedFloor) || floorSvgs[0];
  document.getElementById("svgContainer").innerHTML = activeFl ? activeFl.svg : "<p>Aucun plan</p>";
  applyLayerToggles();
  buildRoomSwitcher(v);
  renderRadar(v);
  renderPareto();
  renderCriteriaTable(v);
  renderCostTable(v);
  renderElecPanel(v);
  renderSensitivity();
}}

function buildRoomSwitcher(v) {{
  const bar = document.getElementById("roomSwitcherBar");
  const floorRooms = v.rooms.filter(r => r.floor_index === selectedFloor);
  bar.innerHTML = "<strong>Espacement intérieur par pièce :</strong>";
  const sel = document.createElement("select");
  sel.style.padding = "4px";
  floorRooms.forEach(r => {{
    const opt = document.createElement("option");
    opt.value = r.id;
    opt.textContent = `${{r.label}} (${{r.area_m2}} m² — ${{r.interior_variants}} comb.)`;
    sel.appendChild(opt);
  }});
  const btnWrap = document.createElement("span");
  const updateRoomBtns = () => {{
    const r = floorRooms.find(x => x.id === sel.value);
    btnWrap.innerHTML = "";
    if (!r) return;
    const cur = roomLayoutChoices[`${{v.variant_id}}:${{r.id}}`] || 0;
    for (let k = 0; k < r.interior_variants; k++) {{
      const b = document.createElement("button");
      b.className = "btn" + (k === cur ? " active" : "");
      b.textContent = `Agencement #${{k + 1}}`;
      b.onclick = () => {{
        roomLayoutChoices[`${{v.variant_id}}:${{r.id}}`] = k;
        document.querySelectorAll(`[data-room-id="${{r.id}}"].room-fixture-opt, [data-room-id="${{r.id}}"].room-clearance-opt`).forEach(g => {{
          g.style.display = (parseInt(g.dataset.layoutIdx) === k) ? "inline" : "none";
        }});
        updateRoomBtns();
      }};
      btnWrap.appendChild(b);
    }}
  }};
  sel.onchange = updateRoomBtns;
  bar.appendChild(sel);
  bar.appendChild(btnWrap);
  updateRoomBtns();
}}

function applyLayerToggles() {{
  document.querySelectorAll(".layer-toggles input").forEach(cb => {{
    const cls = cb.dataset.layer;
    document.querySelectorAll("#svgContainer ." + cls).forEach(el => {{
      el.style.display = cb.checked ? "inline" : "none";
    }});
    cb.onchange = applyLayerToggles;
  }});
}}

function setZoom(z) {{
  zoom = Math.min(2.5, Math.max(0.4, z));
  document.getElementById("svgContainer").style.transform = `scale(${{zoom}})`;
}}

function showTab(name, btn) {{
  document.querySelectorAll(".tab-pane").forEach(p => p.style.display = "none");
  document.getElementById("tab-" + name).style.display = "block";
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
}}

function renderRadar(v) {{
  const keys = Object.keys(DOMAIN_LABELS);
  const cx = 160, cy = 140, rMax = 100;
  let svg = `<svg width="320" height="285" viewBox="0 0 320 285">`;
  [0.25, 0.5, 0.75, 1.0].forEach(frac => {{
    const pts = keys.map((_, i) => {{
      const ang = (Math.PI * 2 * i / keys.length) - Math.PI / 2;
      return `${{cx + Math.cos(ang) * rMax * frac}},${{cy + Math.sin(ang) * rMax * frac}}`;
    }}).join(" ");
    svg += `<polygon points="${{pts}}" fill="none" stroke="#cbd5e1" stroke-width="1"/>`;
  }});
  const polyPts = keys.map((k, i) => {{
    const val = (v.domain_scores[k] || 0) / 100.0;
    const ang = (Math.PI * 2 * i / keys.length) - Math.PI / 2;
    return `${{cx + Math.cos(ang) * rMax * val}},${{cy + Math.sin(ang) * rMax * val}}`;
  }}).join(" ");
  svg += `<polygon points="${{polyPts}}" fill="rgba(37,99,235,0.22)" stroke="#2563eb" stroke-width="2"/>`;
  keys.forEach((k, i) => {{
    const ang = (Math.PI * 2 * i / keys.length) - Math.PI / 2;
    const lx = cx + Math.cos(ang) * (rMax + 22);
    const ly = cy + Math.sin(ang) * (rMax + 16);
    svg += `<text x="${{lx}}" y="${{ly}}" font-size="9.5" text-anchor="middle" fill="#334155">${{DOMAIN_LABELS[k]}}</text>`;
  }});
  svg += `</svg>`;
  document.getElementById("radarChart").innerHTML = svg;
}}

function renderPareto() {{
  const costs = REPORT.variants.map(x => x.cost_eur || 200000);
  const scores = REPORT.variants.map(x => x._liveScore || x.total_score);
  const minC = Math.min(...costs) * 0.96, maxC = Math.max(...costs) * 1.04 + 1;
  const minS = Math.max(0, Math.min(...scores) - 8), maxS = Math.min(100, Math.max(...scores) + 5);
  let svg = `<svg width="340" height="260" viewBox="0 0 340 260">`;
  svg += `<line x1="42" y1="220" x2="320" y2="220" stroke="#64748b"/>`;
  svg += `<line x1="42" y1="20" x2="42" y2="220" stroke="#64748b"/>`;
  svg += `<text x="180" y="246" font-size="10" text-anchor="middle" fill="#475569">Budget estimé (€)</text>`;
  svg += `<text x="14" y="120" font-size="10" text-anchor="middle" transform="rotate(-90 14 120)" fill="#475569">Score (/100)</text>`;
  REPORT.variants.forEach(v => {{
    const x = 42 + ((v.cost_eur - minC) / Math.max(1, maxC - minC)) * 270;
    const y = 220 - (((v._liveScore || v.total_score) - minS) / Math.max(1, maxS - minS)) * 190;
    const col = v.pareto_optimal ? "#f59e0b" : "#3b82f6";
    const r = v.variant_id === selectedVarId ? 7 : 5;
    svg += `<circle cx="${{x}}" cy="${{y}}" r="${{r}}" fill="${{col}}" stroke="#0f172a" stroke-width="1.2"><title>${{v.variant_id}}: ${{(v._liveScore || v.total_score).toFixed(1)}}/100 | ${{Math.round(v.cost_eur).toLocaleString()}} €</title></circle>`;
    svg += `<text x="${{x + 7}}" y="${{y + 3}}" font-size="9" fill="#334155">${{v.variant_id}}</text>`;
  }});
  svg += `</svg>`;
  document.getElementById("paretoChart").innerHTML = svg;
}}

function renderCriteriaTable(v) {{
  let rows = v.criteria.map(c => `
    <tr>
      <td><span class="badge" style="background:#e2e8f0;color:#1e293b;">${{DOMAIN_LABELS[c.domain] || c.domain}}</span></td>
      <td><strong>${{c.label}}</strong><br/><span style="color:#64748b;font-size:11px;">${{c.explanation}}</span></td>
      <td>${{c.raw_value}} ${{c.unit}}</td>
      <td><div class="bar-bg"><div class="bar-fill" style="width:${{c.score}}%"></div></div> <strong>${{c.score}}</strong>/100</td>
    </tr>
  `).join("");
  document.getElementById("tab-criteria").innerHTML = `<table><thead><tr><th>Domaine</th><th>Critère</th><th>Mesure</th><th>Note</th></tr></thead><tbody>${{rows}}</tbody></table>`;
}}

function renderCostTable(v) {{
  const lots = Object.entries(v.cost_lots || {{}}).map(([k, val]) => `
    <tr><td>${{k}}</td><td style="text-align:right;"><strong>${{Math.round(val).toLocaleString("fr-FR")}} €</strong></td></tr>
  `).join("");
  document.getElementById("tab-cost").innerHTML = `
    <p><strong>Coût total estimé :</strong> ${{Math.round(v.cost_eur || 0).toLocaleString("fr-FR")}} € (${{Math.round(v.cost_per_m2_eur || 0)}} €/m² sur ${{v.total_area_m2}} m²)</p>
    <table><thead><tr><th>Lot technique</th><th style="text-align:right;">Estimation (€ HT/TTC indicatif)</th></tr></thead><tbody>${{lots}}</tbody></table>
  `;
}}

function renderElecPanel(v) {{
  const el = ELEC[v.variant_id];
  if (!el) {{ document.getElementById("tab-elec").innerHTML = "<p>Non disponible.</p>"; return; }}
  const rcds = el.rcds.map(g => `
    <tr><td><strong>${{g.id}}</strong> (Type ${{g.type}}, ${{g.amps}}A 30mA)</td><td>${{g.circuits.join("<br/>")}}</td></tr>
  `).join("");
  const warns = el.warnings.length ? `<ul style="color:#b91c1c;">${{el.warnings.map(w => `<li>${{w}}</li>`).join("")}}</ul>` : `<p style="color:#166534;">Conforme NF C 15-100</p>`;
  document.getElementById("tab-elec").innerHTML = `
    <p><strong>${{el.total_circuits}} circuits</strong> | <strong>${{el.total_points}} points</strong> | <strong>${{el.total_cable_m}} m</strong> de gaines ICTA estimées</p>
    ${{warns}}
    <table><thead><tr><th>Interrupteur Différentiel</th><th>Disjoncteurs raccordés (max 8)</th></tr></thead><tbody>${{rcds}}</tbody></table>
  `;
}}

function renderSensitivity() {{
  const rows = Object.entries(REPORT.sensitivity || {{}}).map(([pid, list]) => {{
    const top3 = list.slice(0, 3).map(([vid, sc], i) => `#${{i + 1}} <strong>${{vid}}</strong> (${{sc}})`).join(" &nbsp;|&nbsp; ");
    return `<tr><td><strong>${{pid}}</strong></td><td>${{top3}}</td></tr>`;
  }}).join("");
  document.getElementById("tab-sensitivity").innerHTML = `<table><thead><tr><th>Profil d'intention</th><th>Top 3 variantes</th></tr></thead><tbody>${{rows}}</tbody></table>`;
}}

buildPresetsAndSliders();
recomputeAndRender();
</script>
</body>
</html>
"""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
