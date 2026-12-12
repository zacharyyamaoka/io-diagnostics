// The State and Configuration tabs of the entity page, as a tree (docs/peps/0023; Zach, 2026-12-11: "very, very standard" for every
// part). The splice the babble round picked (reports/state-config-proposals-2026-12-11.html):
//   State          = V1 "tview workbench": every field in its dot-path folder (value, unit, an optional sparkline column, a + / × plot
//                    button) on the left, a resizable plot pane on the right that you add fields to (overlay / stack, 10 / 60 / 120 s,
//                    pause, clear, a legend with now and min…max), one line on top that answers "is anything out of its limits?" in words.
//   Configuration  = V2 "folder list, unfold in place": two sections, "Applies live" and "Applies after a restart" (the config record's
//                    `applies`, which the HARDWARE declares; absent = live), each a folded folder tree with counts and badges
//                    (● unsaved, ↻ pending, ⚠ ≠ expected, ≠ default), filter chips, inline edit (click a value, Enter), an inline safety
//                    confirm, and a sticky bar only while something is pending.
//   Both tabs      = V3's go-to-path box (prefix suggestions; Enter jumps to the path) and V5's fuzzy dot-segment search ("pid kp" ->
//                    servo.pid_position.kp).
// Everything renders from the host's records, never from a driver or a key name: State from the `state` Measurements (/api/v1/values)
// or the contract page's `reading` (/api/v1/reading), Configuration from the `config` records (value / stored / default / expected /
// writable / type / safety / applies). Editing is the edit session of docs/state-config-v1.md §8, unchanged: detail/d6-rows.js owns the
// token, the heartbeat, the writes and their answers; this file only draws them and forwards the clicks.
//
//   IOStateConfig.tree(rows)              -> {name, path, children, rows, count}: folders from each row's `segs`, single-folder chains joined
//   IOStateConfig.matcher(query)          -> key => bool: V5's fuzzy dot-segment match, or null for an empty query
//   IOStateConfig.suggestions(query, rows) -> [{path, folder, count}]: V3's go-to-path list (prefix matches first, shallow first)
//   IOStateConfig.rowsFromGroups(groups, rings, multi) / rowsFromReading(cp, live) -> State rows
//   IOStateConfig.readingFields(cp)       -> the dotted fields /api/v1/reading is asked for (every plottable field of the reading)
//   IOStateConfig.configRows(detail, settings) -> Configuration rows (the records, plus a contract settings field no record carries)
//   IOStateConfig.applies(row)            -> 'live' | 'restart'
//   IOStateConfig.stateHtml(env) / configHtml(env) -> the tab's HTML; wire(container, live) its clicks, keys and drags
'use strict';
(function (root) {
  const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const natural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });
  const KEY = 'io-diagnostics.sc.';
  const read = (key, fallback) => { try { const v = localStorage.getItem(KEY + key); return v === null ? fallback : JSON.parse(v); } catch (_) { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(KEY + key, JSON.stringify(value)); } catch (_) { /* private window: this page only */ } };
  const PAGE = 100;          // rows of one folder drawn at once ("Show 100 more"): a 2116-row board stays fast
  const SEARCH_CAP = 400;    // rows a search or a filter draws unfolded at most
  const WINDOWS = [10, 60, 120];
  const SPARK_S = 30;
  const DOTTED = /^[A-Za-z0-9_\-[\]]+(\.[A-Za-z0-9_\-[\]]+)*$/;
  const CP = () => root.IOContractPage;

  // ------------------------------------------------------------------------------------------------ the model ----
  const segsOf = (name) => (DOTTED.test(String(name)) ? String(name).split('.') : [String(name)]);
  // folders from each row's `segs` (dot notation, docs/state-config-v1.md §9); a chain of folders that each hold only one folder is one
  // row ("sources.0"); folders first, natural order
  function tree(rows, { compact = true, sort = true } = {}) {
    const top = { name: '', path: '', children: [], rows: [], count: 0, byName: new Map() };
    for (const row of rows) {
      let node = top;
      const segs = row.segs || segsOf(row.key);
      for (let i = 0; i < segs.length - 1; i += 1) {
        let next = node.byName.get(segs[i]);
        if (!next) {
          next = { name: segs[i], path: segs.slice(0, i + 1).join('.'), children: [], rows: [], count: 0, byName: new Map() };
          node.byName.set(segs[i], next);
          node.children.push(next);
        }
        node = next;
      }
      node.rows.push(row);
    }
    (function finish(node) {
      node.children.forEach(finish);
      if (compact) {
        node.children = node.children.map((child) => {
          let c = child;
          while (!c.rows.length && c.children.length === 1) { const g = c.children[0]; c = { ...g, name: `${c.name}.${g.name}` }; }
          return c;
        });
      }
      node.children.sort((a, b) => natural(a.name, b.name));
      if (sort) node.rows.sort((a, b) => natural(a.key, b.key));
      node.count = node.rows.length + node.children.reduce((n, c) => n + c.count, 0);
      delete node.byName;
    })(top);
    return top;
  }
  const leafName = (row, node) => (node && node.path && row.key.startsWith(`${node.path}.`) ? row.key.slice(node.path.length + 1) : row.key);
  // V5: every word of the query (split on spaces and dots) is found in a dot segment, in order: "pid kp" -> servo.pid_position.kp
  function matcher(query) {
    const words = String(query || '').trim().toLowerCase().split(/[.\s]+/).filter(Boolean);
    if (!words.length) return null;
    return (key) => {
      const segs = String(key).toLowerCase().split('.');
      let at = 0;
      for (const word of words) {
        while (at < segs.length && !segs[at].includes(word)) at += 1;
        if (at >= segs.length) return false;
        at += 1;
      }
      return true;
    };
  }
  // V3: the paths (folders with their size, and keys) that contain the typed text; those that start with it first, shallow before deep
  function suggestions(query, rows, limit = 10) {
    const q = String(query || '').trim().toLowerCase();
    if (!q) return { list: [], total: 0 };
    const folders = new Map();
    for (const row of rows) { const segs = row.key.split('.'); for (let i = 1; i < segs.length; i += 1) { const p = segs.slice(0, i).join('.'); folders.set(p, (folders.get(p) || 0) + 1); } }
    const all = [...[...folders].map(([path, count]) => ({ path, folder: true, count })), ...rows.map((row) => ({ path: row.key, folder: false, count: 0 }))];
    const pre = [], mid = [];
    for (const item of all) { const at = item.path.toLowerCase().indexOf(q); if (at === 0) pre.push(item); else if (at > 0) mid.push(item); }
    pre.sort((a, b) => a.path.split('.').length - b.path.split('.').length || natural(a.path, b.path));
    mid.sort((a, b) => natural(a.path, b.path));
    return { list: [...pre, ...mid].slice(0, limit), total: pre.length + mid.length };
  }

  // a value for a person: units converted at display only (rad -> °, the contract renderer's one table), numbers in monospace by the CSS
  // UCUM units the contract renderer does not convert (it speaks SI): an angle in revolutions or degrees still reads in degrees
  const EXTRA = { rev: [360, '°'], 'rev/s': [360, '°/s'], 'rev/s2': [360, '°/s²'], deg: [1, '°'], 'deg/s': [1, '°/s'], Cel: [1, '°C'] };
  function shown(value, unit) {
    if (EXTRA[unit] && typeof value === 'number') { const [f, u] = EXTRA[unit]; return { ...shown(value * f, ''), unit: u }; }
    if (EXTRA[unit]) return { ...shown(value, ''), unit: EXTRA[unit][1] };
    if (CP()) return CP().display(value, unit || '');
    if (value === null || value === undefined) return { text: '—', unit: '' };
    return { text: typeof value === 'number' ? String(+value.toPrecision(4)) : String(value), unit: unit || '' };
  }
  const factorOf = (unit, magnitude) => (EXTRA[unit] ? { factor: EXTRA[unit][0], unit: EXTRA[unit][1] }
    : CP() && CP().scaleFor ? CP().scaleFor(unit || '', magnitude) : { factor: 1, unit: unit || '' });
  const numberOf = (v) => (typeof v === 'boolean' ? (v ? 1 : 0) : typeof v === 'number' && Number.isFinite(v) ? v : null);
  const isStampKey = (key, unit) => /(^|\.)stamp$/.test(key) && (!unit || unit === 's');
  function stampText(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return '—';
    const t = new Date(value * 1000), pad = (n) => String(n).padStart(2, '0');
    return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())} ${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`;
  }
  // one State row: {key, segs, value, text, unit, level, meaning, numeric, points [[t, v]] in the shown unit, limits}
  function finishRow(row) {
    const magnitude = Math.abs(numberOf(row.value) ?? 0) || Math.max(0, ...(row.raw || []).map(([, v]) => Math.abs(v)));
    const scale = factorOf(row.unit, magnitude);
    const look = isStampKey(row.key, row.unit) ? { text: stampText(row.value), unit: '' } : shown(row.value, row.unit);
    const numeric = numberOf(row.value) !== null && typeof row.value !== 'boolean' && !isStampKey(row.key, row.unit);
    return { ...row, text: row.meaning ? `${look.text} · ${row.meaning}` : look.text, shownUnit: look.unit, numeric,
      points: numeric ? (row.raw || []).map(([t, v]) => [t, v * scale.factor]) : [], factor: scale.factor };
  }
  // the `state` Measurements of /api/v1/values: one folder per group when there are several (the group's name is its first segment)
  function rowsFromGroups(groups, rings) {
    const named = groups.filter((g) => g.rows && g.rows.length);
    const multi = named.length > 1 || named.some((g) => g.name);
    const rows = [];
    for (const group of named) {
      for (const row of group.rows) {
        const segs = [...(multi && group.name ? [group.name] : []), ...segsOf(row.key)];
        const raw = ((rings && rings.get(`${group.name}\u0001${row.key}`)) || []).map(([t, v]) => [t, numberOf(v)]).filter(([, v]) => v !== null);
        const value = row.value !== undefined && row.value !== null ? row.value : row.text;
        rows.push(finishRow({ id: `${group.name}\u0001${row.key}`, key: segs.join('.'), segs, value, unit: row.unit || '', meaning: row.meaning || '',
          level: row.level || '', source: row.source || null, limits: ['warn_low', 'warn_high', 'error_low', 'error_high'].some((k) => row[k] !== null && row[k] !== undefined), raw }));
      }
    }
    return rows;
  }
  // a contract reading's value, flattened to dotted fields. A one-element number array is its one value (a one-joint servo's
  // position: [0.0]); a short array one row per element; a long one (pixels) one row that summarises it
  const ARRAY_ROWS = 16;
  function flatten(value, prefix = [], out = []) {
    if (value && typeof value === 'object' && !Array.isArray(value) && !('shape' in value && 'dtype' in value)) {
      for (const [name, item] of Object.entries(value)) flatten(item, [...prefix, name], out);
      return out;
    }
    const field = prefix.join('.');
    if (Array.isArray(value) && value.length && value.every((v) => typeof v === 'number' || v === null)) {
      if (value.length === 1) out.push({ segs: prefix, field, element: 0, value: value[0] });
      else if (value.length <= ARRAY_ROWS) value.forEach((v, i) => out.push({ segs: [...prefix, String(i)], field, element: i, value: v }));
      else out.push({ segs: prefix, field, element: null, value });
      return out;
    }
    if (Array.isArray(value) && value.length === 1 && typeof value[0] !== 'object') { out.push({ segs: prefix, field, element: 0, value: value[0] }); return out; }
    out.push({ segs: prefix, field, element: null, value: Array.isArray(value) ? value.join(', ') : value });
    return out;
  }
  function unitsOf(cp) {
    const units = {};
    for (const section of (cp && cp.page && cp.page.sections) || []) for (const panel of section.panels || []) {
      if (panel.source && panel.source !== 'state') continue;
      for (const field of panel.fields || []) if (field.unit) units[field.path] = field.unit;
    }
    return units;
  }
  function rowsFromReading(cp, live) {
    const reading = (live && live.reading) || cp || {};
    const series = (live && live.series) || {};
    const units = unitsOf(cp);
    return flatten(reading.value || {}).filter((f) => f.segs.length).map((f) => {
      const raw = (series[f.field] || []).map(([t, v]) => [t, numberOf(f.element === null ? v : Array.isArray(v) ? v[f.element] : v)]).filter(([, v]) => v !== null);
      return finishRow({ id: f.segs.join('.'), key: f.segs.join('.'), segs: f.segs, value: f.value, unit: units[f.field] || '', meaning: '', level: '', limits: false, raw });
    });
  }
  // every field of the reading a person may plot (numbers and short number arrays): one /api/v1/reading poll asks for all of them
  function readingFields(cp) {
    const fields = new Set();
    for (const f of flatten((cp && cp.value) || {})) {
      if (typeof f.value === 'number' || (f.element !== null && f.value === null)) fields.add(f.field);
    }
    return [...fields];
  }
  const PROBLEM = { error: 0, warn: 1 };
  function summary(rows) {
    const bad = rows.filter((r) => r.level in PROBLEM).sort((a, b) => PROBLEM[a.level] - PROBLEM[b.level]);
    const limited = rows.filter((r) => r.limits || r.level).length;
    if (!bad.length) {
      return { level: '', key: null, text: limited ? `✓ All ${rows.length} field${rows.length === 1 ? '' : 's'} within their limits`
        : `${rows.length} field${rows.length === 1 ? '' : 's'} · the driver declares no limits for them` };
    }
    const errors = bad.filter((r) => r.level === 'error').length, warns = bad.length - errors;
    const words = [errors ? `✖ ${errors} error${errors === 1 ? '' : 's'}` : '', warns ? `▲ ${warns} warning${warns === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · ');
    return { level: bad[0].level, key: bad[0].key, text: `${words} — ${bad[0].key} = ${bad[0].text}${bad[0].shownUnit ? ` ${bad[0].shownUnit}` : ''}` };
  }

  // Configuration rows: the `config` records, plus a field of the contract page's settings form that no record carries (read-only)
  const applies = (row) => (row && row.applies === 'restart' ? 'restart' : 'live');
  function configRows(detail, settings) {
    const rows = ((detail && detail.config) || []).map((row) => ({ ...row, segs: segsOf(row.key) }));
    const have = new Set(rows.map((r) => r.key));
    const cp = detail && detail.contract_page;
    if (cp && cp.page && settings) {
      let tiers = {};
      try { tiers = JSON.parse(((settings.header || {}).meta || {}).apply || '{}'); } catch (_) { tiers = {}; }
      for (const section of cp.page.sections || []) for (const panel of section.panels || []) {
        if (panel.kind !== 'settings_form') continue;
        for (const field of panel.fields || []) {
          if (have.has(field.path)) continue;
          have.add(field.path);
          const value = CP() ? CP().at(settings, field.path) : settings[field.path];
          rows.push({ key: field.path, segs: segsOf(field.path), value: value === undefined ? null : value, unit: field.unit || '', writable: false,
            applies: tiers[field.path] === 'restart' || tiers[field.path] === 'fixed' ? 'restart' : 'live', source: 'contract page', type: field.type || '' });
        }
      }
    }
    return rows;
  }
  const same = (a, b) => (typeof a === 'number' && typeof b === 'number' ? Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b)) : String(a) === String(b));
  const has = (v) => v !== null && v !== undefined;
  function cfgStatus(row) {
    const unsaved = Boolean(row.unsaved) || (has(row.stored) && !same(row.value, row.stored));
    return { unsaved, pending: unsaved && applies(row) === 'restart', nonDefault: has(row.default) && !same(row.value, row.default),
      differs: Boolean(row.differs) || (has(row.expected) && !same(row.value, row.expected)) };
  }
  const FILTERS = [
    ['all', 'All', () => true],
    ['nondefault', '≠ default', (r, s) => s.nonDefault],
    ['expected', '≠ expected', (r, s) => s.differs],
    ['changed', 'Unsaved / pending', (r, s) => s.unsaved],
    ['safety', 'Safety', (r) => Boolean(r.safety)],
  ];

  // ------------------------------------------------------------------------------------------------ what a person chose ----
  // remembered per viewer (localStorage); folds and plotted fields per entity KIND, so every board of a kind opens the same way
  const UI = {
    sparks: read('sparks', true), plotW: read('plot-w', 420), nameW: { state: read('name-w.state', 200), config: read('name-w.config', 300) },
    seconds: read('seconds', 60), layout: read('layout', 'overlay'),
    open: new Map(), plotted: new Map(), query: new Map(), focus: null, sugAt: 0, shown: new Map(), filter: 'all',
    paused: null, flash: null, editKey: null, afterStart: null, kind: 'device',
  };
  const fresh = new Set(); // `${tab}:${kind}` whose folds nobody has touched yet: State opens on a calm default (stateHtml)
  const listOf = (kind, tab) => {
    const k = `${tab}:${kind}`;
    if (!UI.open.has(k)) { const saved = read(`open.${k}`, null); if (saved === null) fresh.add(k); UI.open.set(k, new Set(saved || [])); }
    return UI.open.get(k);
  };
  const saveOpen = (kind, tab) => { fresh.delete(`${tab}:${kind}`); write(`open.${tab}:${kind}`, [...listOf(kind, tab)]); };
  const plottedOf = (kind) => { if (!UI.plotted.has(kind)) UI.plotted.set(kind, read(`plot.${kind}`, [])); return UI.plotted.get(kind); };
  const savePlotted = (kind) => write(`plot.${kind}`, plottedOf(kind));
  const queryOf = (path, tab) => UI.query.get(`${tab}\u0001${path}`) || '';

  // ------------------------------------------------------------------------------------------------ drawing helpers ----
  const SERIES = 6; // --sc-s1 .. --sc-s6: a palette of its own, never the warn / error colours (those mean a problem)
  const color = (slot) => `var(--sc-s${(slot % SERIES) + 1})`;
  function spark(points, now) {
    const pts = points.filter(([t]) => t >= now - SPARK_S);
    if (pts.length < 2) return '<svg class="sc-spark" viewBox="0 0 96 16" aria-hidden="true"></svg>';
    let lo = Infinity, hi = -Infinity;
    for (const [, v] of pts) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (hi - lo < 1e-12) { hi += 1; lo -= 1; }
    const t0 = now - SPARK_S;
    const d = pathOf(pts, (t) => ((t - t0) / SPARK_S) * 94, (v) => 14 - ((v - lo) / (hi - lo)) * 12);
    return `<svg class="sc-spark" viewBox="0 0 96 16" preserveAspectRatio="none" aria-hidden="true"><path d="${d}"/></svg>`;
  }
  // WHY a gap breaks the line: a stretch with no samples drawn as a straight segment reads as a value the part never had
  function pathOf(pts, x, y) {
    const steps = pts.slice(1).map(([t], i) => t - pts[i][0]).sort((a, b) => a - b);
    const typical = steps.length ? steps[Math.floor(steps.length / 2)] : 0;
    const gap = Math.max(1, typical * 5);
    return pts.map(([t, v], i) => `${i && t - pts[i - 1][0] <= gap ? 'L' : 'M'}${x(t).toFixed(1)},${y(v).toFixed(1)}`).join('');
  }
  const tick = (v) => { const a = Math.abs(v); if (Number.isInteger(v)) return String(v); return a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : a === 0 ? '0' : v.toPrecision(3); };
  // one chart: the series' lines over the window, a y axis with three labels, the x axis "−60 s … now"
  function chart(lines, now, seconds, height) {
    let lo = Infinity, hi = -Infinity;
    const shownLines = lines.map((line) => ({ ...line, pts: line.points.filter(([t]) => t >= now - seconds) }));
    for (const line of shownLines) for (const [, v] of line.pts) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
    if (hi - lo < 1e-9) { const pad = Math.abs(hi) * 0.05 || 1; hi += pad; lo -= pad; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const W = 600, H = height, x = (t) => ((t - (now - seconds)) / seconds) * W, y = (v) => H - ((v - lo) / (hi - lo)) * H;
    // WHY a dashed hold to "now": a part read every few seconds has one point in a short window, and one point draws no line; the
    // dash says "the last value read, held", never an invented sample
    const paths = shownLines.filter((l) => l.pts.length).map((l) => {
      const last = l.pts[l.pts.length - 1];
      const hold = x(last[0]) < W - 1 ? `<path d="M${x(last[0]).toFixed(1)},${y(last[1]).toFixed(1)}L${W},${y(last[1]).toFixed(1)}" stroke="${color(l.slot)}" fill="none" stroke-width="1.2" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>` : '';
      return `<path d="${pathOf(l.pts, x, y)}" stroke="${color(l.slot)}" fill="none" stroke-width="1.6" vector-effect="non-scaling-stroke"><title>${esc(l.key)}</title></path>${hold}`;
    }).join('');
    const grid = [0, 1, 2, 3, 4].map((i) => `<line x1="0" x2="${W}" y1="${(H * i) / 4}" y2="${(H * i) / 4}" class="sc-grid" vector-effect="non-scaling-stroke"/>`).join('');
    const units = [...new Set(lines.map((l) => l.unit))];
    const unit = units.length === 1 && units[0] ? ` ${units[0]}` : '';
    const axis = `<div class="sc-yax" style="height:${H}px"><span>${esc(tick(hi))}${esc(unit)}</span><span>${esc(tick((hi + lo) / 2))}</span><span>${esc(tick(lo))}${esc(unit)}</span></div>`;
    const xs = [4, 3, 2, 1, 0].map((i) => `<span>${i ? `−${Math.round((seconds * i) / 4)} s` : 'now'}</span>`).join('');
    return `<div class="sc-chart">${axis}<div class="sc-cv"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="height:${H}px" role="img" aria-label="${esc(lines.map((l) => l.key).join(', '))}">${grid}${paths}</svg><div class="sc-xax">${xs}</div></div></div>`;
  }
  function searchHtml(tab, path, rows, placeholder) {
    const query = queryOf(path, tab);
    const open = UI.focus === tab && query.trim();
    const found = open ? suggestions(query, rows) : { list: [], total: 0 };
    const at = Math.min(UI.sugAt, Math.max(0, found.list.length - 1));
    const list = open ? `<div class="sc-sugg" role="listbox" data-sc-sugg="${tab}">${found.list.length ? found.list.map((item, i) => {
      const lo = item.path.toLowerCase().indexOf(query.trim().toLowerCase());
      const label = lo >= 0 ? `${esc(item.path.slice(0, lo))}<b>${esc(item.path.slice(lo, lo + query.trim().length))}</b>${esc(item.path.slice(lo + query.trim().length))}` : esc(item.path);
      return `<button class="sc-sg${i === at ? ' on' : ''}" role="option" aria-selected="${i === at}" data-sc-goto="${esc(item.path)}" data-sc-tab="${tab}"><span class="mono">${label}</span><span class="sc-faint">${item.folder ? `${item.count} ›` : ''}</span></button>`;
    }).join('') + (found.total > found.list.length ? `<div class="sc-faint sc-sgm">${found.total - found.list.length} more · the tree below shows every match</div>` : '')
      : `<div class="sc-faint sc-sgm">No path contains “${esc(query.trim())}”</div>`}</div>` : '';
    return `<span class="sc-searchw"><input type="search" class="sc-search mono" data-sc-search="${tab}" value="${esc(query)}" placeholder="${esc(placeholder)}" aria-label="${tab === 'state' ? 'Search or go to a field' : 'Search or go to a setting'}" autocomplete="off" spellcheck="false">${list}</span>`;
  }
  function flatRows(node, out = []) { out.push(...node.rows); for (const c of node.children) flatRows(c, out); return out; }

  // a composite's value that is a child's (docs/composition-v1.md §5): "↳ CAN 13" after it, a click opens that child through the page's own
  // data-go selection; a path the tree does not know is plain text, never a dead link
  function sourceLink(row, env) {
    if (!row.source || !row.source.path) return '';
    const name = env.childName ? env.childName(row.source.path) : null;
    const title = `${row.source.key ? `${row.source.key} of ` : ''}${name || row.source.path}`;
    return name ? ` <a class="link sc-src" data-go="${esc(row.source.path)}" title="${esc(title)}">↳ ${esc(name)}</a>`
      : ` <span class="sc-src sc-faint" title="${esc(title)}">↳ ${esc(row.source.path.split('/').pop())}</span>`;
  }

  // ------------------------------------------------------------------------------------------------ State ----
  // env: {h, path, kind, rows, now, live (watch / page note HTML), blocks (images, a camera's stream panels: HTML above), problem}
  function stateHtml(env) {
    const { path, kind, rows } = env;
    UI.kind = kind;
    const query = queryOf(path, 'state');
    const match = matcher(query);
    const shownRows = match ? rows.filter((r) => match(r.key)) : rows;
    const root = tree(shownRows);
    const open = listOf(kind, 'state');
    // the calm start (V1), for any driver: a short State opens its top folders, a long one only its biggest; nothing is saved until a click
    if (fresh.has(`state:${kind}`) && rows.length) {
      const top = tree(rows).children;
      for (const child of rows.length <= 200 ? top : top.slice().sort((a, b) => b.count - a.count).slice(0, 1)) open.add(child.path);
      fresh.delete(`state:${kind}`);
    }
    const plotted = plottedOf(kind);
    const byKey = new Map(rows.map((r) => [r.key, r]));
    const sum = summary(rows);
    const now = env.now || 0;
    const head = `<div class="sc-tool"><button class="sc-sum${sum.level ? ` lv-${sum.level}` : ''}" data-sc-sum${sum.key ? ` data-sc-reveal="${esc(sum.key)}" title="Show it in the tree"` : ' tabindex="-1"'}>${esc(sum.text)}</button>`
      + `<span class="sc-grow"></span>${searchHtml('state', path, rows, `Search or go to a field (temp, pid kp)`)}`
      + `<label class="sc-tg" title="A ${SPARK_S} s trend beside every number"><input type="checkbox" data-sc-sparks${UI.sparks ? ' checked' : ''}> Sparklines</label>`
      + '<button class="btn" data-sc-expand="state">Expand all</button><button class="btn" data-sc-collapse="state">Collapse all</button></div>';
    let budget = match ? SEARCH_CAP : Infinity;
    const lines = [];
    const draw = (node, depth) => {
      for (const child of node.children) {
        const isOpen = Boolean(match) || open.has(child.path);
        lines.push(`<div class="sc-r sc-f" role="treeitem" aria-expanded="${isOpen}" data-sc-fold="state" data-sc-path="${esc(child.path)}" style="--sc-d:${depth}"${UI.flash === child.path ? ' data-sc-flash' : ''}>`
          + `<span class="sc-n"><span class="sc-car">${isOpen ? '▾' : '▸'}</span><span class="sc-fn mono">${esc(child.name)}</span><span class="sc-cnt">${child.count}</span></span></div>`);
        if (isOpen) draw(child, depth + 1);
      }
      const limit = match ? node.rows.length : UI.shown.get(`state:${path}:${node.path}`) || PAGE;
      node.rows.slice(0, Math.min(limit, budget)).forEach((row) => {
        budget -= 1;
        const slot = plotted.indexOf(row.key);
        const mark = row.level === 'error' ? '✖ error' : row.level === 'warn' ? '▲ warn' : '';
        lines.push(`<div class="sc-r sc-l${row.numeric ? ' num' : ''}${slot >= 0 ? ' on' : ''}${row.level in PROBLEM ? ` lv-${row.level}` : ''}" role="treeitem" data-sc-key="${esc(row.key)}" style="--sc-d:${depth}"${row.level in PROBLEM ? ' data-diagnostic' : ''}${UI.flash === row.key ? ' data-sc-flash' : ''} title="${esc(row.key)}${row.numeric ? ' · click to plot' : ''}">`
          + `<span class="sc-n"><span class="sc-car"></span>${slot >= 0 ? `<i class="sc-sw" style="background:${color(slot)}"></i>` : ''}<span class="sc-ln mono">${esc(leafName(row, node))}</span>${mark ? `<span class="sc-mk">${mark}</span>` : ''}</span>`
          + `<span class="sc-v mono" title="${esc(row.text)}${row.shownUnit ? ` ${esc(row.shownUnit)}` : ''}">${esc(row.text)}${sourceLink(row, env)}</span><span class="sc-u">${esc(row.shownUnit)}</span>`
          + `<span class="sc-sp">${row.numeric && UI.sparks ? spark(row.points, now) : ''}</span>`
          + (row.numeric ? `<button class="sc-add" data-sc-plot="${esc(row.key)}" aria-label="${slot >= 0 ? 'Remove' : 'Add'} ${esc(row.key)} ${slot >= 0 ? 'from' : 'to'} the plot" title="${slot >= 0 ? 'Remove from the plot' : 'Add to the plot'}">${slot >= 0 ? '×' : '+'}</button>` : '<span></span>')
          + '</div>');
      });
      if (!match && node.rows.length > limit) {
        lines.push(`<div class="sc-more" style="--sc-d:${depth}">${limit} of ${node.rows.length} shown <button class="link" data-sc-more="state:${esc(path)}:${esc(node.path)}" data-sc-to="${limit + PAGE}">Show ${Math.min(PAGE, node.rows.length - limit)} more</button></div>`);
      }
    };
    draw(root, 0);
    if (match && budget <= 0) lines.push(`<div class="sc-more">First ${SEARCH_CAP} matches shown · narrow the search to see the rest</div>`);
    const treeHtml = `<div class="sc-th"><span>Field<span class="sc-grip" data-sc-grip="name-state" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Resize the name column" title="Drag to resize; double-click resets"></span></span><span class="sc-thv">Value</span><span>Unit</span><span class="sc-sp">Last ${SPARK_S} s</span><span></span></div>`
      + `<div class="sc-tree" role="tree" aria-label="State fields">${lines.join('') || `<div class="sc-empty">${query ? 'No field matches.' : 'This entity reports no state of its own.'}</div>`}</div>`;
    // the plot pane
    const frozen = UI.paused && UI.paused.path === path ? UI.paused : null;
    const series = plotted.map((key, slot) => {
      const row = byKey.get(key);
      const from = frozen ? frozen.points.get(key) : row && row.points;
      return row || from ? { key, slot, unit: row ? row.shownUnit : '', points: from || [], row } : null;
    }).filter(Boolean);
    const at = frozen ? frozen.now : now;
    const legend = series.map((s) => {
      const pts = s.points.filter(([t]) => t >= at - UI.seconds).map(([, v]) => v);
      const min = pts.length ? Math.min(...pts) : null, max = pts.length ? Math.max(...pts) : null;
      const last = s.points.length ? s.points[s.points.length - 1][1] : null;
      return `<div class="sc-lg"><i class="sc-sw" style="background:${color(s.slot)}"></i><button class="sc-lk mono link" data-sc-reveal="${esc(s.key)}" title="Show it in the tree">${esc(s.key)}</button>`
        + `<span class="sc-lv mono" title="now">${last === null ? '—' : esc(tick(last))}${s.unit ? ` ${esc(s.unit)}` : ''}</span><span class="sc-lmm mono" title="min … max over the window">${min === null ? '' : `${esc(tick(min))} … ${esc(tick(max))}`}</span>`
        + `<button class="sc-x" data-sc-plot="${esc(s.key)}" aria-label="Remove ${esc(s.key)} from the plot" title="Remove">×</button></div>`;
    }).join('');
    const charts = !series.length ? '<div class="sc-empty sc-pe">Click a number in the tree (or its +) to plot it here.<br>Add several to overlay and compare them.</div>'
      : UI.layout === 'stack' ? series.map((s) => chart([s], at, UI.seconds, 90)).join('') : chart(series, at, UI.seconds, 200);
    const plot = `<aside class="sc-plot" aria-label="Plot"><div class="sc-ph"><h3>Plot${series.length ? ` <span class="sc-cnt">· ${series.length}</span>` : ''}</h3>`
      + `<span class="sc-seg" role="group" aria-label="Layout"><button data-sc-layout="overlay" aria-pressed="${UI.layout === 'overlay'}">Overlay</button><button data-sc-layout="stack" aria-pressed="${UI.layout === 'stack'}">Stack</button></span>`
      + `<select class="sc-win" data-sc-window aria-label="Window">${WINDOWS.map((s) => `<option value="${s}"${s === UI.seconds ? ' selected' : ''}>${s} s</option>`).join('')}</select>`
      + `<button class="btn${frozen ? ' primary' : ''}" data-sc-pause>${frozen ? 'Resume' : 'Pause'}</button><button class="btn" data-sc-clear${series.length ? '' : ' disabled'}>Clear</button></div>`
      + `${frozen ? '<div class="sc-faint sc-paused">⏸ paused · the tree keeps moving; Resume to follow it again</div>' : ''}<div class="sc-charts">${charts}</div>${legend ? `<div class="sc-legend">${legend}</div>` : ''}</aside>`;
    const numeric = rows.filter((r) => r.numeric).length;
    const status = `<div class="sc-strip sc-faint">${rows.length} field${rows.length === 1 ? '' : 's'} · ${numeric} numeric · ${series.length} plotted · click a number to plot it</div>`;
    return `<div class="sc-state${UI.sparks ? ' sparks' : ''}" data-sc="state" style="--sc-plot-w:${UI.plotW}px;--sc-name-w:${UI.nameW.state}px">${env.live || ''}${env.blocks || ''}${head}`
      + `<div class="sc-wb"><div class="sc-left">${treeHtml}${status}</div><div class="sc-split" data-sc-grip="plot" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Resize the plot pane" title="Drag to resize; double-click resets"></div>${plot}</div>`
      + `${env.problem || ''}</div>`;
  }

  // ------------------------------------------------------------------------------------------------ Configuration ----
  // env: {h, ctx, node, detail, rows, path, kind, api (detail/d6-rows.js config: state {C, E}, editing, edits, field), board, reboot}
  const SECTIONS = [
    { id: 'live', title: 'Applies live', glyph: '● live', sub: 'takes effect the moment you press Enter · Save to board keeps it across a restart' },
    { id: 'restart', title: 'Applies after a restart', glyph: '↻ restart', sub: 'the board reads these at boot · they run after Save and a restart' },
  ];
  function badges(node) {
    const s = { us: 0, pr: 0, ex: 0, nd: 0 };
    for (const r of flatRows(node)) { const c = cfgStatus(r); if (c.pending) s.pr += 1; else if (c.unsaved) s.us += 1; if (c.differs) s.ex += 1; if (c.nonDefault) s.nd += 1; }
    return [s.us ? `<span class="sc-b uns" title="${s.us} live, not saved">● ${s.us} unsaved</span>` : '', s.pr ? `<span class="sc-b pend" title="${s.pr} wait for a restart">↻ ${s.pr} pending</span>` : '',
      s.ex ? `<span class="sc-b exp" title="${s.ex} differ from what is expected">⚠ ${s.ex} ≠ expected</span>` : '', s.nd ? `<span class="sc-b">${s.nd} ≠ default</span>` : ''].join('');
  }
  const showV = (v) => (v === null || v === undefined ? '—' : typeof v === 'number' && Number.isNaN(v) ? 'nan' : String(v));
  function cfgRow(env, row, node, depth) {
    const { api, path } = env;
    const { C } = api.state;
    const live = api.editing(path);
    const s = cfgStatus(row);
    const editingThis = live && row.writable && UI.editKey === row.key && !C.pending.has(row.key);
    const value = editingThis ? `<span class="sc-ed">${api.field(row)}</span>`
      : s.pending ? `<span class="sc-was" title="stored: the value the board runs after a restart">${esc(showV(row.stored))}</span> → <span class="sc-pv">${esc(showV(row.value))}</span>`
        : esc(showV(row.value));
    const notes = [];
    if (row.safety) notes.push('<span class="sc-tag" title="a safety setting: it asks once more and is written only to a stopped board">safety</span>');
    const chips = api.edits(row);
    if (chips) notes.push(chips);
    if (s.pending) notes.push('<span class="sc-note pend">↻ runs after Save and a restart</span>');
    else if (s.unsaved && !chips.includes('not saved')) notes.push(`<span class="sc-note uns">● running now · not saved (stored ${esc(showV(row.stored))})</span>`);
    if (s.differs) notes.push(`<span class="sc-note exp" title="${esc(row.expected_source || '')}">⚠ expected ${esc(showV(row.expected))}${row.expected_source ? ` · ${esc(row.expected_source)}` : ''}</span>`);
    if (s.nonDefault) notes.push(`<span class="sc-note">≠ default ${esc(showV(row.default))}</span>`);
    const editable = row.writable && !editingThis;
    const cell = editable ? `<button class="sc-cv mono" data-sc-edit="${esc(row.key)}" title="Click to edit${live ? '' : ' (starts an edit session)'}">${value}</button>`
      : `<span class="sc-cv mono${row.writable ? '' : ' ro'}"${row.writable ? '' : ' title="read-only: the driver does not let the page change it"'}>${value}</span>`;
    let html = `<div class="sc-r sc-c${s.unsaved ? ' unsaved' : ''}${s.differs ? ' differs' : ''}" role="treeitem" data-sc-ckey="${esc(row.key)}" style="--sc-d:${depth}"${UI.flash === row.key ? ' data-sc-flash' : ''}>`
      + `<span class="sc-n"><span class="sc-car"></span><span class="sc-ln mono" title="${esc(row.key)}">${esc(leafName(row, node))}</span></span>`
      + `${cell}<span class="sc-u">${esc(row.unit || '')}</span><span class="sc-notes" title="${esc(notes.join(' · ').replace(/<[^>]+>/g, ''))}">${notes.join('')}</span></div>`;
    // the safety confirm, inline under its row (V2), the edit session's own second confirm (d6-rows apply -> C.modal)
    if (C.modal && C.modal.kind === 'safety' && C.modal.key === row.key) {
      html += `<div class="sc-confirm" role="alertdialog" aria-label="Safety setting" style="--sc-d:${depth}"><span class="sc-cw">⚠ Safety setting</span>`
        + `<span><code>${esc(row.key)}</code> ${esc(showV(row.value))} → <code>${esc(showV(C.modal.raw))}</code>. The board must be <b>stopped</b> (mode 0) and nothing may run on its bus; the host refuses it otherwise.${applies(row) === 'restart' ? ' It runs after Save and a restart.' : ' It takes effect at once.'}</span>`
        + '<span class="sc-grow"></span><button class="btn" data-er-cancel>Cancel</button><button class="btn primary moves" data-er-confirm="safety">Apply safety change</button></div>';
    }
    return html;
  }
  function cfgFolder(env, node, depth, sec, auto, out, budget) {
    for (const child of node.children) {
      const id = `${sec}:${child.path}`;
      const isOpen = auto || listOf(env.kind, 'config').has(id);
      out.push(`<div class="sc-r sc-f" role="treeitem" aria-expanded="${isOpen}" data-sc-fold="config" data-sc-path="${esc(id)}" style="--sc-d:${depth}"${UI.flash === child.path ? ' data-sc-flash' : ''}>`
        + `<span class="sc-n"><span class="sc-car">${isOpen ? '▾' : '▸'}</span><span class="sc-fn mono">${esc(child.name)}</span><span class="sc-cnt">${child.count}</span></span><span class="sc-bs">${badges(child)}</span></div>`);
      if (isOpen) {
        cfgLeaves(env, child, depth + 1, sec, auto, out, budget);
        cfgFolder(env, child, depth + 1, sec, auto, out, budget);
      }
    }
  }
  function cfgLeaves(env, node, depth, sec, auto, out, budget) {
    const key = `config:${env.path}:${sec}:${node.path}`;
    const limit = auto ? node.rows.length : UI.shown.get(key) || PAGE;
    for (const row of node.rows.slice(0, limit)) {
      if (budget.left <= 0) break;
      budget.left -= 1;
      out.push(cfgRow(env, row, node, depth));
    }
    if (!auto && node.rows.length > limit) {
      out.push(`<div class="sc-more" style="--sc-d:${depth}">${limit} of ${node.rows.length} shown <button class="link" data-sc-more="${esc(key)}" data-sc-to="${limit + PAGE}">Show ${Math.min(PAGE, node.rows.length - limit)} more</button>`
        + `${node.rows.length - limit > PAGE ? ` <button class="link" data-sc-more="${esc(key)}" data-sc-to="${node.rows.length}">Show all ${node.rows.length}</button>` : ''}</div>`);
    }
  }
  function pendingBar(env, rows) {
    const { api, path, h } = env;
    const { C, E } = api.state;
    const live = api.editing(path);
    const stores = rows.some((r) => r.writable && has(r.stored));
    const changed = rows.filter((r) => cfgStatus(r).unsaved);
    const restart = changed.filter((r) => applies(r) === 'restart').length;
    const liveCount = changed.length - restart;
    const problem = E.error ? `<div class="sc-bar bad" data-diagnostic role="alert">${esc(E.error)}</div>` : '';
    if (C.modal && C.modal.kind === 'start') {
      return `${problem}<div class="sc-bar sticky ask" role="alertdialog" aria-label="Edit the configuration"><span><b>Edit the configuration of ${esc(C.modal.board)}?</b> `
        + (C.modal.stores === false ? 'Each change applies to the running device the moment you press Enter. It stores nothing: a power cycle puts its defaults back.'
          : 'Each change applies to the running board the moment you press Enter; <b>Save to board</b> keeps it across a restart, <b>Revert all</b> puts the stored values back.')
        + ' Safety settings ask once more and need a stopped board. Every change is logged in Activity; editing ends when you leave this tab.</span>'
        + '<span class="sc-grow"></span><button class="btn" data-er-cancel>Cancel</button><button class="btn primary" data-er-confirm="start">Start editing</button></div>';
    }
    if (C.modal && (C.modal.kind === 'revert-safety' || C.modal.kind === 'defaults-safety')) {
      return `${problem}<div class="sc-bar sticky ask" role="alertdialog" aria-label="Safety settings"><span><b>Some of the changes are safety settings.</b> The board must be stopped (mode 0) and nothing may run on its bus; the host refuses it otherwise.</span>`
        + `<span class="sc-grow"></span><button class="btn" data-er-cancel>Cancel</button><button class="btn primary moves" data-er-confirm="${C.modal.kind}">Apply safety change</button></div>`;
    }
    if (live && !stores) {
      const off = rows.filter((r) => r.writable && has(r.default) && !same(r.value, r.default)).length;
      return `${problem}<div class="sc-bar${off ? ' sticky' : ''}" role="status" data-er-ram><span>Editing ${esc(E.board)} · changes apply live; it stores nothing, so a power cycle puts the defaults back${off ? ` · <b>${off} setting${off === 1 ? '' : 's'} not at the default</b>` : ''}</span>`
        + `${off ? `<span class="sc-grow"></span><button class="btn" data-er-defaults${E.busy ? ' disabled' : ''}>Reset all to defaults</button>` : ''}</div>`;
    }
    if (!changed.length) return `${problem}${live ? `<div class="sc-bar" role="status"><span>Editing ${esc(E.board)} · click a value, Enter applies it</span></div>` : ''}`;
    const words = [liveCount ? `<b>${liveCount}</b> live change${liveCount === 1 ? '' : 's'} not saved` : '', restart ? `<b class="sc-pr">${restart}</b> wait${restart === 1 ? 's' : ''} for a restart` : ''].filter(Boolean).join(' · ');
    const buttons = live
      ? `<button class="btn" data-sc-show-changed>Show them</button><button class="btn" data-er-revert${E.busy ? ' disabled' : ''}>Revert all</button>`
        + `<button class="btn${restart && env.reboot ? '' : ' primary'}" data-er-save${E.busy ? ' disabled' : ''}>Save to board</button>`
        + (restart && env.reboot ? `<button class="btn primary" data-sc-save-restart${E.busy ? ' disabled' : ''} title="Save, then the part's own Reboot (its dry run and confirm first)">Save &amp; restart</button>` : '')
      : '<button class="btn" data-sc-show-changed>Show them</button>';
    const tail = live ? (restart && !env.reboot ? ' · this part offers no Reboot: restart it to run them' : '') : ' · Edit… to save or revert them';
    void h;
    return `${problem}<div class="sc-bar sticky dirty" role="status" data-sc-pending><span>${words}${tail}</span><span class="sc-grow"></span>${buttons}</div>`;
  }
  function configHtml(env) {
    const { path, kind, rows, api, detail } = env;
    UI.kind = kind;
    const { E } = api.state;
    E.rendered = performance.now(); // the edit session's heartbeat runs while this tab is drawn (d6-rows startEdit)
    if (UI.afterStart && api.editing(path)) { UI.editKey = UI.afterStart; UI.afterStart = null; }
    if (!rows.length) return '<div class="sc-empty">No configuration read from this entity. A driver sends it with its checks.</div>';
    const query = queryOf(path, 'config');
    const match = matcher(query);
    const filter = FILTERS.find((f) => f[0] === UI.filter) || FILTERS[0];
    const statuses = new Map(rows.map((r) => [r.key, cfgStatus(r)]));
    const live = api.editing(path);
    const counts = { live: rows.filter((r) => applies(r) === 'live').length, restart: rows.filter((r) => applies(r) === 'restart').length };
    const chips = FILTERS.map(([id, label, test]) => `<button data-sc-filter="${id}" aria-pressed="${id === UI.filter}">${label}<span class="sc-cnt">${rows.filter((r) => test(r, statuses.get(r.key))).length}</span></button>`).join('');
    const canEdit = detail && detail.editable;
    const editButton = live ? '<button class="btn on" data-er-stop aria-pressed="true" title="Stop editing: the live values stay as they are">Editing · Stop</button>'
      : `<button class="btn" data-er-start${canEdit ? '' : ' disabled'} title="${canEdit ? 'Change settings live on the board' : 'this driver does not let the page change settings'}">Edit…</button>`;
    const { C } = api.state;
    const tools = `<div class="sc-tool">${searchHtml('config', path, rows, `Search or go to a setting (pid kp)`)}`
      + `<span class="sc-seg sc-chips" role="group" aria-label="Show">${chips}</span><span class="sc-grow"></span>`
      + `<button class="btn" data-sc-collapse="config">Fold all</button><button class="btn" data-sc-expand="config" title="Opens every folder; a long one still shows ${PAGE} rows at a time">Unfold all</button>`
      + `${editButton}<button class="btn" data-d6-copy>${env.copied && Date.now() - env.copied < 2000 ? 'Copied' : 'Copy as text'}</button></div>`;
    const nd = [...statuses.values()].filter((s) => s.nonDefault).length;
    const ex = [...statuses.values()].filter((s) => s.differs).length;
    const legend = `<div class="sc-legend-line sc-faint"><span><b>${rows.length}</b> settings</span><span><b>${counts.live}</b> apply live</span><span><b>${counts.restart}</b> after a restart</span>${nd ? `<span><b>${nd}</b> ≠ default</span>` : ''}${ex ? `<span><b>${ex}</b> ≠ expected</span>` : ''}</div>`;
    const filtered = Boolean(match) || UI.filter !== 'all';
    const budget = { left: filtered ? SEARCH_CAP : Infinity };
    const sections = SECTIONS.map((sec) => {
      const mine = rows.filter((r) => applies(r) === sec.id && filter[2](r, statuses.get(r.key)) && (!match || match(r.key)));
      const top = tree(mine);
      const out = [];
      cfgLeaves(env, top, 0, sec.id, filtered, out, budget);
      cfgFolder(env, top, 0, sec.id, filtered, out, budget);
      // WHY say so when the restart section is empty: the hardware declares the split (a config record's `applies`); a driver that
      // declares none puts everything under "Applies live", and the page says where the gap is rather than looking broken
      const empty = filtered ? 'Nothing here matches.' : sec.id === 'restart' && !counts.restart
        ? 'None: this driver declares no setting that waits for a restart (a config record\'s <code>applies</code>), so every setting is listed under Applies live.'
        : 'No settings.';
      return `<section class="sc-card" data-sc-section="${sec.id}"><div class="sc-ch"><span class="sc-ap ${sec.id}">${sec.glyph}</span><h3>${sec.title}</h3>`
        + `<span class="sc-cnt">${filtered ? `${mine.length} of ${counts[sec.id]}` : counts[sec.id]}</span><span class="sc-sub">${sec.sub}</span></div>`
        + `<div class="sc-th sc-cgrid"><span>Setting<span class="sc-grip" data-sc-grip="name-config" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Resize the name column" title="Drag to resize; double-click resets"></span></span><span>Value</span><span>Unit</span><span>Notes</span></div>`
        + `<div class="sc-tree" role="tree" aria-label="${sec.title}">${out.join('') || `<div class="sc-empty">${empty}</div>`}</div></section>`;
    }).join('');
    const capped = filtered && budget.left <= 0 ? `<div class="sc-more">First ${SEARCH_CAP} matches shown · narrow the search to see the rest</div>` : '';
    return `<div class="sc-config" data-sc="config" style="--sc-name-w:${UI.nameW.config}px">${tools}${pendingBar(env, rows)}${legend}${sections}${capped}</div>`;
  }
  const configText = (rows) => rows.map((row) => `${row.key} = ${showV(row.value)}${row.unit ? ` ${row.unit}` : ''}${applies(row) === 'restart' ? '   # applies after a restart' : ''}`).join('\n');

  // ------------------------------------------------------------------------------------------------ going to a path ----
  // V3: open every folder down to `path` (a key or a folder), clear the search, and flash the row once it is drawn
  function goTo(tab, path, env) {
    UI.query.set(`${tab}\u0001${env.path}`, '');
    UI.focus = null;
    const open = listOf(env.kind, tab);
    const rows = env.rows();
    const row = rows.find((r) => r.key === path);
    const segs = path.split('.');
    const prefixes = segs.map((_, i) => segs.slice(0, i + 1).join('.'));
    if (tab === 'config') {
      const sec = row ? applies(row) : (rows.find((r) => r.key.startsWith(`${path}.`)) ? applies(rows.find((r) => r.key.startsWith(`${path}.`))) : 'live');
      // the compacted tree joins single-folder chains; open every prefix so whichever one is drawn is open
      for (const p of prefixes.slice(0, row ? -1 : undefined)) open.add(`${sec}:${p}`);
      UI.filter = 'all';
    } else for (const p of prefixes.slice(0, row ? -1 : undefined)) open.add(p);
    saveOpen(env.kind, tab);
    // a long folder: draw far enough down to reach the row
    if (row) {
      const folder = segs.slice(0, -1).join('.');
      const siblings = rows.filter((r) => r.key.split('.').slice(0, -1).join('.') === folder).sort((a, b) => natural(a.key, b.key));
      const index = siblings.findIndex((r) => r.key === path);
      for (const key of [...UI.shown.keys()]) if (key.endsWith(`:${folder}`)) UI.shown.delete(key);
      if (index >= PAGE) for (const sec of ['live', 'restart', '']) UI.shown.set(tab === 'config' ? `config:${env.path}:${sec}:${folder}` : `state:${env.path}:${folder}`, index + 1);
    }
    UI.flash = path;
    UI.flashAt = Date.now();
  }

  // ------------------------------------------------------------------------------------------------ events ----
  // `live()` -> {ctx, env: {path, kind, tab, rows(), api, openUtility}} of the tab on screen, or null
  const wired = new WeakSet();
  function wire(container, live) {
    if (wired.has(container)) return;
    wired.add(container);
    const redraw = () => { const at = live(); if (at) at.ctx.redraw(); };
    container.addEventListener('click', (event) => {
      const target = event.target;
      const at = live();
      if (!at || !(target instanceof Element) || !target.closest('[data-sc]')) return;
      const { env } = at;
      const sugg = target.closest('[data-sc-goto]');
      if (sugg) { goTo(sugg.dataset.scTab, sugg.dataset.scGoto, env); redraw(); return; }
      const reveal = target.closest('[data-sc-reveal]');
      if (reveal) { goTo('state', reveal.dataset.scReveal, env); redraw(); return; }
      const plot = target.closest('[data-sc-plot]') || (target.closest('.sc-l.num') && !target.closest('button, a, [data-go]') ? target.closest('.sc-l.num') : null);
      if (plot) {
        const key = plot.dataset.scPlot || plot.dataset.scKey;
        const list = plottedOf(env.kind);
        const i = list.indexOf(key);
        if (i >= 0) list.splice(i, 1); else list.push(key);
        savePlotted(env.kind);
        redraw();
        return;
      }
      const fold = target.closest('[data-sc-fold]');
      if (fold) {
        const tab = fold.dataset.scFold;
        const set = listOf(env.kind, tab);
        const id = fold.dataset.scPath;
        if (set.has(id)) set.delete(id); else set.add(id);
        saveOpen(env.kind, tab);
        redraw();
        return;
      }
      const more = target.closest('[data-sc-more]');
      if (more) { UI.shown.set(more.dataset.scMore, Number(more.dataset.scTo)); redraw(); return; }
      const expand = target.closest('[data-sc-expand]');
      if (expand) {
        const tab = expand.dataset.scExpand;
        const set = listOf(env.kind, tab);
        const rows = env.rows();
        for (const row of rows) {
          const segs = row.key.split('.');
          for (let i = 1; i < segs.length; i += 1) set.add(tab === 'config' ? `${applies(row)}:${segs.slice(0, i).join('.')}` : segs.slice(0, i).join('.'));
        }
        saveOpen(env.kind, tab);
        redraw();
        return;
      }
      const collapse = target.closest('[data-sc-collapse]');
      if (collapse) { listOf(env.kind, collapse.dataset.scCollapse).clear(); saveOpen(env.kind, collapse.dataset.scCollapse); redraw(); return; }
      const layout = target.closest('[data-sc-layout]');
      if (layout) { UI.layout = layout.dataset.scLayout; write('layout', UI.layout); redraw(); return; }
      if (target.closest('[data-sc-pause]')) {
        if (UI.paused && UI.paused.path === env.path) UI.paused = null;
        else UI.paused = { path: env.path, now: env.now(), points: new Map(env.rows().filter((r) => r.numeric).map((r) => [r.key, r.points.slice()])) };
        redraw();
        return;
      }
      if (target.closest('[data-sc-clear]')) { plottedOf(env.kind).length = 0; savePlotted(env.kind); redraw(); return; }
      const filter = target.closest('[data-sc-filter]');
      if (filter) { UI.filter = filter.dataset.scFilter; redraw(); return; }
      if (target.closest('[data-sc-show-changed]')) { UI.filter = 'changed'; redraw(); return; }
      const edit = target.closest('[data-sc-edit]');
      if (edit) {
        const key = edit.dataset.scEdit;
        if (env.api.editing(env.path)) { UI.editKey = key; redraw(); setTimeout(() => focusEditor(container, key), 0); return; }
        // the edit session's one confirm naming the board (§8), drawn inline; the row opens for editing once the session starts
        if (!env.canEdit) return;
        UI.afterStart = key;
        env.askEdit();
        return;
      }
      if (target.closest('[data-sc-save-restart]')) { env.saveAndRestart(); return; }
    });
    container.addEventListener('change', (event) => {
      const target = event.target;
      const at = live();
      if (!at || !(target instanceof Element)) return;
      if (target.matches('[data-sc-sparks]')) { UI.sparks = target.checked; write('sparks', UI.sparks); redraw(); }
      else if (target.matches('[data-sc-window]')) { UI.seconds = Number(target.value) || 60; write('seconds', UI.seconds); redraw(); }
    });
    container.addEventListener('input', (event) => {
      const target = event.target;
      const at = live();
      if (!at || !(target instanceof Element) || !target.matches('[data-sc-search]')) return;
      UI.query.set(`${target.dataset.scSearch}\u0001${at.env.path}`, target.value);
      UI.focus = target.dataset.scSearch;
      UI.sugAt = 0;
      UI.shown.clear();
      redraw();
    });
    container.addEventListener('focusin', (event) => {
      const target = event.target;
      if (target instanceof Element && target.matches('[data-sc-search]') && UI.focus !== target.dataset.scSearch) { UI.focus = target.dataset.scSearch; redraw(); }
    });
    container.addEventListener('focusout', (event) => {
      const target = event.target;
      if (!(target instanceof Element) || !target.matches('[data-sc-search]')) return;
      // WHY later: a click on a suggestion moves the focus out first; it must land before the list goes
      setTimeout(() => { if (document.activeElement !== target && UI.focus === target.dataset.scSearch) { UI.focus = null; redraw(); } }, 180);
    });
    container.addEventListener('keydown', (event) => {
      const target = event.target;
      const at = live();
      if (!at || !(target instanceof Element)) return;
      if (target.matches('[data-sc-search]')) {
        const tab = target.dataset.scSearch;
        const found = suggestions(queryOf(at.env.path, tab), at.env.rows());
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          if (!found.list.length) return;
          UI.sugAt = (UI.sugAt + (event.key === 'ArrowDown' ? 1 : -1) + found.list.length) % found.list.length;
          event.preventDefault();
          redraw();
        } else if (event.key === 'Enter') {
          event.preventDefault();
          const pick = found.list[Math.min(UI.sugAt, found.list.length - 1)];
          if (pick) { goTo(tab, pick.path, at.env); target.blur(); redraw(); }
        } else if (event.key === 'Escape') {
          UI.query.set(`${tab}\u0001${at.env.path}`, '');
          target.blur();
          UI.focus = null;
          redraw();
          event.stopPropagation();
        }
        return;
      }
      // the inline editor: Enter / Esc are the edit session's (d6-rows configKey); the row closes here
      if (target.matches('[data-er-cfg]') && (event.key === 'Enter' || event.key === 'Escape')) {
        setTimeout(() => { UI.editKey = null; redraw(); }, 0);
      }
      const grip = target.closest('[data-sc-grip]');
      if (grip && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) { nudge(grip.dataset.scGrip, event.key === 'ArrowRight' ? 16 : -16); redraw(); event.preventDefault(); }
    });
    // the draggable boundaries: the plot pane and each tab's name column, remembered
    let drag = null;
    container.addEventListener('pointerdown', (event) => {
      const grip = event.target instanceof Element && event.target.closest('[data-sc-grip]');
      if (!grip || event.button !== 0) return;
      const box = grip.closest('[data-sc]');
      drag = { kind: grip.dataset.scGrip, id: event.pointerId, box, x: event.clientX, plotW: UI.plotW, nameW: { ...UI.nameW } };
      grip.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    container.addEventListener('pointermove', (event) => {
      if (!drag || event.pointerId !== drag.id) return;
      const dx = event.clientX - drag.x;
      if (drag.kind === 'plot') {
        const width = drag.box.getBoundingClientRect().width;
        UI.plotW = Math.round(Math.max(280, Math.min(width - 320, drag.plotW - dx)));
        drag.box.style.setProperty('--sc-plot-w', `${UI.plotW}px`);
      } else {
        const tab = drag.kind === 'name-state' ? 'state' : 'config';
        UI.nameW[tab] = Math.round(Math.max(120, Math.min(640, drag.nameW[tab] + dx)));
        drag.box.style.setProperty('--sc-name-w', `${UI.nameW[tab]}px`);
      }
    });
    const end = (event) => {
      if (!drag || event.pointerId !== drag.id) return;
      write('plot-w', UI.plotW); write('name-w.state', UI.nameW.state); write('name-w.config', UI.nameW.config);
      drag = null;
      redraw();
    };
    container.addEventListener('pointerup', end);
    container.addEventListener('pointercancel', end);
    container.addEventListener('dblclick', (event) => {
      const grip = event.target instanceof Element && event.target.closest('[data-sc-grip]');
      if (!grip) return;
      if (grip.dataset.scGrip === 'plot') UI.plotW = 420; else UI.nameW[grip.dataset.scGrip === 'name-state' ? 'state' : 'config'] = grip.dataset.scGrip === 'name-state' ? 200 : 300;
      write('plot-w', UI.plotW); write('name-w.state', UI.nameW.state); write('name-w.config', UI.nameW.config);
      redraw();
    });
  }
  function nudge(kind, step) {
    if (kind === 'plot') UI.plotW = Math.max(280, UI.plotW - step);
    else { const tab = kind === 'name-state' ? 'state' : 'config'; UI.nameW[tab] = Math.max(120, Math.min(640, UI.nameW[tab] + step)); }
    write('plot-w', UI.plotW); write('name-w.state', UI.nameW.state); write('name-w.config', UI.nameW.config);
  }
  function focusEditor(container, key) {
    const el = [...container.querySelectorAll('[data-er-cfg]')].find((e) => e.dataset.erCfg === key);
    if (el && typeof el.focus === 'function') { el.focus({ preventScroll: true }); if (el.select) el.select(); }
  }
  // after every draw: the flashed row scrolls into view once (under the sticky header), the open editor has the focus
  function afterDraw(container) {
    // a search box nobody is typing in shows the query this page holds (a go-to clears it; morph sets the attribute, not the value)
    for (const box of container.querySelectorAll('[data-sc-search]')) {
      if (document.activeElement !== box && box.value !== box.getAttribute('value')) box.value = box.getAttribute('value') || '';
    }
    if (UI.flash) {
      const el = container.querySelector('[data-sc-flash]');
      if (el && !el.dataset.scSeen) {
        el.dataset.scSeen = '1';
        el.classList.add('sc-flash');
        el.scrollIntoView({ block: 'center' });
      }
      if (Date.now() - (UI.flashAt || 0) > 2500) UI.flash = null;
    }
    if (UI.editKey) {
      const el = [...container.querySelectorAll('[data-er-cfg]')].find((e) => e.dataset.erCfg === UI.editKey);
      if (el && !el.dataset.scFocused) { el.dataset.scFocused = '1'; el.focus({ preventScroll: true }); if (el.select) el.select(); }
    }
  }

  const CSS = `
.sc-state, .sc-config { --sc-row: 26px; min-width: 0; }
:root { --sc-s1: #2563eb; --sc-s2: #d97706; --sc-s3: #0d9488; --sc-s4: #9333ea; --sc-s5: #64748b; --sc-s6: #be185d; }
:root[data-mode="dark"] { --sc-s1: #60a5fa; --sc-s2: #fbbf24; --sc-s3: #2dd4bf; --sc-s4: #c084fc; --sc-s5: #94a3b8; --sc-s6: #f472b6; }
.sc-tool { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0 0 8px; min-width: 0; }
.sc-grow { flex: 1 1 auto; }
.sc-sum { border: 0; background: none; padding: 2px 0; font: 500 12.5px var(--io-font-ui); color: var(--io-muted); text-align: left; cursor: default; min-width: 0; overflow-wrap: anywhere; }
.sc-sum[data-sc-reveal] { cursor: pointer; text-decoration: underline dotted; }
.sc-sum.lv-error, .sc-l.lv-error .sc-v, .sc-l.lv-error .sc-src { font-family: var(--io-font-ui); font-size: 11.5px; margin-left: 6px; }
.sc-mk { color: var(--io-error-text); }
.sc-sum.lv-warn, .sc-l.lv-warn .sc-v, .sc-l.lv-warn .sc-src { font-family: var(--io-font-ui); font-size: 11.5px; margin-left: 6px; }
.sc-mk { color: var(--io-warn-text); }
.sc-src { font-family: var(--io-font-ui); font-size: 11.5px; margin-left: 6px; }
.sc-mk { font-size: 11px; font-weight: 600; margin-left: 6px; flex: none; }
.sc-searchw { position: relative; flex: 0 1 300px; min-width: 160px; }
.sc-search { width: 100%; box-sizing: border-box; font-size: 12px; padding: 4px 8px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text); }
.sc-search:focus { outline: var(--io-focus-width) solid var(--io-focus); outline-offset: -1px; }
.sc-sugg { position: absolute; z-index: 8; left: 0; right: 0; top: calc(100% + 3px); max-height: 340px; overflow: auto; background: var(--io-popover, var(--io-surface)); border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); box-shadow: var(--io-shadow-pop); padding: 3px; }
.sc-sg { display: flex; width: 100%; justify-content: space-between; gap: 10px; border: 0; background: none; padding: 4px 8px; font-size: 12px; color: var(--io-text); cursor: pointer; border-radius: var(--io-radius-sm); text-align: left; }
.sc-sg b { color: var(--io-text-strong); }
.sc-sg.on, .sc-sg:hover { background: var(--io-selected); }
.sc-sgm { padding: 4px 8px; }
.sc-faint, .sc-cnt { color: var(--io-faint); font-size: 11.5px; }
.sc-cnt { font-family: var(--io-font-mono); font-size: 11px; }
.sc-tg { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: var(--io-muted); cursor: pointer; }
.sc-seg { display: inline-flex; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); overflow: hidden; flex-wrap: wrap; }
.sc-seg button { border: 0; border-left: 1px solid var(--io-border); background: var(--io-control); color: var(--io-muted); padding: 3px 9px; font-size: 12px; cursor: pointer; white-space: nowrap; }
.sc-seg button:first-child { border-left: 0; }
.sc-seg button[aria-pressed="true"] { background: var(--io-selected); color: var(--io-text-strong); font-weight: 600; }
.sc-seg .sc-cnt { margin-left: 4px; }
.sc-wb { display: grid; grid-template-columns: minmax(0, 1fr) 7px minmax(0, var(--sc-plot-w)); align-items: start; min-width: 0; }
.sc-left { min-width: 0; border: 1px solid var(--io-border-soft); border-radius: var(--io-radius); background: var(--io-surface); overflow: hidden; }
.sc-split { align-self: stretch; cursor: col-resize; position: relative; min-height: 120px; touch-action: none; }
.sc-split::after { content: ""; position: absolute; left: 3px; top: 0; bottom: 0; width: 1px; background: var(--io-border-soft); }
.sc-split:hover::after, .sc-split:focus-visible::after { background: var(--io-focus); width: 2px; left: 2px; }
.sc-plot { position: sticky; top: var(--sc-top, 0px); max-height: calc(100vh - var(--sc-top, 0px) - 64px); overflow: auto; min-width: 0; border: 1px solid var(--io-border-soft); border-radius: var(--io-radius); background: var(--io-surface); padding: 0 0 8px; }
.sc-ph { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 10px; border-bottom: 1px solid var(--io-border-soft); }
.sc-ph h3 { margin: 0 auto 0 0; font: 600 13px var(--io-font-ui); color: var(--io-text-strong); }
.sc-win { font-size: 12px; padding: 2px 4px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text); }
.sc-charts { padding: 8px 10px 0; display: flex; flex-direction: column; gap: 8px; }
.sc-chart { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 6px; }
.sc-yax { display: flex; flex-direction: column; justify-content: space-between; font: 10.5px var(--io-font-mono); color: var(--io-faint); text-align: right; }
.sc-cv svg { display: block; width: 100%; }
.sc-grid { stroke: var(--io-border-soft); stroke-width: 1; }
.sc-xax { display: flex; justify-content: space-between; font: 10.5px var(--io-font-mono); color: var(--io-faint); margin-top: 2px; }
.sc-legend { display: flex; flex-direction: column; gap: 2px; padding: 8px 10px 0; }
.sc-lg { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto auto 20px; gap: 8px; align-items: center; font-size: 12px; }
.sc-lk { border: 0; background: none; padding: 0; text-align: left; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; color: var(--io-text); }
.sc-lv { color: var(--io-text-strong); font-variant-numeric: tabular-nums; }
.sc-lmm { color: var(--io-faint); font-size: 11px; font-variant-numeric: tabular-nums; }
.sc-x, .sc-add { border: 1px solid transparent; background: none; color: var(--io-muted); border-radius: var(--io-radius-sm); width: 20px; height: 20px; padding: 0; cursor: pointer; line-height: 1; }
.sc-x:hover, .sc-add:hover { border-color: var(--io-border); color: var(--io-text-strong); background: var(--io-control); }
.sc-sw { display: inline-block; width: 10px; height: 10px; border-radius: 2px; flex: none; margin-right: 6px; }
.sc-lg .sc-sw { margin: 0; }
.sc-empty { padding: 10px 12px; color: var(--io-faint); font-size: 12px; }
.sc-pe { text-align: center; padding: 40px 18px; line-height: 1.6; }
.sc-paused { padding: 6px 10px 0; }
.sc-strip { padding: 5px 10px; border-top: 1px solid var(--io-border-soft); background: var(--io-surface-2); }
.sc-th { display: grid; align-items: center; height: 24px; font-size: 11px; color: var(--io-muted); text-transform: uppercase; letter-spacing: .04em; border-bottom: 1px solid var(--io-border-soft); background: var(--io-surface-2); }
.sc-th > span { padding: 0 8px; white-space: nowrap; overflow: hidden; position: relative; }
.sc-th > span:first-child { overflow: visible; padding-left: 26px; }
.sc-thv { text-align: right; }
.sc-grip { position: absolute; top: -4px; bottom: -4px; right: -5px; width: 9px; cursor: col-resize; z-index: 2; touch-action: none; }
.sc-grip::after { content: ""; position: absolute; left: 4px; top: 4px; bottom: 4px; width: 1px; background: var(--io-border); }
.sc-grip:hover::after, .sc-grip:focus-visible::after { background: var(--io-focus); width: 2px; left: 3px; }
.sc-state .sc-th, .sc-state .sc-r.sc-l { grid-template-columns: var(--sc-name-w) minmax(130px, 1fr) 44px 0 24px; }
.sc-state.sparks .sc-th, .sc-state.sparks .sc-r.sc-l { grid-template-columns: var(--sc-name-w) minmax(130px, 1fr) 44px 104px 24px; }
.sc-state:not(.sparks) .sc-sp { display: none; }
.sc-r { display: grid; align-items: center; min-height: var(--sc-row); padding-right: 6px; border-bottom: 1px solid var(--io-border-soft); white-space: nowrap; }
.sc-r:last-child { border-bottom: 0; }
.sc-r > * { min-width: 0; }
.sc-r:hover { background: var(--io-hover); }
.sc-f { grid-template-columns: minmax(0, 1fr) auto; cursor: pointer; user-select: none; }
.sc-n { display: flex; align-items: center; padding-left: calc(6px + var(--sc-d, 0) * 16px); overflow: hidden; }
.sc-car { flex: none; width: 14px; color: var(--io-faint); font-size: 10px; text-align: center; margin-right: 4px; }
.sc-fn { font-size: 12px; font-weight: 600; color: var(--io-text-strong); margin-right: 6px; }
.sc-ln { font-size: 12px; overflow: hidden; text-overflow: ellipsis; color: var(--io-text); }
.sc-v { font-size: 12px; text-align: right; padding: 0 8px; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums; color: var(--io-text-strong); }
.sc-u { font-size: 11.5px; color: var(--io-faint); padding: 0 4px; overflow: hidden; text-overflow: ellipsis; }
.sc-sp { display: flex; align-items: center; padding: 0 4px; }
.sc-spark { width: 96px; height: 16px; display: block; }
.sc-spark path { fill: none; stroke: var(--io-muted); stroke-width: 1.2; vector-effect: non-scaling-stroke; }
.sc-l.num { cursor: pointer; }
.sc-l.on { background: var(--io-selected); }
.sc-more { padding: 5px 8px 5px calc(30px + var(--sc-d, 0) * 16px); font-size: 12px; color: var(--io-faint); border-bottom: 1px solid var(--io-border-soft); display: flex; gap: 10px; align-items: center; }
.sc-flash { animation: sc-flash 1.6s ease-out; }
@keyframes sc-flash { from { background: var(--io-info-soft); } }
.sc-legend-line { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 0 0 10px; }
.sc-legend-line b { color: var(--io-text-strong); font-family: var(--io-font-mono); font-weight: 600; }
.sc-card { border: 1px solid var(--io-border-soft); border-radius: var(--io-radius); background: var(--io-surface); margin: 0 0 12px; overflow: hidden; }
.sc-ch { display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: var(--io-surface-2); border-bottom: 1px solid var(--io-border-soft); min-width: 0; flex-wrap: wrap; }
.sc-ch h3 { margin: 0; font: 650 13.5px var(--io-font-ui); color: var(--io-text-strong); }
.sc-sub { color: var(--io-muted); font-size: 12px; min-width: 0; }
.sc-ap { font-size: 11.5px; font-weight: 600; padding: 1px 7px; border-radius: var(--io-radius-pill); border: 1px solid var(--io-border); color: var(--io-muted); }
.sc-ap.restart { color: var(--io-info-text); border-color: var(--io-info-line); }
.sc-config .sc-th, .sc-config .sc-r.sc-c { grid-template-columns: var(--sc-name-w) minmax(110px, 190px) 48px minmax(0, 1fr); }
.sc-cv { font-size: 12px; text-align: left; padding: 1px 8px; border: 1px solid transparent; background: none; color: var(--io-text-strong); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; border-radius: var(--io-radius-sm); }
button.sc-cv { cursor: text; }
button.sc-cv:hover { border-color: var(--io-border); background: var(--io-field); }
.sc-cv.ro { color: var(--io-text); }
.sc-was { color: var(--io-faint); text-decoration: line-through; }
.sc-pv, .sc-pr { color: var(--io-info-text); }
.sc-ed { display: flex; align-items: center; gap: 4px; padding: 0 4px; }
.sc-ed .er-in { width: 100%; min-width: 0; font-size: 12px; height: 22px; box-sizing: border-box; }
.sc-c.unsaved .sc-ln::before { content: "●"; color: var(--io-info); margin-right: 5px; font-size: 9px; vertical-align: 1px; }
.sc-notes { display: flex; gap: 8px; align-items: center; overflow: hidden; font-size: 11.5px; padding: 0 6px; }
.sc-note { color: var(--io-muted); white-space: nowrap; }
.sc-note.exp { color: var(--io-warn-text); }
.sc-note.uns, .sc-note.pend { color: var(--io-info-text); }
.sc-tag { font-size: 10.5px; font-weight: 600; padding: 0 6px; border-radius: var(--io-radius-pill); border: 1px solid var(--io-warn-line); color: var(--io-warn-text); }
.sc-bs { display: flex; gap: 8px; padding: 0 6px; white-space: nowrap; }
.sc-b { font-size: 11px; color: var(--io-muted); }
.sc-b.uns, .sc-b.pend { color: var(--io-info-text); }
.sc-b.exp { color: var(--io-warn-text); }
.sc-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 7px 10px; margin: 0 0 10px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: linear-gradient(var(--io-surface-2), var(--io-surface-2)), var(--io-surface); font-size: 12.5px; }
.sc-bar.sticky { position: sticky; top: var(--sc-top, 0px); z-index: 5; box-shadow: var(--io-shadow); }
.sc-bar.dirty, .sc-bar.ask { border-color: var(--io-info-line); background: linear-gradient(var(--io-info-soft), var(--io-info-soft)), var(--io-surface); }
.sc-bar.bad { border-color: var(--io-error-line); background: var(--io-error-soft); color: var(--io-error-text); }
.sc-confirm { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 10px 8px calc(30px + var(--sc-d, 0) * 16px); background: var(--io-warn-soft); border-bottom: 1px solid var(--io-warn-line); font-size: 12px; white-space: normal; }
.sc-cw { font-weight: 700; color: var(--io-warn-text); }
@media (max-width: 900px) { .sc-wb { grid-template-columns: minmax(0, 1fr); } .sc-split { display: none; } .sc-plot { position: static; margin-top: 10px; } }
`;
  function injectCss() {
    if (typeof document === 'undefined' || document.querySelector('style[data-layout="state-config"]')) return;
    const style = document.createElement('style');
    style.dataset.layout = 'state-config';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  root.IOStateConfig = { tree, leafName, matcher, suggestions, flatten, rowsFromGroups, rowsFromReading, readingFields, summary, applies, configRows, cfgStatus,
    stateHtml, configHtml, configText, wire, afterDraw, injectCss, goTo, UI, FILTERS };
})(typeof window !== 'undefined' ? window : globalThis);
