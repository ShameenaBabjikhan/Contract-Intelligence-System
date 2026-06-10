/* ══════════════════════════════════════════════════════
   LexAI — app.js  |  Complete Frontend Logic
   ══════════════════════════════════════════════════════ */

'use strict';

// ── STATE ─────────────────────────────────────────────
const state = { contracts: [] };

// ── DOM HELPERS ───────────────────────────────────────
const $    = id => document.getElementById(id);
const show = el  => el && el.classList.remove('hidden');
const hide = el  => el && el.classList.add('hidden');

function escHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatField(name) {
  return name.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
}

function confColor(c) {
  if (c >= 0.75) return '#7ec8a4';
  if (c >= 0.45) return '#e0c07c';
  return '#e07c7c';
}

function toast(msg, ms = 2800) {
  const t = document.createElement('div');
  t.className   = 'toast';
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

// ── TAB NAVIGATION ────────────────────────────────────
document.querySelectorAll('.nav-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab').forEach(t  => t.classList.remove('active'));
    btn.classList.add('active');
    $(`tab-${tab}`).classList.add('active');
    if (tab === 'portfolio') loadPortfolio();
    if (tab === 'dashboard') loadDashboard();
  });
});

// ── UPLOAD ────────────────────────────────────────────
const uploadZone = $('uploadZone');
const fileInput  = $('fileInput');

uploadZone.addEventListener('dragover',  e => { e.preventDefault(); uploadZone.classList.add('drag-over'); });
uploadZone.addEventListener('dragleave', ()  => uploadZone.classList.remove('drag-over'));
uploadZone.addEventListener('drop', e => {
  e.preventDefault();
  uploadZone.classList.remove('drag-over');
  const f = e.dataTransfer.files[0];
  if (f) handleFile(f);
});
uploadZone.addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change',    () => { if (fileInput.files[0]) handleFile(fileInput.files[0]); });

const STEPS = [
  'Hash check',
  'Text extraction',
  'Semantic chunking',
  'Batch extraction',
  'Merging fields',
  'Re-query missing',
  'Embeddings',
  'Risk scoring',
  'Saving to DB',
];

function buildStepChips() {
  const wrap = $('progressSteps');
  wrap.innerHTML = '';
  STEPS.forEach(s => {
    const chip = document.createElement('span');
    chip.className   = 'step-chip';
    chip.textContent = s;
    wrap.appendChild(chip);
  });
}

function setProgress(pct, label, activeIdx) {
  $('progressFill').style.width  = pct + '%';
  $('progressLabel').textContent = label;
  document.querySelectorAll('.step-chip').forEach((chip, i) => {
    chip.classList.remove('active', 'done');
    if (i < activeIdx)      chip.classList.add('done');
    else if (i === activeIdx) chip.classList.add('active');
  });
}

async function handleFile(file) {
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    toast('❌ Only PDF files are supported.');
    return;
  }

  hide($('resultPanel'));
  show($('progressWrap'));
  buildStepChips();
  setProgress(4, 'Uploading…', 0);

  const fd = new FormData();
  fd.append('file', file);

  // Animated fake steps while server works
  const fakeSteps = [
    [12, 'Computing SHA-256 hash…',    0],
    [22, 'Extracting text from PDF…',  1],
    [35, 'Semantic chunking…',         2],
    [52, 'Batch LLM extraction…',      3],
    [65, 'Merging results…',           4],
    [74, 'Re-querying missing fields…',5],
    [83, 'Generating embeddings…',     6],
    [91, 'Scoring risk…',              7],
    [96, 'Saving to MongoDB…',         8],
  ];

  let stepIdx = 0;
  const ticker = setInterval(() => {
    if (stepIdx < fakeSteps.length) {
      setProgress(...fakeSteps[stepIdx]);
      stepIdx++;
    }
  }, 1000);

  try {
    const res  = await fetch('/api/upload', { method: 'POST', body: fd });
    const json = await res.json();
    clearInterval(ticker);

    if (!res.ok || json.error) {
      setProgress(100, '❌ ' + (json.error || 'Upload failed'), -1);
      return;
    }

    setProgress(100, json.data.duplicate ? '⚠ Duplicate — returning cached result' : '✅ Processing complete', STEPS.length);
    setTimeout(() => hide($('progressWrap')), 900);
    renderResult(json.data);
    refreshStats();

  } catch (err) {
    clearInterval(ticker);
    setProgress(100, '❌ Network error: ' + err.message, -1);
  } finally {
    // Reset file input so same file can be re-uploaded if needed
    fileInput.value = '';
  }
}

// ── RENDER RESULT ─────────────────────────────────────
function renderResult(data) {
  show($('resultPanel'));

  $('resultFilename').textContent = data.filename;

  const pages  = data.total_pages ?? '?';
  const chunks = data.processing_stats?.processed_chunks ?? data.processing_stats?.total_chunks ?? '?';
  const calls  = data.processing_stats?.api_calls ?? '?';
  const ms     = data.processing_stats?.total_time_ms;

  $('resultMeta').textContent =
    `${pages} pages · ${chunks} chunks processed · ${calls} API calls` +
    (ms ? ` · ${(ms / 1000).toFixed(1)}s` : '') +
    (data.duplicate ? '  ·  ⚠ DUPLICATE' : '');

  // Contract type badge
  const typeVal = data.fields?.contract_type?.value || 'Unknown';
  $('badgeType').textContent = typeVal;

  // Risk badge
  const risk = data.risk ?? {};
  const rl   = risk.risk_level ?? 'LOW';
  const rb   = $('riskBadge');
  rb.textContent = `${rl} RISK`;
  rb.className   = `risk-badge risk-${rl}`;

  // Risk bar
  if (risk.risk_percent !== undefined) {
    show($('riskBar'));
    $('riskPct').textContent = risk.risk_percent + '%';
    const fill = $('riskFill');
    fill.className = `risk-fill ${rl}`;
    setTimeout(() => { fill.style.width = risk.risk_percent + '%'; }, 60);

    const iw = $('riskIssues');
    iw.innerHTML = '';
    (risk.issues ?? []).forEach(issue => {
      const chip = document.createElement('span');
      chip.className   = 'risk-issue-chip';
      chip.textContent = issue;
      iw.appendChild(chip);
    });
  }

  // Stats row
  show($('statsRow'));
  $('statChunks').textContent = `${chunks} chunks`;
  $('statCalls').textContent  = `${calls} api calls`;
  $('statTime').textContent   = ms ? `${ms}ms total` : '';

  // Fields grid
  renderFieldsGrid($('fieldsGrid'), data.fields ?? {});
}

function renderFieldsGrid(container, fields) {
  container.innerHTML = '';
  Object.entries(fields).forEach(([key, val]) => {
    if (!val || typeof val !== 'object') return;
    const v       = val.value ?? 'Not Found';
    const conf    = val.confidence ?? 0;
    const pg      = val.page_number;
    const src     = val.source_text ?? '';
    const missing = ['not found', 'n/a', 'none', ''].includes(String(v).toLowerCase());

    const card = document.createElement('div');
    card.className = 'field-card';
    card.innerHTML = `
      <div class="field-name">${formatField(key)}</div>
      <div class="field-value${missing ? ' not-found' : ''}">${missing ? 'Not found' : escHtml(v)}</div>
      <div class="field-footer">
        ${pg ? `<span class="field-page">pg ${pg}</span>` : ''}
        <div class="confidence-bar-wrap">
          <div class="confidence-bar" style="width:${(conf * 100).toFixed(0)}%;background:${confColor(conf)}"></div>
        </div>
        <span style="font-family:var(--font-mono);font-size:0.6rem;color:var(--text3)">${(conf * 100).toFixed(0)}%</span>
      </div>
      ${src ? `<div class="field-source">${escHtml(src)}</div>` : ''}
    `;
    container.appendChild(card);
  });
}

// ── PORTFOLIO ─────────────────────────────────────────
async function loadPortfolio() {
  const grid = $('portfolioGrid');
  grid.innerHTML = '<div class="empty-state">Loading…</div>';

  try {
    const res  = await fetch('/api/contracts');
    state.contracts = await res.json();
    renderPortfolio(state.contracts);
  } catch (err) {
    grid.innerHTML = `<div class="empty-state">Error: ${escHtml(err.message)}</div>`;
  }
}

function renderPortfolio(contracts) {
  const grid = $('portfolioGrid');
  if (!contracts.length) {
    grid.innerHTML = '<div class="empty-state">No contracts yet. Upload one to get started.</div>';
    return;
  }
  grid.innerHTML = '';
  contracts.forEach(c => {
    const rl  = c.risk?.risk_level ?? 'LOW';
    const typ = c.fields?.contract_type?.value ?? 'Unknown';
    const pg  = c.total_pages ?? '?';
    const dt  = c.created_at ? new Date(c.created_at).toLocaleDateString() : '';

    const card = document.createElement('div');
    card.className = 'contract-card';
    card.innerHTML = `
      <div>
        <div class="cc-name">${escHtml(c.filename)}</div>
        <div class="cc-meta">${pg} pages · ${dt}</div>
      </div>
      <div class="cc-right">
        <span class="risk-badge risk-${rl}" style="font-size:0.62rem;padding:3px 9px">${rl}</span>
        <span class="cc-type-badge">${escHtml(typ)}</span>
        <button class="cc-delete" title="Delete contract" data-id="${c._id}">🗑</button>
      </div>
    `;
    card.addEventListener('click', e => {
      if (e.target.closest('.cc-delete')) return;
      openModal(c._id);
    });
    card.querySelector('.cc-delete').addEventListener('click', async e => {
      e.stopPropagation();
      if (!confirm(`Delete "${c.filename}"?`)) return;
      await fetch(`/api/contracts/${c._id}`, { method: 'DELETE' });
      toast('🗑 Contract deleted');
      loadPortfolio();
      refreshStats();
    });
    grid.appendChild(card);
  });
}

// Portfolio search + filter
$('portfolioSearch').addEventListener('input', applyPortfolioFilters);
$('portfolioFilter').addEventListener('change', applyPortfolioFilters);

function applyPortfolioFilters() {
  const q   = $('portfolioSearch').value.toLowerCase();
  const lvl = $('portfolioFilter').value;
  const filtered = state.contracts.filter(c => {
    const matchName = c.filename.toLowerCase().includes(q);
    const matchRisk = !lvl || (c.risk?.risk_level === lvl);
    return matchName && matchRisk;
  });
  renderPortfolio(filtered);
}

// ── MODAL ─────────────────────────────────────────────
async function openModal(id) {
  show($('modalOverlay'));
  $('modalTitle').textContent = 'Loading…';
  $('modalBody').innerHTML    = '';

  try {
    const res  = await fetch(`/api/contracts/${id}`);
    const data = await res.json();

    $('modalTitle').textContent = data.filename;

    const risk = data.risk ?? {};
    const rl   = risk.risk_level ?? 'LOW';

    $('modalBody').innerHTML = `
      <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap">
        <span class="risk-badge risk-${rl}">${rl} RISK · ${risk.risk_percent ?? '?'}%</span>
        <span class="badge-type">${escHtml(data.fields?.contract_type?.value ?? 'Unknown')}</span>
        <span style="font-family:var(--font-mono);font-size:0.7rem;color:var(--text3)">${data.total_pages} pages</span>
      </div>
      ${risk.issues?.length ? `
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px">
          ${risk.issues.map(i => `<span class="risk-issue-chip">${escHtml(i)}</span>`).join('')}
        </div>` : ''}
      <div class="modal-fields-grid" id="modalFieldsGrid"></div>
    `;
    renderFieldsGrid($('modalFieldsGrid'), data.fields ?? {});
  } catch (err) {
    $('modalBody').innerHTML = `<p style="color:var(--danger)">Error: ${escHtml(err.message)}</p>`;
  }
}

function closeModal() { hide($('modalOverlay')); }

$('modalOverlay').addEventListener('click', e => {
  if (e.target === $('modalOverlay')) closeModal();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeModal();
});

// ── QUERY ENGINE ──────────────────────────────────────
document.querySelectorAll('.ex-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    $('queryInput').value = btn.dataset.q;
    $('queryInput').focus();
  });
});

$('querySubmit').addEventListener('click', runQuery);
$('queryInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) runQuery();
});

async function runQuery() {
  const question = $('queryInput').value.trim();
  if (!question) { toast('Please enter a question.'); return; }

  const btn       = $('querySubmit');
  btn.disabled    = true;
  btn.textContent = 'Thinking…';
  hide($('answerPanel'));

  try {
    const res  = await fetch('/api/query', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ question, contract_ids: [] }),
    });
    const data = await res.json();

    if (data.error) { toast('❌ Query error: ' + data.error); return; }
    renderAnswer(data);

  } catch (err) {
    toast('❌ Network error: ' + err.message);
  } finally {
    btn.disabled    = false;
    btn.textContent = 'Ask ↵';
  }
}

function renderAnswer(data) {
  show($('answerPanel'));

  const qt  = data.query_type ?? 'general';
  const qtb = $('queryTypeBadge');
  qtb.textContent = qt;
  qtb.className   = `query-type-badge qt-${qt}`;

  const conf = data.confidence ?? 0;
  $('answerConf').textContent       = `conf ${Math.round(conf * 100)}%`;
  $('contractsAnalyzed').textContent = data.contracts_analyzed != null
    ? `${data.contracts_analyzed} contracts` : '';
  $('respTime').textContent = data.response_time_ms != null
    ? `${data.response_time_ms}ms` : '';

  $('answerText').textContent = data.answer ?? '';

  // Risk summary
  if (data.risk_summary) {
    show($('riskSummaryBox'));
    $('riskSummaryText').textContent = data.risk_summary;
  } else {
    hide($('riskSummaryBox'));
  }

  // Evidence
  const evSec    = $('evidenceSection');
  evSec.innerHTML = '';
  const evidence  = data.evidence ?? [];
  if (evidence.length) {
    const title = document.createElement('div');
    title.className   = 'evidence-title';
    title.textContent = `Evidence · ${evidence.length} citation${evidence.length !== 1 ? 's' : ''}`;
    evSec.appendChild(title);

    evidence.forEach(ev => {
      const item = document.createElement('div');
      item.className = 'evidence-item';
      item.innerHTML = `
        <div class="ev-header">
          <span class="ev-file">${escHtml(ev.contract_filename ?? '')}</span>
          <span class="ev-field">${escHtml(ev.field ?? '')}</span>
        </div>
        <div class="ev-value">${escHtml(ev.value ?? '')}</div>
        ${ev.source_text ? `<div class="ev-source">${escHtml(ev.source_text)}</div>` : ''}
        ${ev.page_number ? `<div style="font-family:var(--font-mono);font-size:0.62rem;color:var(--text3);margin-top:4px">pg ${ev.page_number}</div>` : ''}
      `;
      evSec.appendChild(item);
    });
  }

  // Follow-up suggestions
  const suggestions = data.follow_up_suggestions ?? [];
  const fuSec       = $('followupSection');
  const fuBtns      = $('followupBtns');
  if (suggestions.length) {
    show(fuSec);
    fuBtns.innerHTML = '';
    suggestions.forEach(s => {
      const btn = document.createElement('button');
      btn.className   = 'ex-btn';
      btn.textContent = s;
      btn.addEventListener('click', () => {
        $('queryInput').value = s;
        runQuery();
      });
      fuBtns.appendChild(btn);
    });
  } else {
    hide(fuSec);
  }
}

// ── DASHBOARD ─────────────────────────────────────────
async function loadDashboard() {
  const grid = $('dashboardGrid');
  grid.innerHTML = '';

  try {
    const res  = await fetch('/api/stats');
    const data = await res.json();

    if (!data.total_contracts) {
      grid.innerHTML = '<div class="empty-state">No contracts yet. Upload some to see insights.</div>';
      return;
    }

    // Card 1 — total
    grid.appendChild(dashCardBigNum('Total Contracts', data.total_contracts, 'processed contracts'));

    // Card 2 — avg risk
    grid.appendChild(dashCardBigNum('Avg Risk Score', (data.avg_risk_percent ?? 0) + '%', 'average risk across portfolio'));

    // Card 3 — by type
    if (data.by_type?.length) {
      const maxCount = Math.max(...data.by_type.map(r => r.count));
      const html = data.by_type.slice(0, 6).map(r => `
        <div class="dash-bar-row">
          <span class="dash-bar-label" title="${escHtml(r.type)}">${escHtml(r.type)}</span>
          <div class="dash-bar-track">
            <div class="dash-bar-fill" style="width:${(r.count / maxCount * 100).toFixed(0)}%"></div>
          </div>
          <span class="dash-bar-count">${r.count}</span>
        </div>
      `).join('');
      grid.appendChild(dashCardHtml('Contract Types', html));
    }

    // Card 4 — risk distribution
    if (data.by_risk?.length) {
      const total = data.by_risk.reduce((s, r) => s + r.count, 0);
      const html  = data.by_risk.map(r => `
        <div class="risk-donut-item">
          <span class="risk-dot ${r.level}"></span>
          <span style="color:var(--text2)">${r.level}</span>
          <span style="font-family:var(--font-mono);font-size:0.75rem;color:var(--text3);margin-left:auto">
            ${r.count} (${Math.round(r.count / total * 100)}%)
          </span>
        </div>
      `).join('');
      grid.appendChild(dashCardHtml('Risk Distribution',
        `<div class="risk-donut-row" style="flex-direction:column;gap:10px">${html}</div>`));
    }

    // Card 5 — top missing fields
    if (data.top_missing_fields?.length) {
      const maxM = Math.max(...data.top_missing_fields.map(r => r.count));
      const html = data.top_missing_fields.map(r => `
        <div class="dash-bar-row">
          <span class="dash-bar-label" title="${escHtml(r.field)}">${escHtml(r.field)}</span>
          <div class="dash-bar-track">
            <div class="dash-bar-fill" style="width:${(r.count / maxM * 100).toFixed(0)}%;background:linear-gradient(90deg,var(--warn),var(--danger))"></div>
          </div>
          <span class="dash-bar-count">${r.count}</span>
        </div>
      `).join('');
      grid.appendChild(dashCardHtml('Most Missing Fields', html));
    }

  } catch (err) {
    grid.innerHTML = `<div class="empty-state">Error: ${escHtml(err.message)}</div>`;
  }
}

function dashCardBigNum(title, num, label) {
  const card = document.createElement('div');
  card.className = 'dash-card';
  card.innerHTML = `
    <div class="dash-card-title">${title}</div>
    <div class="dash-big-num">${num}</div>
    <div class="dash-big-label">${label}</div>
  `;
  return card;
}

function dashCardHtml(title, html) {
  const card = document.createElement('div');
  card.className = 'dash-card';
  card.innerHTML = `<div class="dash-card-title">${title}</div>${html}`;
  return card;
}

// ── GLOBAL STATS PILL ────────────────────────────────
async function refreshStats() {
  try {
    const res  = await fetch('/api/stats');
    const data = await res.json();
    $('statsDisplay').textContent =
      `${data.total_contracts} contract${data.total_contracts !== 1 ? 's' : ''}`;
  } catch (_) {}
}

// ── INIT ─────────────────────────────────────────────
refreshStats();
