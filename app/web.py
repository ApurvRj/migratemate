"""Lightweight HTML/JS web UI served at `/` for Vercel and FastAPI deployments."""

from __future__ import annotations

MIGRATEMATE_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <rect width="64" height="64" rx="14" fill="#1f7044"/>
  <rect x="3" y="3" width="58" height="58" rx="11" stroke="#dcebe2" stroke-opacity="0.35" stroke-width="2"/>
  <circle cx="19" cy="22" r="5" fill="#dcebe2"/>
  <circle cx="19" cy="42" r="5" fill="#dcebe2" fill-opacity="0.75"/>
  <path d="M24 22h11l8 10-8 10H24" stroke="#ffffff" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M24 32h18" stroke="#dcebe2" stroke-width="3" stroke-linecap="round"/>
  <circle cx="46" cy="32" r="5.5" fill="#ffffff"/>
</svg>"""


def render_web_ui_html() -> str:
    """Return a self-contained single-page web UI calling FastAPI endpoints."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="color-scheme" content="light dark" />
  <title>MigrateMate — Spinnaker to Harness CD</title>
  <link rel="icon" type="image/svg+xml" href="/icon.svg" />
  <script>
    const themeToggle = document.getElementById('themeToggle');
    const themeIcon = document.getElementById('themeIcon');
    function syncThemeControl() {
      const dark = document.documentElement.dataset.theme === 'dark';
      themeIcon.textContent = dark ? '☀️' : '🌙';
      const label = dark ? 'Switch to light mode' : 'Switch to dark mode';
      themeToggle.setAttribute('aria-label', label);
      themeToggle.setAttribute('title', label);
    }
    themeToggle.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      localStorage.setItem('migratemate_theme', next);
      syncThemeControl();
    });
    syncThemeControl();

    (function () {
      const stored = localStorage.getItem('migratemate_theme');
      const theme = stored || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
      document.documentElement.dataset.theme = theme;
    })();
  </script>
  <style>
    :root {
      --canvas: #f4f7f5; --surface: #ffffff; --surface-2: #edf3ef;
      --ink: #17231c; --muted: #66756d; --line: #d9e3dc;
      --green: #1f7044; --green-soft: #dcebe2; --amber: #9a6711;
      --red: #b33a3a; --code: #19221d;
      --header: rgba(255,255,255,.94); --grid: rgba(31,112,68,.035);
      --warn: #9a6711;
    }
    :root[data-theme="dark"] {
      --canvas: #101712; --surface: #18211b; --surface-2: #202b24;
      --ink: #edf4ef; --muted: #a4b1a8; --line: #33443a;
      --green: #67b889; --green-soft: #203c2c; --amber: #d3a64b;
      --red: #ef8585; --code: #0d1310;
      --header: rgba(24,33,27,.96); --grid: rgba(103,184,137,.055);
      --warn: #d3a64b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; font-family: Georgia, "Times New Roman", serif;
      background: var(--canvas); color: var(--ink); line-height: 1.5;
      background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px);
      background-size: 24px 24px;
      transition: background-color .2s ease, color .2s ease;
    }
    header {
      min-height: 74px; padding: 14px 32px; border-bottom: 1px solid var(--line);
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
      background: var(--header);
      position: sticky; top: 0; z-index: 10;
    }
    header h1 { margin: 0; font-size: 22px; line-height: 1.1; font-family: Georgia, "Times New Roman", serif; }
    header p { margin: 4px 0 0; color: var(--muted); font-size: 13px; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-icon { width: 38px; height: 38px; flex-shrink: 0; display: block; border-radius: 9px; box-shadow: 0 3px 10px rgba(31,112,68,.2); }
    nav { display: flex; gap: 4px; flex-wrap: wrap; }
    nav button {
      background: transparent; color: var(--muted); border: 0; border-bottom: 2px solid transparent;
      padding: 10px 12px; cursor: pointer; font-size: 13px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;
    }
    nav button.active { color: var(--green); border-bottom-color: var(--green); font-weight: 700; }
    .header-actions { display: flex; align-items: center; gap: 8px; }
    .theme-toggle {
      width: 38px; height: 38px; border: 1px solid var(--line); border-radius: 999px;
      background: var(--surface); color: var(--ink); cursor: pointer;
      display: inline-grid; place-items: center; font-size: 18px;
      transition: background .2s ease, border-color .2s ease, transform .2s ease;
    }
    .theme-toggle:hover { background: var(--surface-2); transform: translateY(-1px); }
    .theme-toggle:focus-visible { outline: 2px solid var(--green); outline-offset: 2px; }
    main { max-width: 1320px; margin: 28px auto; padding: 0 24px 48px; }
    .grid { display: grid; grid-template-columns: minmax(300px,.9fr) minmax(420px,1.1fr); gap: 18px; }
    @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } header { position: static; padding: 14px 18px; } main { margin-top: 18px; padding-inline: 14px; } }
    .card {
      background: var(--surface); border: 1px solid var(--line);
      border-radius: 8px; padding: 18px; box-shadow: 0 8px 24px rgba(27,55,38,.045);
    }
    .card h3, .card h4 { margin: 0 0 12px; }
    textarea, pre {
      width: 100%; background: var(--code); color: #dce8df; border: 1px solid #26372d;
      border-radius: 6px; padding: 14px; font-family: "SFMono-Regular", Consolas, monospace;
      font-size: 12.5px; overflow: auto;
    }
    textarea { min-height: 360px; resize: vertical; }
    pre { min-height: 220px; max-height: 460px; white-space: pre-wrap; }
    .btn {
      background: var(--green); color: #fff; border: 1px solid var(--green); padding: 11px 16px;
      border-radius: 6px; font-weight: 700; cursor: pointer; margin-top: 12px;
      font-family: -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .btn:hover { background: #195d39; }
    .btn:disabled { opacity: 0.6; cursor: wait; }
    .metrics { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
    .pill {
      background: var(--surface-2); border: 1px solid var(--line);
      padding: 5px 9px; border-radius: 999px; font-size: 12px; font-family: -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .status-converted { border-color: var(--green); color: var(--green); }
    .status-needs_review { border-color: var(--amber); color: var(--amber); }
    .status-failed { border-color: var(--red); color: var(--red); }
    table { width: 100%; border-collapse: collapse; font-size: 13px; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); }
    th { color: var(--muted); font-weight: 600; }
    .hidden { display: none; }
    .flow-row { display: flex; flex-wrap: wrap; align-items: stretch; gap: 10px; margin: 12px 0; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
    .flow-node {
      flex: 1 1 135px; min-width: 130px; background: var(--surface-2); border: 1px solid var(--line);
      border-radius: 8px; padding: 11px 12px;
    }
    .flow-node.loop { border-color: var(--amber); background: var(--surface-2); }
    .flow-node.gate { border-color: var(--green); background: var(--green-soft); }
    .flow-step { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--green); margin-bottom: 3px; }
    .flow-node.loop .flow-step { color: var(--amber); }
    .flow-title { font-size: 14px; font-weight: 700; color: var(--ink); }
    .flow-desc { font-size: 12px; color: var(--muted); margin-top: 3px; line-height: 1.35; }
    .flow-arrow { display: flex; align-items: center; color: var(--muted); font-weight: 700; font-size: 16px; }
    .outcomes { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 12px; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
    @media (max-width: 720px) { .outcomes { grid-template-columns: 1fr; } .flow-arrow { display: none; } }
    .outcome-card { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; background: var(--surface); font-size: 12.5px; }
    .outcome-card strong { display: block; margin-bottom: 2px; }
    .explain-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px 18px; margin-top: 14px; font-family: -apple-system, BlinkMacSystemFont, sans-serif; font-size: 13px; color: var(--ink); }
    @media (max-width: 720px) { .explain-grid { grid-template-columns: 1fr; } }
    .explain-item { padding: 8px 10px; border-left: 3px solid var(--green); background: var(--canvas); border-radius: 0 6px 6px 0; }
    .explain-item strong { color: var(--green); }
    .note-box { margin-top: 12px; padding: 10px 12px; background: var(--surface-2); border: 1px solid var(--line); border-radius: 6px; font-family: -apple-system, BlinkMacSystemFont, sans-serif; font-size: 12.5px; color: var(--muted); }
  </style>
</head>
<body>
  <div id="consent-banner" hidden style="position:fixed;inset:auto 16px 16px 16px;z-index:30;background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:12px 16px;box-shadow:0 10px 30px rgba(27,55,38,.12);font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:13px;">
    We use essential processing for migration requests and optional analytics only with consent.
    <button id="consent-essential" style="margin-left:12px;border:1px solid var(--line);background:var(--surface);color:var(--ink);padding:7px 10px;border-radius:6px;cursor:pointer;">Essential only</button>
    <button id="consent-all" style="margin-left:6px;border:1px solid var(--green);background:var(--green);color:#fff;padding:7px 10px;border-radius:6px;cursor:pointer;">Allow analytics</button>
  </div>
  <header>
    <div class="brand">
      <svg class="brand-icon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#1f7044"/>
        <rect x="3" y="3" width="58" height="58" rx="11" stroke="#dcebe2" stroke-opacity="0.35" stroke-width="2"/>
        <circle cx="19" cy="22" r="5" fill="#dcebe2"/>
        <circle cx="19" cy="42" r="5" fill="#dcebe2" fill-opacity="0.75"/>
        <path d="M24 22h11l8 10-8 10H24" stroke="#ffffff" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M24 32h18" stroke="#dcebe2" stroke-width="3" stroke-linecap="round"/>
        <circle cx="46" cy="32" r="5.5" fill="#ffffff"/>
      </svg>
      <div>
        <h1>MigrateMate</h1>
        <p>Spinnaker to Harness CD migration workspace</p>
      </div>
    </div>
    <nav>
      <button class="active" onclick="showTab('convert', this)">Converter</button>
      <button onclick="showTab('mappings', this)">Stage Mappings</button>
      <button onclick="showTab('info', this)">Architecture &amp; Flow</button>
    </nav>
    <div class="header-actions">
      <button id="themeToggle" class="theme-toggle" type="button" aria-label="Switch to dark mode" title="Switch to dark mode">
        <span id="themeIcon" aria-hidden="true">🌙</span>
      </button>
    </div>
  </header>

  <main>
    <section id="tab-convert" class="grid">
      <div class="card">
        <h3>Spinnaker Pipeline JSON</h3>
        <input type="file" accept=".json" onchange="loadFile(event)" style="margin-bottom:8px;color:var(--muted);" />
        <textarea id="jsonInput" placeholder="Paste your Spinnaker pipeline JSON here or upload a .json file..."></textarea>
        <input id="website" name="website" autocomplete="off" tabindex="-1" aria-hidden="true" style="position:absolute;left:-10000px;" />
        <button id="convertBtn" class="btn" onclick="convertPipeline()">Convert to Harness YAML</button>
      </div>
      <div class="card">
        <h3>Harness CD YAML &amp; Report</h3>
        <div id="metrics" class="metrics"></div>
        <div id="reasons" style="font-size:13px;color:var(--warn);margin-bottom:8px;"></div>
        <pre id="yamlOutput">Click "Convert to Harness YAML" to run the LangGraph workflow.</pre>
      </div>
    </section>

    <section id="tab-mappings" class="card hidden">
      <h3>Supported Spinnaker → Harness Mappings</h3>
      <div id="mappingsTable">Loading...</div>
    </section>

    <section id="tab-info" class="hidden">
      <div class="card" style="margin-bottom:16px;">
        <h3>MigrateMate Architecture &amp; Flow</h3>
        <div id="infoMeta">
          <p style="margin:0 0 8px;color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:13.5px;">
            MigrateMate converts <strong>Spinnaker pipeline JSON</strong> into validated <strong>Harness CD YAML</strong>. Instead of letting an LLM guess blindly, it combines deterministic stage mapping, RAG over Harness docs, a validate-and-repair loop, and a human-review safety gate.
          </p>
          <p style="margin:0 0 10px;color:var(--muted);font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:12.5px;">
            Start in the <strong>Converter</strong> tab by pasting or uploading any Spinnaker pipeline JSON, or explore supported conversions in <strong>Stage Mappings</strong>.
          </p>
          <div class="metrics" id="infoPills">
            <span class="pill">LangGraph</span>
            <span class="pill">Google Gemini</span>
            <span class="pill">Supabase pgvector</span>
            <span class="pill">FastAPI + jsonschema</span>
          </div>
        </div>
      </div>

      <div class="card" style="margin-bottom:16px;">
        <h3>1. LangGraph Conversion &amp; Repair Flow</h3>
        <div class="flow-row">
          <div class="flow-node">
            <div class="flow-step">1 · Parse</div>
            <div class="flow-title">Spinnaker JSON</div>
            <div class="flow-desc">Extract triggers, params, SpEL &amp; DAG layers</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="flow-step">2 · Map</div>
            <div class="flow-title">Stage &amp; Trigger Map</div>
            <div class="flow-desc">Match 13 stages &amp; 5 triggers; flag unmapped</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="flow-step">3 · Retrieve</div>
            <div class="flow-title">Supabase pgvector</div>
            <div class="flow-desc">Fetch top Harness docs &amp; YAML templates</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="flow-step">4 · Generate</div>
            <div class="flow-title">Gemini Synthesis</div>
            <div class="flow-desc">Produce Harness CD YAML from plan + docs</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node loop">
            <div class="flow-step">5 ↔ 6 · Loop</div>
            <div class="flow-title">Validate &amp; Repair</div>
            <div class="flow-desc">JSON Schema + semantic lints; retry up to 3×</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node gate">
            <div class="flow-step">7 · Gate</div>
            <div class="flow-title">Confidence Check</div>
            <div class="flow-desc">Score mapping, coverage &amp; warnings</div>
          </div>
        </div>
        <div class="outcomes">
          <div class="outcome-card status-converted">
            <strong>converted</strong>
            Schema valid, all stages mapped, confidence ≥ 0.75.
          </div>
          <div class="outcome-card status-needs_review">
            <strong>needs_review</strong>
            Valid YAML with unmapped stages, complex SpEL, or confidence &lt; 0.75.
          </div>
          <div class="outcome-card status-failed">
            <strong>failed</strong>
            Invalid input JSON or schema errors remaining after repair attempts.
          </div>
        </div>
        <div class="explain-grid">
          <div class="explain-item"><strong>1. Parse:</strong> Reads the pipeline JSON, resolves stage dependencies into parallel/sequential waves, and extracts SpEL expressions (<code>${ ... }</code>).</div>
          <div class="explain-item"><strong>2. Map:</strong> Matches Spinnaker stages &amp; triggers to Harness equivalents and auto-translates simple parameter expressions (e.g. <code>&lt;+pipeline.variables.*&gt;</code>).</div>
          <div class="explain-item"><strong>3. Retrieve:</strong> Searches Supabase <code>pgvector</code> using Gemini embeddings to fetch only the Harness docs and YAML examples needed for your pipeline.</div>
          <div class="explain-item"><strong>4. Generate:</strong> Gemini writes the Harness CD YAML grounded in the mapped plan and retrieved Harness templates (with an offline deterministic fallback).</div>
          <div class="explain-item"><strong>5–6. Validate &amp; Repair:</strong> Checks YAML syntax, JSON Schema, unique stage IDs, and leftover SpEL; feeds any errors back to the model up to 3 times.</div>
          <div class="explain-item"><strong>7. Confidence Gate:</strong> Never guesses on unknown stages or complex SpEL—flags them in <code>review_reasons</code> so engineers review only risky migrations.</div>
        </div>
        <div class="note-box">
          <strong>Confidence Score:</strong> <code>0.85 × mapping_confidence + 0.15 × retrieval_coverage − repair &amp; warning penalties</code>. Pipelines with unmapped stages are capped at <strong>0.65</strong> and always flagged for review; invalid YAML is capped at <strong>0.40</strong>.
        </div>
      </div>

      <div class="card">
        <h3>2. Batch &amp; Template Extraction Flow</h3>
        <div class="flow-row">
          <div class="flow-node">
            <div class="flow-step">Input</div>
            <div class="flow-title">Pipeline Folder</div>
            <div class="flow-desc">Multiple Spinnaker JSON files</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="flow-step">Workers</div>
            <div class="flow-title">ThreadPool</div>
            <div class="flow-desc">Run LangGraph concurrently with shared store</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node">
            <div class="flow-step">Outputs</div>
            <div class="flow-title">YAML + Reports</div>
            <div class="flow-desc">Converted files, batch_report.json &amp; review_queue.json</div>
          </div>
          <div class="flow-arrow">→</div>
          <div class="flow-node gate">
            <div class="flow-step">Reuse</div>
            <div class="flow-title">Step Templates</div>
            <div class="flow-desc">Extract shared steps &amp; rewrite with templateRef</div>
          </div>
        </div>
        <div class="note-box">
          <strong>Bulk Migration:</strong> Converts an entire directory of pipelines in parallel via <code>POST /convert/batch</code> or <code>scripts/convert_batch.py</code>, sorts risky pipelines into <code>review_queue.json</code> by lowest confidence first, and optionally extracts repeated steps across pipelines into reusable Harness <code>Step</code> templates.
        </div>
      </div>
    </section>
  </main>

  <script>
    const consentKey = 'migratemate_consent_v2';
    const savedConsent = localStorage.getItem(consentKey);
    if (!savedConsent) document.getElementById('consent-banner').hidden = false;
    function setConsent(mode) {
      localStorage.setItem(consentKey, JSON.stringify({ mode, updatedAt: new Date().toISOString() }));
      document.getElementById('consent-banner').hidden = true;
    }
    document.getElementById('consent-essential').addEventListener('click', () => setConsent('essential'));
    document.getElementById('consent-all').addEventListener('click', () => setConsent('analytics'));
    function showTab(name, btn) {
      for (const id of ['convert', 'mappings', 'info']) {
        document.getElementById('tab-' + id).classList.toggle('hidden', id !== name);
      }
      document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      if (name === 'mappings') loadMappings();
      if (name === 'info') loadInfo();
    }

    function loadFile(evt) {
      const file = evt.target.files[0];
      if (!file) return;
      if (!file.name.toLowerCase().endsWith('.json')) {
        alert('Only JSON files are allowed.');
        evt.target.value = '';
        return;
      }
      if (file.size > 2 * 1024 * 1024) {
        alert('The selected file exceeds the 2 MB limit.');
        evt.target.value = '';
        return;
      }
      file.text().then(text => {
        const stripped = text.trimStart();
        if (!stripped.startsWith('{') && !stripped.startsWith('[')) {
          alert('The selected file is not valid JSON.');
          evt.target.value = '';
          return;
        }
        try { JSON.parse(text); } catch (error) {
          alert('The selected file is not valid JSON.');
          evt.target.value = '';
          return;
        }
        document.getElementById('jsonInput').value = text;
      });
    }

    async function convertPipeline() {
      const btn = document.getElementById('convertBtn');
      const out = document.getElementById('yamlOutput');
      const metrics = document.getElementById('metrics');
      const reasons = document.getElementById('reasons');
      const rawText = document.getElementById('jsonInput').value.trim();
      if (!rawText) {
        out.textContent = 'Please paste a Spinnaker pipeline JSON or upload a .json file first.';
        return;
      }
      btn.disabled = true;
      out.textContent = 'Converting...';
      try {
        let payload = rawText;
        try { payload = JSON.parse(payload); } catch {}
        const res = await fetch('/convert', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pipeline: payload, honeypot: document.getElementById('website').value })
        });
        const data = await res.json();
        metrics.innerHTML = `
          <span class="pill status-${data.status}">Status: ${data.status}</span>
          <span class="pill">Confidence: ${Number(data.confidence).toFixed(2)}</span>
          <span class="pill">Valid: ${data.schema_valid}</span>
          <span class="pill">Repairs: ${data.repairs_needed}</span>
        `;
        reasons.textContent = (data.review_reasons || []).length
          ? 'Review reasons: ' + data.review_reasons.join(' | ')
          : '';
        out.textContent = data.harness_yaml || JSON.stringify(data.validation_errors, null, 2);
      } catch (err) {
        out.textContent = 'Request failed: ' + err;
      } finally {
        btn.disabled = false;
      }
    }

    let mappingsLoaded = false;
    async function loadMappings() {
      if (mappingsLoaded) return;
      const target = document.getElementById('mappingsTable');
      try {
        const res = await fetch('/mappings');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const rows = Object.values(data.stages).map(s => `
          <tr>
            <td><code>${s.spinnaker_type}</code></td>
            <td>${s.harness_stage_type}</td>
            <td><code>${s.harness_step_type}</code></td>
            <td>${s.base_confidence}</td>
          </tr>
        `).join('');
        target.innerHTML = `
          <table>
            <thead><tr><th>Spinnaker Stage</th><th>Harness Stage</th><th>Harness Step</th><th>Base Confidence</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>`;
        mappingsLoaded = true;
      } catch (err) {
        target.textContent = 'Failed to load stage mappings: ' + err;
      }
    }

    function escapeHtml(str) {
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    }

    let infoLoaded = false;
    async function loadInfo() {
      if (infoLoaded) return;
      try {
        const res = await fetch('/info');
        if (!res.ok) return;
        const data = await res.json();
        const pills = document.getElementById('infoPills');
        if (pills && data.capabilities) {
          pills.innerHTML = `
            <span class="pill">Stage mappings: ${data.capabilities.supported_stage_types.length}</span>
            <span class="pill">Trigger mappings: ${data.capabilities.supported_trigger_types.length}</span>
            <span class="pill">Indexed doc chunks: ${data.capabilities.indexed_doc_chunks ?? 0}</span>
            <span class="pill">LangGraph + Gemini + Supabase</span>
          `;
        }
        infoLoaded = true;
      } catch {
        // Static HTML flowcharts remain visible even if /info is unavailable.
      }
    }
  </script>
</body>
</html>
"""
