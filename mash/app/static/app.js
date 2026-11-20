/* M.A.S.H. — Maintenance And Servicing Helper. Front end (no build step). */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $('#view');
const S = { meta: null, overview: null, filters: { cat: 'all', status: 'all', q: '' }, docFilter: { asset: '', kind: '', q: '' }, costYear: null };

/* ------------------------------------------------------------------ helpers */
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const todayISO = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
const fmtDate = (s, opts = { day: 'numeric', month: 'short', year: 'numeric' }) => s ? new Date(s + 'T12:00:00').toLocaleDateString('en-GB', opts) : '—';
const fmtShort = (s) => fmtDate(s, { day: 'numeric', month: 'short' });
const money = (n) => n == null ? '—' : '£' + Number(n).toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const miles = (n) => n == null ? '—' : Math.round(n).toLocaleString('en-GB') + ' mi';
const bytes = (n) => n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
const STATUS_LABEL = { overdue: 'Overdue', soon: 'Due soon', ok: 'OK', unknown: 'Not logged', expired: 'Expired' };
const statusCls = (s) => s === 'expired' ? 'overdue' : s;
const ICONS = {
  vehicle: 'M5 17h14M6.5 17l1.5-6h8l1.5 6M5 17v2M19 17v2M8 14h.01M16 14h.01',
  boiler: 'M12 3c3 4 5 6 5 10a5 5 0 0 1-10 0c0-2 1-3.5 2-5 0 2 1 3 2 3 0-3-1-5 1-8z',
  house: 'M3 11l9-7 9 7v9h-6v-6H9v6H3z',
  energy: 'M13 3L5 14h6l-1 7 8-11h-6z',
  appliance: 'M6 3h12v18H6zM6 8h12M12 14m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0',
  garden: 'M12 21V11M12 11c0-4 3-7 7-7 0 4-3 7-7 7zM12 14c0-3-2-5-5-5 0 3 2 5 5 5z',
  tech: 'M4 5h16v11H4zM8 20h8M12 16v4',
  other: 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z',
};
const icon = (cat, size = 24, color = 'var(--accent)') => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[cat] || ICONS.other}"/></svg>`;

function countdown(t) {
  const d = t.effective_days ?? t.days_left;
  if (d == null) {
    if (t.miles_left != null) return t.miles_left < 0 ? `${(-t.miles_left).toLocaleString('en-GB')} MI OVER` : `${t.miles_left.toLocaleString('en-GB')} MI`;
    return 'NOT SET';
  }
  if (d < 0) return `${-d} DAY${d === -1 ? '' : 'S'} OVER`;
  if (d === 0) return 'TODAY';
  if (d <= 99) return `${d} DAY${d === 1 ? '' : 'S'}`;
  if (d < 730) return `${Math.round(d / 30.44)} MTHS`;
  return `${(d / 365.25).toFixed(1)} YRS`;
}
function intervalText(t) {
  const parts = [];
  if (t.interval_value) parts.push(`every ${t.interval_value} ${t.interval_value === 1 ? t.interval_unit.replace(/s$/, '') : t.interval_unit}`);
  if (t.interval_miles) parts.push(`${Number(t.interval_miles).toLocaleString('en-GB')} mi`);
  return parts.join(' / ') || 'one-off';
}
function taskMeta(t) {
  const bits = [];
  if (t.status === 'unknown') bits.push('Not logged yet');
  else if (t.effective_date) bits.push((t.effective_days < 0 ? 'WAS ' : '') + fmtDate(t.effective_date).toUpperCase() + (t.basis === 'mileage' ? ' (EST. BY MILEAGE)' : ''));
  if (t.miles_left != null) bits.push(t.miles_left < 0 ? `${(-t.miles_left).toLocaleString('en-GB')} MI OVER` : `${t.miles_left.toLocaleString('en-GB')} MI LEFT`);
  if (t.source === 'dvsa') bits.push('DVSA');
  return bits.join(' · ');
}
function bar(t) {
  const p = t.status === 'overdue' ? 1 : (t.pct == null ? 0 : Math.max(t.pct, 0.03));
  return `<div class="bar ${t.status === 'overdue' ? 'over' : ''}" role="img" aria-label="${esc(STATUS_LABEL[t.status])}"><span class="b-${statusCls(t.status)}" style="width:${Math.round(p * 100)}%"></span></div>`;
}

async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}) } };
  if (o.body && !(o.body instanceof FormData)) { o.body = JSON.stringify(o.body); o.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path.replace(/^\//, ''), o);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch (_) { /* ignore */ }
    throw new Error(msg);
  }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r.text();
}
let toastTimer;
function toast(msg, err = false) {
  const t = $('#toast'); t.textContent = msg; t.className = 'show' + (err ? ' err' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = ''; }, 3200);
}

/* ------------------------------------------------------------------ routing */
const routes = { overview: renderOverview, list: renderList, timeline: renderTimeline, documents: renderDocuments, costs: renderCosts, asset: renderAsset };
async function route() {
  const [name, arg] = (location.hash.slice(1) || 'overview').split('/');
  $$('.tabs a').forEach((a) => a.classList.toggle('active', a.dataset.tab === name || (name === 'asset' && a.dataset.tab === 'overview')));
  $$('.tabs a').forEach((a) => a.toggleAttribute('aria-current', a.classList.contains('active')));
  const fn = routes[name] || renderOverview;
  if (!view.innerHTML) view.innerHTML = '<div class="spinner">LOADING…</div>';
  try { await fn(arg); } catch (e) { view.innerHTML = `<div class="empty">Couldn't load this view: ${esc(e.message)}</div>`; }
}
window.addEventListener('hashchange', route);
const refresh = () => route();
async function loadOverview() { S.overview = await api('api/overview'); return S.overview; }

/* ------------------------------------------------------------------ overview */
async function renderOverview() {
  const o = await loadOverview();
  const s = o.summary;
  const tiles = [
    ['Overdue', s.overdue, 'var(--over)'], ['Due soon', s.soon, 'var(--soon)'], ['OK', s.ok, 'var(--ok)'],
    [`Spend ${s.year}`, money(s.spent_this_year).replace('.00', ''), 'var(--unknown)'],
  ].map(([l, v, c]) => `<div class="tile" style="border-top-color:${c}"><span class="tile-label">${l}</span><span class="tile-value">${esc(v)}</span></div>`).join('');

  let alert = '';
  const n = o.next_up;
  if (n) {
    const cls = n.status === 'overdue' ? '' : n.status === 'soon' ? 'soon' : 'ok';
    const tag = n.status === 'overdue' ? 'OVERDUE' : n.status === 'soon' ? 'DUE SOON' : 'NEXT UP';
    alert = `<section class="alert ${cls}" aria-label="Next up">
      <span class="alert-tag">${tag}</span>
      <div class="alert-body">
        <span class="alert-title">${esc(n.asset_name)} · ${esc(n.name)}</span>
        <span class="alert-meta">${esc(countdown(n).toLowerCase())}${n.effective_date ? ' · ' + (n.effective_days < 0 ? 'was due ' : 'due ') + fmtDate(n.effective_date) : ''} · ${esc(intervalText(n))}</span>
      </div>
      <button type="button" class="btn ${n.status === 'overdue' ? 'btn-danger' : ''}" data-action="log" data-asset="${n.asset_id}" data-task="${n.id}">Mark done</button>
    </section>`;
  }
  const ws = o.warranties_soon.length ? `<div class="row muted mono" style="font-size:13px">WARRANTIES ENDING SOON: ${o.warranties_soon.map((w) => `<a href="#documents">${esc(w.asset_name)} – ${esc(w.name)} (${w.days_left}d)</a>`).join(' · ')}</div>` : '';

  const cards = o.assets.map(assetCard).join('') + `<button type="button" class="card card-add" data-action="new-asset">+ Add asset</button>`;
  view.innerHTML = o.assets.length ? `<div class="stack"><section class="tiles" aria-label="Summary">${tiles}</section>${alert}${ws}<section class="cards" aria-label="Assets">${cards}</section></div>`
    : `<div class="empty"><h2 class="section">Nothing tracked yet</h2><p>Add your car, boiler, house or anything else that needs regular servicing. You'll get suggested tasks for each type.</p><button type="button" class="btn btn-primary" data-action="new-asset">+ Add your first asset</button></div>`;
}
function assetCard(a) {
  const sub = a.category === 'vehicle' ? (a.mileage != null ? miles(a.mileage).toUpperCase() : (a.registration || 'VEHICLE')) : a.category_label.toUpperCase();
  const tasks = a.tasks.length ? a.tasks.slice(0, 5).map((t) => `
    <div class="task">
      <div class="task-top"><span class="task-name">${esc(t.name)}</span><span class="count s-${t.status}">${countdown(t)}</span></div>
      ${bar(t)}
      <div class="task-meta"><span>${esc(STATUS_LABEL[t.status].toUpperCase())}${taskMeta(t) ? ' · ' + esc(taskMeta(t)) : ''}</span>
      <button type="button" class="btn btn-sm" data-action="log" data-asset="${a.id}" data-task="${t.id}" aria-label="Mark ${esc(t.name)} done">Done</button></div>
    </div>`).join('') + (a.tasks.length > 5 ? `<a href="#asset/${a.id}" class="mono" style="font-size:13px">+ ${a.tasks.length - 5} MORE</a>` : '')
    : `<p class="muted" style="margin:0">No tasks yet. <button type="button" class="linklike" style="color:var(--accent)" data-action="new-task" data-asset="${a.id}">Add one</button></p>`;
  return `<article class="card">
    <div class="card-head">${icon(a.category)}<h3><a href="#asset/${a.id}">${esc(a.name)}</a></h3><span class="card-sub">${esc(sub)}</span>
      <button type="button" class="icon-btn" data-action="log" data-asset="${a.id}" aria-label="Log job for ${esc(a.name)}">+</button></div>
    <div class="card-body">${tasks}</div>
  </article>`;
}

/* ------------------------------------------------------------------ list */
async function renderList() {
  const [tasks] = await Promise.all([api('api/tasks'), ensureMeta()]);
  const f = S.filters;
  const cats = [...new Set(tasks.map((t) => t.asset_category))];
  const chip = (group, val, label) => `<button type="button" class="chip" data-filter="${group}" data-value="${val}" aria-pressed="${f[group] === val}">${esc(label)}</button>`;
  const rows = tasks.filter((t) => (f.cat === 'all' || t.asset_category === f.cat) && (f.status === 'all' || t.status === f.status)
    && (!f.q || (t.name + ' ' + t.asset_name).toLowerCase().includes(f.q.toLowerCase())));
  view.innerHTML = `<div class="stack">
    <div class="section-head"><h2 class="section">All tasks</h2>
      <input class="search" type="search" placeholder="Search tasks" aria-label="Search tasks" value="${esc(f.q)}" data-filter-q></div>
    <div class="filters">${chip('cat', 'all', 'All')}${cats.map((c) => chip('cat', c, S.meta.categories[c] || c)).join('')}
      <span style="width:16px"></span>${chip('status', 'all', 'Any status')}${chip('status', 'overdue', 'Overdue')}${chip('status', 'soon', 'Due soon')}${chip('status', 'ok', 'OK')}</div>
    <div class="table-wrap"><table>
      <thead><tr><th>Status</th><th>Task</th><th>Asset</th><th>Due</th><th class="num">Countdown</th><th class="num">Miles left</th><th>Last done</th><th><span class="sr">Actions</span></th></tr></thead>
      <tbody>${rows.map((t) => `<tr>
        <td><span class="pill b-${t.status}">${STATUS_LABEL[t.status]}</span></td>
        <td><b>${esc(t.name)}</b><div class="muted mono" style="font-size:12px">${esc(intervalText(t))}</div></td>
        <td><a href="#asset/${t.asset_id}">${esc(t.asset_name)}</a></td>
        <td class="mono">${t.effective_date ? fmtDate(t.effective_date) + (t.basis === 'mileage' ? '*' : '') : '—'}</td>
        <td class="num s-${t.status}">${countdown(t)}</td>
        <td class="num">${t.miles_left != null ? t.miles_left.toLocaleString('en-GB') : '—'}</td>
        <td class="mono">${fmtDate(t.last_done_date)}</td>
        <td><div class="row" style="flex-wrap:nowrap"><button type="button" class="btn btn-sm" data-action="log" data-asset="${t.asset_id}" data-task="${t.id}">Done</button>
          <button type="button" class="btn btn-sm" data-action="edit-task" data-task="${t.id}" data-asset="${t.asset_id}">Edit</button></div></td>
      </tr>`).join('') || `<tr><td colspan="8" class="muted">No tasks match.</td></tr>`}</tbody>
    </table></div>
    <p class="muted mono" style="font-size:12px;margin:0">* estimated from average mileage</p>
  </div>`;
}

/* ------------------------------------------------------------------ timeline */
async function renderTimeline() {
  const events = await api('api/timeline?months=12');
  const now = new Date(); const months = [];
  for (let i = 0; i < 12; i++) { const d = new Date(now.getFullYear(), now.getMonth() + i, 1); months.push({ key: d.toISOString().slice(0, 7), label: d.toLocaleDateString('en-GB', { month: 'short' }), full: d.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }) }); }
  const thisKey = months[0].key;
  const byMonth = {};
  events.forEach((e) => { const k = e.date < thisKey ? thisKey : e.date.slice(0, 7); (byMonth[k] = byMonth[k] || []).push(e); });
  const strip = months.map((m) => `<a class="month" href="#tl-${m.key}" data-scroll="tl-${m.key}"><span class="month-name">${m.label}</span><span class="month-dots">${(byMonth[m.key] || []).map((e) => `<span class="dot b-${statusCls(e.status)}"></span>`).join('')}</span><span class="mono muted" style="font-size:12px">${(byMonth[m.key] || []).length || ''}</span></a>`).join('');
  const sections = months.filter((m) => byMonth[m.key]).map((m) => `<section class="tl-month" id="tl-${m.key}"><h3>${m.full}</h3>${byMonth[m.key].map((e) => `
    <div class="tl-item" style="border-left-color:var(--${statusCls(e.status) === 'overdue' ? 'over' : statusCls(e.status)})">
      <span class="tl-date">${e.overdue ? 'OVERDUE' : fmtShort(e.date).toUpperCase()}</span>
      <div class="tl-text"><b>${esc(e.asset)}</b> · ${esc(e.title)}${e.basis === 'mileage' ? ' <span class="muted mono" style="font-size:12px">(EST. BY MILEAGE)</span>' : ''}${e.overdue ? ` <span class="muted mono" style="font-size:12px">WAS ${fmtDate(e.date).toUpperCase()}</span>` : ''}</div>
      ${e.type === 'task' ? `<button type="button" class="btn btn-sm" data-action="log" data-asset="${e.asset_id}" data-task="${e.task_id}">Done</button>` : '<span class="pill b-soon">Warranty</span>'}
    </div>`).join('')}</section>`).join('');
  view.innerHTML = `<div class="stack"><div class="section-head"><h2 class="section">Next 12 months</h2></div>
    <nav class="months" aria-label="Months">${strip}</nav>
    ${sections || '<div class="empty">Nothing due in the next 12 months.</div>'}</div>`;
}

/* ------------------------------------------------------------------ documents */
async function renderDocuments() {
  const [docs, warranties, o] = await Promise.all([api('api/documents'), api('api/warranties'), S.overview ? S.overview : loadOverview()]);
  const f = S.docFilter;
  const list = docs.filter((d) => (!f.asset || String(d.asset_id) === f.asset) && (!f.kind || d.kind === f.kind)
    && (!f.q || (d.title + ' ' + d.filename + ' ' + (d.asset_name || '')).toLowerCase().includes(f.q.toLowerCase())));
  const kinds = ['invoice', 'receipt', 'warranty', 'manual', 'certificate', 'photo', 'other'];
  const wcards = warranties.map((w) => `<article class="card"><div class="card-head">${icon('other', 22)}<h3>${esc(w.name)}</h3><span class="card-sub">${esc(w.asset_name || 'GENERAL')}</span>
      <button type="button" class="icon-btn" data-action="edit-warranty" data-id="${w.id}" aria-label="Edit ${esc(w.name)} warranty"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg></button></div>
    <div class="card-body"><div class="task"><div class="task-top"><span class="task-name">${w.provider ? esc(w.provider) : 'Warranty'}</span><span class="count s-${statusCls(w.status)}">${w.days_left == null ? '—' : w.days_left < 0 ? 'EXPIRED' : countdown({ effective_days: w.days_left })}</span></div>
      ${bar({ status: w.status === 'expired' ? 'overdue' : w.status, pct: w.pct ?? (w.days_left > 0 ? 1 : 0) })}
      <div class="task-meta"><span>ENDS ${fmtDate(w.expiry_date).toUpperCase()}</span><span>${w.documents.map((d) => `<a class="doc-chip" href="api/documents/${d.id}/file" target="_blank" rel="noopener">${esc(d.title)}</a>`).join(' ')}</span></div></div></div></article>`).join('');
  view.innerHTML = `<div class="stack">
    <div class="section-head"><h2 class="section">Warranties</h2><button type="button" class="btn" data-action="new-warranty">+ Add warranty</button></div>
    ${warranties.length ? `<section class="cards">${wcards}</section>` : '<div class="empty">No warranties yet. Add appliances, boiler or car warranties to get a countdown and a reminder before they end.</div>'}
    <div class="section-head"><h2 class="section">Documents</h2><button type="button" class="btn btn-primary" data-action="upload">+ Upload</button></div>
    <div class="filters">
      <select class="search" style="min-width:180px" data-docf="asset" aria-label="Filter by asset"><option value="">All assets</option>${o.assets.map((a) => `<option value="${a.id}" ${f.asset === String(a.id) ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select>
      <select class="search" style="min-width:160px" data-docf="kind" aria-label="Filter by type"><option value="">All types</option>${kinds.map((k) => `<option value="${k}" ${f.kind === k ? 'selected' : ''}>${k[0].toUpperCase() + k.slice(1)}</option>`).join('')}</select>
      <input class="search" type="search" placeholder="Search documents" aria-label="Search documents" value="${esc(f.q)}" data-docf="q">
    </div>
    <div class="table-wrap"><table><thead><tr><th></th><th>Title</th><th>Type</th><th>Asset</th><th>Linked to</th><th>Uploaded</th><th class="num">Size</th><th></th></tr></thead>
    <tbody>${list.map(docRow).join('') || '<tr><td colspan="8" class="muted">No documents yet. Attach invoices and receipts when you log a job, or upload them here.</td></tr>'}</tbody></table></div>
  </div>`;
}
function docRow(d) {
  const isImg = (d.mime || '').startsWith('image/');
  return `<tr>
    <td>${isImg ? `<img class="thumb" src="api/documents/${d.id}/file" alt="">` : `<span class="thumb" style="display:flex;align-items:center;justify-content:center" aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--muted)" stroke-width="2"><path d="M6 3h8l4 4v14H6zM14 3v4h4"/></svg></span>`}</td>
    <td><a href="api/documents/${d.id}/file" target="_blank" rel="noopener"><b>${esc(d.title)}</b></a><div class="muted mono" style="font-size:12px">${esc(d.filename)}</div></td>
    <td><span class="pill" style="background:var(--panel-2);color:var(--text)">${esc(d.kind)}</span></td>
    <td>${d.asset_id ? `<a href="#asset/${d.asset_id}">${esc(d.asset_name)}</a>` : '—'}</td>
    <td class="muted">${d.log_title ? esc(d.log_title) + ' · ' + fmtShort(d.log_date) : d.warranty_name ? esc(d.warranty_name) + ' warranty' : '—'}</td>
    <td class="mono">${fmtDate(d.uploaded_at.slice(0, 10))}</td>
    <td class="num">${bytes(d.size)}</td>
    <td><div class="row" style="flex-wrap:nowrap"><a class="btn btn-sm" href="api/documents/${d.id}/file?download=true">Download</a>
      <button type="button" class="btn btn-sm btn-danger" data-action="delete-doc" data-id="${d.id}" aria-label="Delete ${esc(d.title)}">Delete</button></div></td></tr>`;
}

/* ------------------------------------------------------------------ costs */
async function renderCosts() {
  const c = await api('api/costs');
  const years = c.by_year.map((y) => y.year);
  const year = S.costYear && years.includes(S.costYear) ? S.costYear : (years[0] || String(new Date().getFullYear()));
  const yTotal = (c.by_year.find((y) => y.year === year) || { total: 0, jobs: 0 });
  const hbars = (items, label, max) => items.map((i) => `<div class="hbar-row"><span>${esc(label(i))}</span><div class="hbar" role="img" aria-label="${money(i.total)}"><span style="width:${max ? Math.max(2, i.total / max * 100) : 0}%"></span></div><span class="mono" style="text-align:right">${money(i.total)}</span></div>`).join('');
  const assetsY = c.by_asset.filter((a) => a.year === year);
  const catsY = c.by_category.filter((a) => a.year === year);
  const maxY = Math.max(0, ...c.by_year.map((y) => y.total));
  view.innerHTML = `<div class="stack">
    <div class="section-head"><h2 class="section">Costs</h2>
      <div class="filters">${years.map((y) => `<button type="button" class="chip" data-year="${y}" aria-pressed="${y === year}">${y}</button>`).join('')}</div></div>
    <section class="tiles"><div class="tile" style="border-top-color:var(--accent)"><span class="tile-label">Spent in ${year}</span><span class="tile-value">${money(yTotal.total)}</span></div>
      <div class="tile"><span class="tile-label">Jobs with a cost</span><span class="tile-value">${yTotal.jobs}</span></div>
      <div class="tile"><span class="tile-label">All-time</span><span class="tile-value">${money(c.by_year.reduce((s, y) => s + y.total, 0))}</span></div></section>
    <div class="grid-2">
      <div class="panel"><h3>By asset · ${year}</h3>${hbars(assetsY, (i) => i.name, Math.max(0, ...assetsY.map((i) => i.total))) || '<span class="muted">No costs logged.</span>'}</div>
      <div class="panel"><h3>By category · ${year}</h3>${hbars(catsY, (i) => i.label, Math.max(0, ...catsY.map((i) => i.total))) || '<span class="muted">No costs logged.</span>'}</div>
      <div class="panel"><h3>By year</h3>${hbars(c.by_year, (i) => i.year, maxY) || '<span class="muted">No costs logged.</span>'}</div>
      <div class="panel"><h3>Lifetime per asset</h3>${hbars(c.lifetime.filter((l) => l.total > 0), (i) => i.name, Math.max(0, ...c.lifetime.map((i) => i.total))) || '<span class="muted">No costs logged.</span>'}</div>
    </div>
    <h2 class="section">Recent jobs</h2>
    <div class="table-wrap"><table><thead><tr><th>Date</th><th>Job</th><th>Asset</th><th>Done by</th><th class="num">Mileage</th><th class="num">Cost</th></tr></thead>
    <tbody>${c.recent.map((l) => `<tr><td class="mono">${fmtDate(l.date)}</td><td>${esc(l.title)}</td><td><a href="#asset/${l.asset_id}">${esc(l.asset_name)}</a></td><td class="muted">${esc(l.provider || '—')}</td><td class="num">${l.mileage != null ? Math.round(l.mileage).toLocaleString('en-GB') : '—'}</td><td class="num">${money(l.cost)}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">Nothing logged yet.</td></tr>'}</tbody></table></div>
  </div>`;
}

/* ------------------------------------------------------------------ asset detail */
async function renderAsset(id) {
  const [a] = await Promise.all([api(`api/assets/${id}`), ensureMeta()]);
  const isVeh = a.category === 'vehicle';
  const facts = [
    ['Type', a.category_label],
    a.make || a.model ? ['Make', `${a.make} ${a.model}`.trim()] : null,
    a.registration ? ['Reg', a.registration] : null,
    a.mileage != null ? ['Mileage', miles(a.mileage) + (a.odometer_entity ? ' (live from HA)' : '')] : null,
    a.miles_per_day ? ['Average', `${a.miles_per_day} mi/day`] : null,
    a.purchase_date ? ['Bought', fmtDate(a.purchase_date)] : null,
  ].filter(Boolean).map(([k, v]) => `<span>${k.toUpperCase()} <b>${esc(v)}</b></span>`).join('');
  const tasks = a.tasks.map((t) => `<div class="panel" style="gap:8px">
      <div class="task-top"><span class="task-name">${esc(t.name)}</span><span class="count s-${t.status}">${countdown(t)}</span></div>
      ${bar(t)}
      <div class="task-meta"><span>${esc(intervalText(t).toUpperCase())}${taskMeta(t) ? ' · ' + esc(taskMeta(t)) : ''} · LAST ${fmtDate(t.last_done_date).toUpperCase()}${t.last_done_mileage != null ? ' @ ' + miles(t.last_done_mileage).toUpperCase() : ''}</span>
        <span class="row" style="flex-wrap:nowrap"><button type="button" class="btn btn-sm" data-action="log" data-asset="${a.id}" data-task="${t.id}">Done</button>
        <button type="button" class="btn btn-sm" data-action="edit-task" data-asset="${a.id}" data-task="${t.id}">Edit</button></span></div>
    </div>`).join('') || '<div class="empty">No tasks yet.</div>';
  const logs = a.logs.map((l) => `<div class="log-item">
      <div class="log-top"><span class="log-title">${esc(l.title)}</span><span class="mono">${fmtDate(l.date)}</span></div>
      <div class="facts">${l.cost != null ? `<span>COST <b>${money(l.cost)}</b></span>` : ''}${l.mileage != null ? `<span>MILEAGE <b>${miles(l.mileage)}</b></span>` : ''}${l.provider ? `<span>BY <b>${esc(l.provider)}</b></span>` : ''}${l.user ? `<span>LOGGED BY <b>${esc(l.user)}</b></span>` : ''}</div>
      ${l.notes ? `<div class="muted" style="white-space:pre-line">${esc(l.notes)}</div>` : ''}
      <div class="row">${l.documents.map((d) => `<a class="doc-chip" href="api/documents/${d.id}/file" target="_blank" rel="noopener">${esc(d.title)}</a>`).join('')}
        <button type="button" class="btn btn-sm" data-action="upload" data-asset="${a.id}" data-log="${l.id}">+ Attach</button>
        <button type="button" class="btn btn-sm" data-action="edit-log" data-id="${l.id}" data-asset="${a.id}">Edit</button></div>
    </div>`).join('') || '<div class="empty">No jobs logged yet.</div>';
  const mot = a.mot_tests.length ? `<h2 class="section">MOT history</h2><div class="table-wrap"><table><thead><tr><th>Date</th><th>Result</th><th class="num">Mileage</th><th>Expires</th><th>Advisories / defects</th></tr></thead><tbody>
    ${a.mot_tests.map((m) => `<tr><td class="mono">${fmtDate(m.completed_date)}</td><td><span class="pill ${m.result === 'PASSED' ? 'b-ok' : 'b-overdue'}">${esc(m.result)}</span></td><td class="num">${m.odometer != null ? Math.round(m.odometer).toLocaleString('en-GB') + ' ' + esc((m.odometer_unit || '').toLowerCase()) : '—'}</td><td class="mono">${fmtDate(m.expiry_date)}</td>
      <td>${m.defects ? `<details><summary>${m.defects.split('\n').length} item(s)</summary><div class="muted" style="white-space:pre-line;font-size:14px">${esc(m.defects)}</div></details>` : '<span class="muted">None</span>'}</td></tr>`).join('')}</tbody></table></div>` : '';
  const docs = a.documents.length ? `<div class="table-wrap"><table><tbody>${a.documents.map((d) => docRow({ ...d, asset_name: a.name })).join('')}</tbody></table></div>` : '<div class="empty">No documents yet.</div>';
  const warr = a.warranties.map((w) => `<div class="panel" style="gap:8px"><div class="task-top"><span class="task-name">${esc(w.name)} warranty</span><span class="count s-${statusCls(w.status)}">${w.days_left < 0 ? 'EXPIRED' : countdown({ effective_days: w.days_left })}</span></div>
    ${bar({ status: w.status === 'expired' ? 'overdue' : w.status, pct: w.pct ?? 1 })}<div class="task-meta"><span>ENDS ${fmtDate(w.expiry_date).toUpperCase()}${w.provider ? ' · ' + esc(w.provider.toUpperCase()) : ''}</span><button type="button" class="btn btn-sm" data-action="edit-warranty" data-id="${w.id}">Edit</button></div></div>`).join('');

  view.innerHTML = `<div class="stack">
    <a href="#overview" class="mono" style="font-size:13px">← OVERVIEW</a>
    <div class="detail-head"><div class="row" style="gap:14px">${icon(a.category, 36)}<div><h1>${esc(a.name)}</h1><div class="facts">${facts}</div></div></div>
      <div class="row"><button type="button" class="btn btn-primary" data-action="log" data-asset="${a.id}">+ Log job</button>
        <button type="button" class="btn" data-action="new-task" data-asset="${a.id}">+ Task</button>
        ${isVeh && a.registration ? `<button type="button" class="btn" data-action="dvsa" data-asset="${a.id}" ${S.meta.dvsa_configured ? '' : 'title="Add DVSA API details in the add-on configuration"'}>DVSA refresh</button>` : ''}
        <button type="button" class="btn" data-action="edit-asset" data-asset="${a.id}">Edit</button></div></div>
    ${a.description || a.notes ? `<p class="muted" style="margin:0;white-space:pre-line">${esc([a.description, a.notes].filter(Boolean).join('\n'))}</p>` : ''}
    <div class="grid-2" style="align-items:start">
      <div class="stack"><h2 class="section">Tasks</h2>${tasks}${warr ? `<h2 class="section">Warranties</h2>${warr}` : ''}</div>
      <div class="stack"><div class="section-head"><h2 class="section">Service history</h2></div>${logs}</div>
    </div>
    ${mot}
    <div class="section-head"><h2 class="section">Documents</h2><div class="row"><button type="button" class="btn" data-action="new-warranty" data-asset="${a.id}">+ Warranty</button><button type="button" class="btn" data-action="upload" data-asset="${a.id}">+ Upload</button></div></div>
    ${docs}
  </div>`;
}

/* ------------------------------------------------------------------ modal / forms */
const modal = $('#modal');
let modalSubmit = null;
function openModal(title, body, submitLabel, onSubmit, extraFoot = '') {
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = body + '<p class="error" id="form-error" hidden></p>';
  $('#modal-foot').innerHTML = `${extraFoot}<span style="flex:1"></span><button type="button" class="btn" data-action="close-modal">Cancel</button><button type="submit" class="btn btn-primary">${esc(submitLabel)}</button>`;
  modalSubmit = onSubmit;
  modal.showModal();
  const first = $('#modal-body input:not([type=hidden]):not([type=checkbox]), #modal-body select');
  if (first) first.focus();
}
const closeModal = () => { modal.close(); modalSubmit = null; };
$('#modal-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!modalSubmit) return;
  const btn = $('#modal-foot button[type=submit]'); btn.disabled = true;
  try { await modalSubmit(new FormData(e.target)); closeModal(); refresh(); } catch (err) { const el = $('#form-error'); el.hidden = false; el.textContent = err.message; } finally { btn.disabled = false; }
});
const num = (v) => (v === '' || v == null ? null : Number(v));
const fld = (id, label, input, hint = '') => `<div class="field"><label for="${id}">${label}</label>${input.replace('<input', `<input id="${id}"`).replace('<select', `<select id="${id}"`).replace('<textarea', `<textarea id="${id}"`)}${hint ? `<span class="hint">${hint}</span>` : ''}</div>`;
async function ensureMeta() { if (!S.meta) S.meta = await api('api/meta'); return S.meta; }
async function ensureOverview() { return S.overview || loadOverview(); }

async function assetForm(asset) {
  await ensureMeta();
  const a = asset || { category: 'vehicle', name: '' };
  const cats = Object.entries(S.meta.categories).map(([k, v]) => `<option value="${k}" ${a.category === k ? 'selected' : ''}>${esc(v)}</option>`).join('');
  let odo = [];
  try { odo = await api('api/ha/odometers'); } catch (_) { /* HA not available */ }
  const odoOpts = `<option value="">None – enter mileage manually</option>` + odo.map((o) => `<option value="${esc(o.entity_id)}" ${a.odometer_entity === o.entity_id ? 'selected' : ''}>${esc(o.name)} (${esc(o.state)} ${esc(o.unit)})</option>`).join('')
    + (a.odometer_entity && !odo.find((o) => o.entity_id === a.odometer_entity) ? `<option value="${esc(a.odometer_entity)}" selected>${esc(a.odometer_entity)}</option>` : '');
  const body = `
    <div class="fields">${fld('f-name', 'Name', `<input name="name" required value="${esc(a.name)}" placeholder="e.g. Jaguar I-Pace">`)}
    ${fld('f-cat', 'Type', `<select name="category">${cats}</select>`)}</div>
    <div class="fields veh">${fld('f-make', 'Make', `<input name="make" value="${esc(a.make || '')}">`)}${fld('f-model', 'Model', `<input name="model" value="${esc(a.model || '')}">`)}
    ${fld('f-reg', 'Registration', `<input name="registration" value="${esc(a.registration || '')}" placeholder="AB12 CDE" style="text-transform:uppercase">`, 'Used for the DVSA MOT lookup')}</div>
    <div class="fields veh">${fld('f-odo', 'Odometer sensor', `<select name="odometer_entity">${odoOpts}</select>`, 'Mileage is read live from Home Assistant')}
    ${fld('f-mil', 'Current mileage', `<input name="manual_mileage" type="number" min="0" step="1" value="${a.manual_mileage ?? ''}">`, 'Only needed without a sensor')}</div>
    <div class="fields">${fld('f-desc', 'Description', `<input name="description" value="${esc(a.description || '')}" placeholder="e.g. Worcester Bosch 8000, loft">`)}
    ${fld('f-pd', 'Bought / installed', `<input name="purchase_date" type="date" value="${esc(a.purchase_date || '')}">`)}</div>
    ${fld('f-notes', 'Notes', `<textarea name="notes">${esc(a.notes || '')}</textarea>`)}
    ${asset ? `<label class="check"><input type="checkbox" name="archived" ${a.archived ? 'checked' : ''}> Archive (hide from overview)</label>` : `<div class="field"><span class="label">Suggested tasks</span><span class="hint">Tick what applies. Add the date it was last done to start the countdown straight away.</span><div class="stack" style="gap:6px" id="presets"></div></div>`}`;
  const extra = asset ? `<button type="button" class="btn btn-danger" data-action="delete-asset" data-asset="${a.id}">Delete</button>` : '';
  openModal(asset ? 'Edit asset' : 'Add asset', body, asset ? 'Save' : 'Add asset', async (fd) => {
    const data = Object.fromEntries(fd.entries());
    if (!data.name.trim()) throw new Error('Give it a name.');
    const payload = { name: data.name.trim(), category: data.category, make: data.make || '', model: data.model || '', registration: data.registration || '', odometer_entity: data.odometer_entity || '',
      manual_mileage: num(data.manual_mileage), description: data.description || '', purchase_date: data.purchase_date || null, notes: data.notes || '', archived: !!data.archived, tasks: [] };
    if (!asset) {
      $$('#presets .preset').forEach((row) => {
        if (!$('input[type=checkbox]', row).checked) return;
        const p = JSON.parse(row.dataset.preset);
        payload.tasks.push({ ...p, last_done_date: $('input[type=date]', row).value || null, last_done_mileage: num(($('input[type=number]', row) || {}).value) });
      });
      const r = await api('api/assets', { method: 'POST', body: payload });
      toast(`${payload.name} added`);
      location.hash = `asset/${r.id}`;
    } else {
      await api(`api/assets/${asset.id}`, { method: 'PUT', body: payload });
      toast('Saved');
    }
  }, extra);
  const sync = () => {
    const cat = $('#f-cat').value;
    $$('.veh', modal).forEach((el) => { el.hidden = cat !== 'vehicle'; });
    if (!asset) {
      $('#presets').innerHTML = (S.meta.presets[cat] || []).map((p) => `<div class="preset" data-preset='${esc(JSON.stringify(p))}'>
        <input type="checkbox" checked aria-label="Include ${esc(p.name)}">
        <div><div>${esc(p.name)}</div><div class="interval">${esc(intervalText(p).toUpperCase())}</div></div>
        <div class="last" style="display:flex;gap:6px"><input type="date" aria-label="${esc(p.name)} last done">${p.interval_miles ? `<input type="number" placeholder="at mi" aria-label="${esc(p.name)} mileage when last done" style="max-width:90px">` : ''}</div></div>`).join('') || '<span class="muted">No suggestions for this type. Add tasks after creating it.</span>';
    }
  };
  $('#f-cat').addEventListener('change', sync); sync();
}

async function taskForm(assetId, taskId) {
  const a = await api(`api/assets/${assetId}`);
  const t = taskId ? a.tasks.find((x) => x.id === Number(taskId)) : { name: '', interval_value: 12, interval_unit: 'months', notify: 1 };
  const units = ['days', 'weeks', 'months', 'years'].map((u) => `<option ${t.interval_unit === u ? 'selected' : ''}>${u}</option>`).join('');
  const veh = a.category === 'vehicle' || a.odometer_entity;
  const body = `${fld('t-name', 'Task', `<input name="name" required value="${esc(t.name)}" placeholder="e.g. Annual service">`)}
    <div class="fields">${fld('t-iv', 'Every', `<input name="interval_value" type="number" min="1" value="${t.interval_value ?? ''}">`)}${fld('t-iu', 'Unit', `<select name="interval_unit">${units}</select>`)}
    ${veh ? fld('t-im', 'Or every (miles)', `<input name="interval_miles" type="number" min="1" value="${t.interval_miles ?? ''}">`, 'Whichever comes first') : ''}</div>
    <div class="fields">${fld('t-ld', 'Last done', `<input name="last_done_date" type="date" value="${esc(t.last_done_date || '')}">`)}
    ${veh ? fld('t-lm', 'Mileage when done', `<input name="last_done_mileage" type="number" min="0" value="${t.last_done_mileage ?? ''}">`) : ''}
    ${fld('t-fd', 'Fixed due date', `<input name="fixed_due_date" type="date" value="${esc(t.fixed_due_date || '')}">`, 'Optional. Use for MOT, renewals, certificates')}</div>
    ${fld('t-notes', 'Notes', `<textarea name="notes">${esc(t.notes || '')}</textarea>`)}
    <label class="check"><input type="checkbox" name="notify" ${t.notify ? 'checked' : ''}> Send reminders for this task</label>`;
  const extra = taskId ? `<button type="button" class="btn btn-danger" data-action="delete-task" data-task="${taskId}">Delete</button>` : '';
  openModal(taskId ? `Edit task · ${a.name}` : `New task · ${a.name}`, body, 'Save', async (fd) => {
    const d = Object.fromEntries(fd.entries());
    if (!d.name.trim()) throw new Error('Name the task.');
    const payload = { name: d.name.trim(), interval_value: num(d.interval_value), interval_unit: d.interval_unit, interval_miles: num(d.interval_miles),
      last_done_date: d.last_done_date || null, last_done_mileage: num(d.last_done_mileage), fixed_due_date: d.fixed_due_date || null, notes: d.notes || '', notify: !!d.notify };
    if (!payload.interval_value && !payload.interval_miles && !payload.fixed_due_date) throw new Error('Set an interval, a mileage interval or a fixed due date.');
    if (taskId) await api(`api/tasks/${taskId}`, { method: 'PUT', body: payload }); else await api(`api/assets/${assetId}/tasks`, { method: 'POST', body: payload });
    toast('Task saved');
  }, extra);
}

const KIND_OPTS = (sel = 'invoice') => ['invoice', 'receipt', 'warranty', 'manual', 'certificate', 'photo', 'other'].map((k) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${k[0].toUpperCase() + k.slice(1)}</option>`).join('');

async function logForm(assetId, taskId, logId) {
  const o = await ensureOverview();
  if (!o.assets.length) { toast('Add an asset first'); return assetForm(); }
  let existing = null;
  if (logId) { const a = await api(`api/assets/${assetId}`); existing = a.logs.find((l) => l.id === Number(logId)); }
  const assetOpts = o.assets.map((a) => `<option value="${a.id}" ${String(a.id) === String(assetId) ? 'selected' : ''}>${esc(a.name)}</option>`).join('');
  const body = `${existing ? '' : fld('l-asset', 'Asset', `<select name="asset_id">${assetOpts}</select>`)}
    ${existing ? '' : '<div class="field"><span class="label">What was done</span><div id="l-tasks" class="stack" style="gap:2px"></div></div>'}
    ${fld('l-title', existing ? 'Job' : 'Job title (optional)', `<input name="title" value="${esc(existing?.title || '')}" placeholder="Defaults to the ticked tasks">`)}
    <div class="fields">${fld('l-date', 'Date', `<input name="date" type="date" required value="${esc(existing?.date || todayISO())}">`)}
    <div class="lveh">${fld('l-mil', 'Mileage', `<input name="mileage" type="number" min="0" value="${existing?.mileage ?? ''}">`)}</div>
    ${fld('l-cost', 'Cost (£)', `<input name="cost" type="number" min="0" step="0.01" value="${existing?.cost ?? ''}">`)}</div>
    ${fld('l-prov', 'Done by', `<input name="provider" value="${esc(existing?.provider || '')}" placeholder="Garage, engineer or yourself">`)}
    ${fld('l-notes', 'Notes', `<textarea name="notes" placeholder="Parts used, advisories, things to watch">${esc(existing?.notes || '')}</textarea>`)}
    ${existing ? '' : `<div class="fields">${fld('l-files', 'Invoices / receipts / photos', `<input name="files" type="file" multiple accept="image/*,application/pdf,.doc,.docx,.xls,.xlsx,.txt">`)}${fld('l-kind', 'Type', `<select name="kind">${KIND_OPTS()}</select>`)}</div>`}`;
  const extra = existing ? `<button type="button" class="btn btn-danger" data-action="delete-log" data-id="${existing.id}">Delete</button>` : '';
  openModal(existing ? 'Edit job' : 'Log a job', body, existing ? 'Save' : 'Log job', async (fd) => {
    const d = Object.fromEntries(fd.entries());
    const payload = { asset_id: Number(existing ? assetId : d.asset_id), date: d.date, title: d.title || '', mileage: num(d.mileage), cost: num(d.cost), provider: d.provider || '', notes: d.notes || '',
      task_ids: $$('#l-tasks input:checked').map((c) => Number(c.value)) };
    if (!payload.date) throw new Error('Pick a date.');
    if (existing) { await api(`api/logs/${existing.id}`, { method: 'PUT', body: payload }); toast('Saved'); return; }
    if (!payload.task_ids.length && !payload.title.trim()) throw new Error('Tick a task or give the job a title.');
    const r = await api('api/logs', { method: 'POST', body: payload });
    const files = fd.getAll('files').filter((f) => f && f.size);
    for (const f of files) {
      const up = new FormData(); up.append('file', f); up.append('kind', d.kind); up.append('log_id', r.id); up.append('asset_id', payload.asset_id);
      await api('api/documents', { method: 'POST', body: up });
    }
    toast(`Logged${files.length ? ` with ${files.length} file${files.length > 1 ? 's' : ''}` : ''}`);
  }, extra);
  if (existing) { $('.lveh', modal).hidden = false; return; }
  const sync = () => {
    const a = o.assets.find((x) => String(x.id) === $('#l-asset').value);
    $('#l-tasks').innerHTML = a.tasks.map((t) => `<label class="check"><input type="checkbox" value="${t.id}" ${String(t.id) === String(taskId) ? 'checked' : ''}> ${esc(t.name)} <span class="muted mono" style="font-size:12px">${countdown(t)}</span></label>`).join('') || '<span class="muted">No tasks on this asset. Use a job title instead.</span>';
    const veh = a.category === 'vehicle' || a.mileage != null;
    $('.lveh', modal).hidden = !veh;
    $('#l-mil').value = veh && a.mileage != null ? a.mileage : '';
    taskId = null;
  };
  $('#l-asset').addEventListener('change', sync); sync();
}

async function uploadForm(assetId, logId, warrantyId) {
  const o = await ensureOverview();
  const assetOpts = `<option value="">General (no asset)</option>` + o.assets.map((a) => `<option value="${a.id}" ${String(a.id) === String(assetId) ? 'selected' : ''}>${esc(a.name)}</option>`).join('');
  const body = `${fld('u-files', 'Files', `<input name="files" type="file" multiple required>`)}
    <div class="fields">${fld('u-title', 'Title (optional)', `<input name="title" placeholder="Defaults to the file name">`)}${fld('u-kind', 'Type', `<select name="kind">${KIND_OPTS(warrantyId ? 'warranty' : 'invoice')}</select>`)}</div>
    ${logId ? '' : fld('u-asset', 'Asset', `<select name="asset_id">${assetOpts}</select>`)}`;
  openModal('Upload documents', body, 'Upload', async (fd) => {
    const files = fd.getAll('files').filter((f) => f && f.size);
    if (!files.length) throw new Error('Choose at least one file.');
    for (const f of files) {
      const up = new FormData(); up.append('file', f); up.append('kind', fd.get('kind'));
      if (fd.get('title')) up.append('title', files.length > 1 ? `${fd.get('title')} – ${f.name}` : fd.get('title'));
      const aid = logId ? assetId : fd.get('asset_id'); if (aid) up.append('asset_id', aid);
      if (logId) up.append('log_id', logId);
      if (warrantyId) up.append('warranty_id', warrantyId);
      await api('api/documents', { method: 'POST', body: up });
    }
    toast(`Uploaded ${files.length} file${files.length > 1 ? 's' : ''}`);
  });
}

async function warrantyForm(id, assetId) {
  const o = await ensureOverview();
  const all = id ? await api('api/warranties') : [];
  const w = id ? all.find((x) => x.id === Number(id)) : { asset_id: assetId ? Number(assetId) : null, name: '', provider: '', start_date: '', expiry_date: '', notes: '' };
  const assetOpts = `<option value="">General (no asset)</option>` + o.assets.map((a) => `<option value="${a.id}" ${a.id === w.asset_id ? 'selected' : ''}>${esc(a.name)}</option>`).join('');
  const body = `<div class="fields">${fld('w-name', 'Item', `<input name="name" required value="${esc(w.name)}" placeholder="e.g. Dishwasher, boiler, battery">`)}${fld('w-asset', 'Asset', `<select name="asset_id">${assetOpts}</select>`)}</div>
    <div class="fields">${fld('w-prov', 'Provider', `<input name="provider" value="${esc(w.provider || '')}">`)}${fld('w-start', 'Starts', `<input name="start_date" type="date" value="${esc(w.start_date || '')}">`)}${fld('w-exp', 'Ends', `<input name="expiry_date" type="date" required value="${esc(w.expiry_date || '')}">`)}</div>
    ${fld('w-notes', 'Notes', `<textarea name="notes" placeholder="Claim number, what's covered">${esc(w.notes || '')}</textarea>`)}
    ${fld('w-files', id ? 'Add documents' : 'Warranty documents / receipt', `<input name="files" type="file" multiple>`)}`;
  const extra = id ? `<button type="button" class="btn btn-danger" data-action="delete-warranty" data-id="${id}">Delete</button>` : '';
  openModal(id ? 'Edit warranty' : 'Add warranty', body, 'Save', async (fd) => {
    const d = Object.fromEntries(fd.entries());
    if (!d.name.trim() || !d.expiry_date) throw new Error('Name and end date are required.');
    const payload = { asset_id: d.asset_id ? Number(d.asset_id) : null, name: d.name.trim(), provider: d.provider || '', start_date: d.start_date || null, expiry_date: d.expiry_date, notes: d.notes || '' };
    let wid = id;
    if (id) await api(`api/warranties/${id}`, { method: 'PUT', body: payload }); else wid = (await api('api/warranties', { method: 'POST', body: payload })).id;
    for (const f of fd.getAll('files').filter((x) => x && x.size)) {
      const up = new FormData(); up.append('file', f); up.append('kind', 'warranty'); up.append('warranty_id', wid); if (payload.asset_id) up.append('asset_id', payload.asset_id);
      await api('api/documents', { method: 'POST', body: up });
    }
    toast('Warranty saved');
  }, extra);
}

/* ------------------------------------------------------------------ events */
document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-action],[data-filter],[data-year],[data-scroll]');
  if (!el) return;
  const d = el.dataset;
  if (d.scroll) { e.preventDefault(); const t = document.getElementById(d.scroll); if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' }); return; }
  if (d.filter) { S.filters[d.filter] = d.value; return renderList(); }
  if (d.year) { S.costYear = d.year; return renderCosts(); }
  const confirmDel = (what) => window.confirm(`Delete ${what}? This can't be undone.`);
  try {
    switch (d.action) {
      case 'close-modal': closeModal(); break;
      case 'log': await logForm(d.asset || (location.hash.startsWith('#asset/') ? location.hash.split('/')[1] : ''), d.task); break;
      case 'new-asset': await assetForm(); break;
      case 'edit-asset': await assetForm(await api(`api/assets/${d.asset}`)); break;
      case 'new-task': await taskForm(d.asset); break;
      case 'edit-task': await taskForm(d.asset, d.task); break;
      case 'edit-log': await logForm(d.asset, null, d.id); break;
      case 'upload': await uploadForm(d.asset, d.log); break;
      case 'new-warranty': await warrantyForm(null, d.asset); break;
      case 'edit-warranty': await warrantyForm(d.id); break;
      case 'delete-asset': if (confirmDel('this asset, its tasks, history and documents')) { await api(`api/assets/${d.asset}`, { method: 'DELETE' }); closeModal(); toast('Asset deleted'); location.hash = 'overview'; } break;
      case 'delete-task': if (confirmDel('this task')) { await api(`api/tasks/${d.task}`, { method: 'DELETE' }); closeModal(); toast('Task deleted'); refresh(); } break;
      case 'delete-log': if (confirmDel('this job')) { await api(`api/logs/${d.id}`, { method: 'DELETE' }); closeModal(); toast('Job deleted'); refresh(); } break;
      case 'delete-warranty': if (confirmDel('this warranty')) { await api(`api/warranties/${d.id}`, { method: 'DELETE' }); closeModal(); toast('Warranty deleted'); refresh(); } break;
      case 'delete-doc': if (confirmDel('this document')) { await api(`api/documents/${d.id}`, { method: 'DELETE' }); toast('Document deleted'); refresh(); } break;
      case 'dvsa': {
        el.disabled = true; el.textContent = 'Checking…';
        try { const r = await api(`api/assets/${d.asset}/dvsa`, { method: 'POST' }); toast(`MOT due ${fmtDate(r.due_date)} · ${r.tests} tests imported`); refresh(); }
        finally { el.disabled = false; el.textContent = 'DVSA refresh'; }
        break;
      }
      default: break;
    }
  } catch (err) { toast(err.message, true); }
});
document.addEventListener('input', (e) => {
  if (e.target.matches('[data-filter-q]')) { S.filters.q = e.target.value; clearTimeout(S._qt); S._qt = setTimeout(async () => { await renderList(); const i = $('[data-filter-q]'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }, 250); }
  if (e.target.matches('input[data-docf]')) { S.docFilter.q = e.target.value; clearTimeout(S._dt); S._dt = setTimeout(async () => { await renderDocuments(); const i = $('input[data-docf]'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }, 250); }
});
document.addEventListener('change', (e) => {
  if (e.target.matches('select[data-docf]')) { S.docFilter[e.target.dataset.docf] = e.target.value; renderDocuments(); }
});

/* ------------------------------------------------------------------ boot */
(async () => {
  try {
    await ensureMeta();
    $('#foot-info').textContent = `M.A.S.H. v${S.meta.version}${S.meta.ha_connected ? '' : ' · not connected to Home Assistant'}${S.meta.dvsa_configured ? ' · DVSA connected' : ''}`;
  } catch (_) { /* shown in view */ }
  route();
  setInterval(() => { if (!modal.open && (location.hash === '' || location.hash === '#overview')) renderOverview().catch(() => {}); }, 120000);
})();
