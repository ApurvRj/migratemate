"""Lightweight HTML/JS web UI served at `/` for Vercel and FastAPI deployments."""

from __future__ import annotations


def render_web_ui_html() -> str:
    """Return a self-contained single-page web UI calling FastAPI endpoints."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MigrateMate — Spinnaker to Harness CD</title>
  <style>
    :root {
      --bg: #0b1020; --panel: #131a2e; --border: #25304d;
      --text: #e6ebf5; --muted: #9aa7c7; --accent: #4f8cff;
      --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.5;
    }
    header {
      padding: 20px 28px; border-bottom: 1px solid var(--border);
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
      background: #0f1629;
    }
    header h1 { margin: 0; font-size: 20px; }
    header p { margin: 2px 0 0; color: var(--muted); font-size: 13px; }
    nav { display: flex; gap: 8px; flex-wrap: wrap; }
    nav button {
      background: var(--panel); color: var(--text); border: 1px solid var(--border);
      padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 13px;
    }
    nav button.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
    main { max-width: 1200px; margin: 24px auto; padding: 0 20px 48px; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
    @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } }
    .card {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 12px; padding: 16px;
    }
    textarea, pre {
      width: 100%; background: #090d1a; color: #dbe7ff; border: 1px solid var(--border);
      border-radius: 8px; padding: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12.5px; overflow: auto;
    }
    textarea { min-height: 360px; resize: vertical; }
    pre { min-height: 220px; max-height: 460px; white-space: pre-wrap; }
    .btn {
      background: var(--accent); color: #fff; border: none; padding: 10px 16px;
      border-radius: 8px; font-weight: 600; cursor: pointer; margin-top: 10px;
    }
    .btn:disabled { opacity: 0.6; cursor: wait; }
    .metrics { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
    .pill {
      background: #0d1426; border: 1px solid var(--border);
      padding: 6px 10px; border-radius: 8px; font-size: 12px;
    }
    .status-converted { border-color: var(--ok); color: var(--ok); }
    .status-needs_review { border-color: var(--warn); color: var(--warn); }
    .status-failed { border-color: var(--err); color: var(--err); }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .hidden { display: none; }
    .diagram-wrap { background: #fff; border-radius: 8px; padding: 12px; margin-bottom: 16px; overflow: auto; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>MigrateMate: Spinnaker → Harness CD</h1>
      <p>LangGraph conversion workflow with Supabase pgvector RAG, Gemini synthesis, schema repair, and confidence gating</p>
    </div>
    <nav>
      <button class="active" onclick="showTab('convert', this)">Converter</button>
      <button onclick="showTab('mappings', this)">Stage Mappings</button>
      <button onclick="showTab('info', this)">Architecture &amp; Flow</button>
    </nav>
  </header>

  <main>
    <section id="tab-convert" class="grid">
      <div class="card">
        <h3>Spinnaker Pipeline JSON</h3>
        <input type="file" accept=".json" onchange="loadFile(event)" style="margin-bottom:8px;color:var(--muted);" />
        <textarea id="jsonInput" placeholder="Paste your Spinnaker pipeline JSON here or upload a .json file..."></textarea>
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
        <h3>LangGraph Workflow &amp; Architecture</h3>
        <div id="infoMeta">Loading...</div>
      </div>
      <div id="diagramsContainer"></div>
    </section>
  </main>

  <script type="module">
    import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
    mermaid.initialize({ startOnLoad: false, theme: 'default' });
    window.__mermaid = mermaid;
  </script>
  <script>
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
      file.text().then(t => document.getElementById('jsonInput').value = t);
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
          body: JSON.stringify({ pipeline: payload })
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
      const metaEl = document.getElementById('infoMeta');
      const container = document.getElementById('diagramsContainer');
      try {
        const res = await fetch('/info');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        const stackRows = Object.entries(data.tech_stack || {}).map(([k, v]) => `
          <tr><td style="text-transform:capitalize;">${escapeHtml(k.replace(/_/g, ' '))}</td><td>${escapeHtml(v)}</td></tr>
        `).join('');

        const nodeRows = (data.workflow_nodes || []).map(n => `
          <tr><td>${n.step}</td><td><code>${escapeHtml(n.node)}</code></td><td>${escapeHtml(n.role)}</td></tr>
        `).join('');

        metaEl.innerHTML = `
          <p>${escapeHtml(data.tagline)}</p>
          <div class="metrics">
            <span class="pill">Stage mappings: ${data.capabilities.supported_stage_types.length}</span>
            <span class="pill">Trigger mappings: ${data.capabilities.supported_trigger_types.length}</span>
            <span class="pill">Indexed doc chunks: ${data.capabilities.indexed_doc_chunks ?? 0}</span>
            <span class="pill">Diagrams: ${data.diagrams.count}</span>
          </div>
          <h4>Tech Stack</h4>
          <table style="margin-bottom:16px;">
            <thead><tr><th>Layer</th><th>Choice</th></tr></thead>
            <tbody>${stackRows}</tbody>
          </table>
          <h4>LangGraph Workflow Nodes</h4>
          <table>
            <thead><tr><th>Step</th><th>Node</th><th>Responsibility</th></tr></thead>
            <tbody>${nodeRows}</tbody>
          </table>
        `;

        const titles = [
          '1. High-Level System Architecture',
          '2. LangGraph Conversion & Repair Flowchart',
          '3. Request Sequence Diagram (RAG + Repair Loop)',
          '4. Batch Conversion & Template Extraction Flow',
        ];

        const diagrams = (data.diagrams && data.diagrams.mermaid) || [];
        container.innerHTML = diagrams.map((d, i) => `
          <div class="card" style="margin-bottom:16px;">
            <h4>${escapeHtml(titles[i] || ('Diagram ' + (i + 1)))}</h4>
            <div class="diagram-wrap" id="diagram-slot-${i}"><pre class="mermaid">${escapeHtml(d)}</pre></div>
          </div>
        `).join('');

        let mermaidApi = window.__mermaid;
        if (!mermaidApi) {
          try {
            const mod = await import('https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs');
            mod.default.initialize({ startOnLoad: false, theme: 'default' });
            mermaidApi = mod.default;
            window.__mermaid = mermaidApi;
          } catch {
            mermaidApi = null;
          }
        }

        if (mermaidApi) {
          for (let i = 0; i < diagrams.length; i++) {
            const slot = document.getElementById('diagram-slot-' + i);
            try {
              const rendered = await mermaidApi.render('mm-svg-' + i, diagrams[i]);
              slot.innerHTML = rendered.svg;
            } catch {
              slot.innerHTML = `<pre style="color:#111;background:#f8fafc;">${escapeHtml(diagrams[i])}</pre>`;
            }
          }
        }
        infoLoaded = true;
      } catch (err) {
        metaEl.textContent = 'Failed to load architecture info: ' + err;
      }
    }
  </script>
</body>
</html>
"""
