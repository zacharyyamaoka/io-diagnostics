// Contract pages (docs/contract-pages.md): ONE renderer per panel kind draws any part's page from its contract's page
// description and its reading. robot_models PEP 0007 (Zach, 2026-12-10): "describe the page, don't draw it" — the contract owns
// what its page shows (robot_models.interfaces.pages, sent as JSON by the part's plugin in describe `pages`), the driver owns the
// data (a `reading` record per entity), RobotDx owns the drawing, here. No page per type, no robot_models in the browser.
//
//   IOContractPage.sections(cp)                -> [{index, title}]: every Section, in page order
//   IOContractPage.placeOf(section)            -> 'state' | 'config' | 'command': where it is drawn (docs/peps/0017): a State or
//                                                 Configuration block, or the Command Panel (web/command/, opened from Utilities)
//   IOContractPage.sectionsIn(cp, place)       -> the Sections drawn there, in page order
//   IOContractPage.plotFields(cp, index)       -> the dotted fields that section plots (what /api/v1/reading?fields= asks for)
//   IOContractPage.render(cp, index, live, env) -> the section's HTML
//   IOContractPage.plugins[name] = (panel, value, env) => html    a part's own Custom panel; without it the panel is skipped
//   IOContractPage.display(value, unit)        -> {text, unit}: the unit converted for a person (angles in degrees), at display only
//
// Rules kept here: a standard panel is never dropped (one it cannot fill says why); a Custom panel whose plugin is missing is
// skipped, the standard ones still show; a panel's side effect is drawn as RobotDx's danger class; values are stored SI and
// converted only on the way to the screen (rad -> °, B -> GiB, Hz -> GHz, bit/s -> Gb/s, degC -> °C).
'use strict';
(function (root) {
  const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // RobotDx's danger classes (docs/actions-vocabulary-v0.1.md), the words the Utilities tab uses (detail/d6.js DANGER)
  const DANGER = { query: 'reads only', interrupts: 'interrupts what runs', changes: 'changes what the device stores', moves: 'makes hardware move' };
  const plugins = {};

  // ------------------------------------------------------------------------------------ units, at display only ----
  const BINARY = [['TiB', 2 ** 40], ['GiB', 2 ** 30], ['MiB', 2 ** 20], ['KiB', 2 ** 10], ['B', 1]];
  const DECIMAL = (base) => [[`T${base}`, 1e12], [`G${base}`, 1e9], [`M${base}`, 1e6], [`k${base}`, 1e3], [base, 1]];
  const SCALES = {
    B: BINARY, 'B/s': BINARY.map(([u, f]) => [`${u}/s`, f]), 'bit/s': DECIMAL('b/s'), Hz: DECIMAL('Hz'), W: [['kW', 1e3], ['W', 1]],
    s: [['s', 1], ['ms', 1e-3], ['µs', 1e-6]],
  };
  // a unit renamed or converted for a person: [factor, shown unit]
  const RENAME = { rad: [180 / Math.PI, '°'], 'rad/s': [180 / Math.PI, '°/s'], 'rad/s^2': [180 / Math.PI, '°/s²'], degC: [1, '°C'],
    'N.m': [1, 'N·m'], m: [1, 'm'], '1': [1, ''], '': [1, ''] };
  function scaleFor(unit, magnitude) {
    const steps = SCALES[unit];
    if (!steps) return { factor: (RENAME[unit] || [1, unit])[0], unit: (RENAME[unit] || [1, unit])[1] };
    const found = steps.find(([, size]) => magnitude >= size) || steps[steps.length - 1];
    return { factor: 1 / found[1], unit: found[0] };
  }
  function number(value, digits = 3) {
    if (!Number.isFinite(value)) return '—';
    const magnitude = Math.abs(value);
    if (magnitude !== 0 && (magnitude >= 1e6 || magnitude < 1e-3)) return value.toExponential(2);
    return Number(value.toPrecision(digits + (magnitude >= 100 ? 1 : 0))).toLocaleString('en-US', { maximumFractionDigits: 3 });
  }
  function duration(seconds) {
    const s = Math.round(seconds);
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : m ? `${m} min ${s % 60} s` : `${s} s`;
  }
  const hex4 = (n) => (typeof n === 'number' ? n.toString(16).padStart(4, '0') : String(n));
  function addressText(value) {
    if ('vendor_id' in value) {
      return [`USB ${hex4(value.vendor_id)}${value.product_id != null ? `:${hex4(value.product_id)}` : ''}`, value.serial, value.port_path ? `port ${value.port_path}` : '']
        .filter(Boolean).join(' · ');
    }
    return Object.entries(value).filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object').map(([k, v]) => `${k} ${v}`).join(' · ') || '—';
  }
  function display(value, unit = '') {
    if (value === null || value === undefined) return { text: '—', unit: '', missing: true };
    if (typeof value === 'boolean') return { text: value ? 'yes' : 'no', unit: '' };
    if (typeof value === 'string') return { text: value || '""', unit: '' };
    // a robot_msgs DeviceAddress (CanBusStatus.adapter, ...) reads as the address a person knows, never raw JSON
    if (value && typeof value === 'object' && !Array.isArray(value)) return { text: addressText(value), unit: '' };
    if (Array.isArray(value)) {
      const numbers = value.filter((v) => typeof v === 'number' && Number.isFinite(v));
      if (!value.length) return { text: 'none', unit: '' };
      if (numbers.length !== value.length) return { text: value.map((v) => display(v, unit).text).join(', '), unit: display(numbers[0] ?? null, unit).unit };
      const peak = Math.max(...numbers.map(Math.abs));
      const scale = scaleFor(unit, peak);
      if (value.length <= 4) return { text: numbers.map((v) => number(v * scale.factor)).join(', '), unit: scale.unit };
      const lo = Math.min(...numbers), hi = Math.max(...numbers), mean = numbers.reduce((a, b) => a + b, 0) / numbers.length;
      return { text: `${value.length} values · mean ${number(mean * scale.factor)} · ${number(lo * scale.factor)}–${number(hi * scale.factor)}`, unit: scale.unit };
    }
    if (typeof value === 'object') return { text: value.shape ? `${value.shape.join('×')} ${value.dtype || ''}`.trim() : JSON.stringify(value), unit: '' };
    if (unit === 's' && Math.abs(value) >= 120) return { text: duration(value), unit: '' };
    const scale = scaleFor(unit, Math.abs(value));
    return { text: number(value * scale.factor), unit: scale.unit };
  }

  // ------------------------------------------------------------------------------------ reading a value ----
  function at(value, dotted) {
    let here = value;
    for (const part of dotted ? dotted.split('.') : []) {
      if (here === null || typeof here !== 'object' || !(part in here)) return undefined;
      here = here[part];
    }
    return here;
  }
  const fieldsOf = (panel) => panel.fields || [];
  const dangerHtml = (effect) => (effect && effect !== 'query'
    ? `<span class="cp-danger cp-danger-${esc(effect)}" title="${esc(DANGER[effect] || effect)}">${esc(DANGER[effect] || effect)}</span>` : '');
  const head = (panel, right = '') => `<h3 class="cp-ph"><span>${esc(panel.title)}</span>${dangerHtml(panel.side_effect)}${right}</h3>`;
  const sourceValue = (panel, env) => (panel.source === 'state' || !panel.source ? env.value : (env.sources || {})[panel.source]);

  // ------------------------------------------------------------------------------------ one renderer per panel kind ----
  // WHY a stamp is a time of day, not a duration: a message's ``header.stamp`` is seconds since the epoch (robot_msgs Header);
  // shown as a duration it read "20797 d 17 h". Local time, to the second, like the Log tab.
  const isStamp = (field) => /(^|\.)stamp$/.test(field.path) && (field.unit || 's') === 's';
  function stampDisplay(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return display(value === 0 ? null : value, 's');
    const t = new Date(value * 1000), pad = (n) => String(n).padStart(2, '0');
    return { text: `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())} ${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`, unit: '' };
  }

  function valuesPanel(panel, env) {
    const value = sourceValue(panel, env);
    const rows = fieldsOf(panel).map((field) => {
      const shown = isStamp(field) ? stampDisplay(at(value, field.path)) : display(at(value, field.path), field.unit);
      return `<tr data-cp-field="${esc(field.path)}"><th scope="row">${esc(field.label)}</th>`
        + `<td class="${shown.missing ? 'cp-missing' : 'cp-num'}"${shown.missing ? ' title="not read on this machine"' : ''}>${esc(shown.text)}</td><td class="cp-unit">${esc(shown.unit)}</td></tr>`;
    }).join('');
    return `<section class="cp-panel cp-values" data-cp-kind="values">${head(panel)}<table class="cp-tbl"><tbody>${rows}</tbody></table></section>`;
  }

  const PALETTE = ['var(--io-accent)', 'var(--io-info)', 'var(--io-text)', 'var(--io-muted)'];
  function plotPanel(panel, env) {
    const series = (env.live && env.live.series) || {};
    const lines = [];
    fieldsOf(panel).forEach((field, which) => {
      const points = series[field.path] || [];
      const width = points.reduce((n, [, v]) => Math.max(n, Array.isArray(v) ? v.length : 1), 0);
      for (let element = 0; element < Math.max(width, 1); element += 1) {
        const xy = points.map(([t, v]) => [t, Array.isArray(v) ? v[element] : v]).filter(([, v]) => typeof v === 'number' && Number.isFinite(v));
        lines.push({ field, which, element, width, xy });
      }
    });
    // every value is converted to its field's display unit BEFORE it is plotted (rad -> °, Hz -> GHz): a plot never shows a
    // stored unit a person does not read (Zach: angles in degrees). The axis names the unit only when every field shares it.
    const peakOf = (line) => Math.max(0, ...line.xy.map(([, v]) => Math.abs(v)));
    const fieldScale = new Map(fieldsOf(panel).map((field) => [field.path, scaleFor(field.unit || '', Math.max(0, ...lines.filter((l) => l.field === field).map(peakOf)))]));
    for (const line of lines) { const s = fieldScale.get(line.field.path); line.xy = line.xy.map(([t, v]) => [t, v * s.factor]); }
    const all = lines.flatMap((line) => line.xy);
    const shownUnits = [...new Set([...fieldScale.values()].map((s) => s.unit))];
    const unit = shownUnits.length === 1 ? shownUnits[0] : '';
    const now = at(sourceValue(panel, env), (fieldsOf(panel)[0] || {}).path || '');
    const latest = fieldsOf(panel).map((field) => {
      const shown = display(at(sourceValue(panel, env), field.path), field.unit);
      return `<span class="cp-latest"><i class="cp-key" style="background:${PALETTE[fieldsOf(panel).indexOf(field) % PALETTE.length]}"></i>${esc(field.label)} <b>${esc(shown.text)}</b> ${esc(shown.unit)}</span>`;
    }).join('');
    if (!all.length) {
      return `<section class="cp-panel cp-plot" data-cp-kind="plot">${head(panel)}<div class="cp-legend">${latest}</div>`
        + `<div class="cp-empty">${now === null ? 'not read on this machine' : 'collecting points…'}</div></section>`;
    }
    const t0 = Math.min(...all.map(([t]) => t)), t1 = Math.max(...all.map(([t]) => t));
    let lo = Math.min(...all.map(([, v]) => v)), hi = Math.max(...all.map(([, v]) => v));
    if (unit === '%') { lo = Math.min(lo, 0); hi = Math.max(hi, 100); }
    if (hi - lo < 1e-12) { const pad = Math.abs(hi) * 0.05 || 1; hi += pad; if (lo !== 0) lo -= pad; } // a flat 0 rpm stays on the floor
    const scale = { factor: 1, unit };
    const W = 600, H = 120, x = (t) => (t1 > t0 ? ((t - t0) / (t1 - t0)) * W : W), y = (v) => H - ((v - lo) / (hi - lo)) * H;
    const paths = lines.filter((line) => line.xy.length).map((line) => {
      const d = line.xy.map(([t, v], i) => `${i ? 'L' : 'M'}${x(t).toFixed(1)},${y(v).toFixed(1)}`).join('');
      const many = line.width > 4;
      return `<path d="${d}" fill="none" stroke="${PALETTE[line.which % PALETTE.length]}" stroke-width="${many ? 1 : 1.75}" stroke-opacity="${many ? 0.55 : 1}" vector-effect="non-scaling-stroke"><title>${esc(line.field.label)}${line.width > 1 ? ` [${line.element}]` : ''}</title></path>`;
    }).join('');
    const axis = `<div class="cp-axis"><span>${esc(number(hi * scale.factor))} ${esc(scale.unit)}</span><span>${esc(number(lo * scale.factor))} ${esc(scale.unit)}</span></div>`;
    const span = `<span class="cp-span">${Math.round(t1 - t0)} s · ${lines.filter((l) => l.xy.length).length} line${lines.length === 1 ? '' : 's'}</span>`;
    return `<section class="cp-panel cp-plot" data-cp-kind="plot">${head(panel, span)}<div class="cp-legend">${latest}</div>`
      + `<div class="cp-chart">${axis}<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(panel.title)}">`
      + `<line x1="0" y1="${H}" x2="${W}" y2="${H}" class="cp-grid"/><line x1="0" y1="0" x2="${W}" y2="0" class="cp-grid"/>${paths}</svg></div></section>`;
  }

  function streamPanel(panel, env) {
    const value = at(sourceValue(panel, env), panel.field || '');
    const stream = (env.streams || []).find((s) => s.name === (panel.field || 'image') || s.name === panel.show);
    const size = value && typeof value === 'object' && value.width ? `${value.width}×${value.height}${value.encoding ? ` · ${value.encoding}` : ''}` : '';
    // WHY a canvas fed by the stream reader, not an <img> of the MJPEG URL (2026-12-11, Foxglove-level latency): the reader
    // decodes each part off the main thread, paints only the newest, and logs its capture stamp beside its paint time
    // (window.IOLatencyLog), which an <img> can do none of
    const body = stream && env.path
      ? `<canvas class="cp-stream-img" role="img" aria-label="${esc(panel.title)}" data-stream="${esc(stream.name)}" data-path="${esc(env.path)}" data-io-stream="/api/v1/frames/stream?path=${encodeURIComponent(env.path)}&stream=${encodeURIComponent(stream.name)}"></canvas>`
      : `<div class="cp-stream-none" data-cp-show="${esc(panel.show)}"><b>${esc(panel.show)}</b><span>${esc(size || 'no frame')}</span><span class="cp-dim">${stream ? '' : 'the driver declares no image stream for this panel yet'}</span></div>`;
    return `<section class="cp-panel cp-stream" data-cp-kind="stream">${head(panel)}${body}</section>`;
  }

  function linkPanel(panel, env) {
    const value = at(sourceValue(panel, env), panel.field);
    const names = Array.isArray(value) ? value : value ? [value] : [];
    // WHY a row link only when the host found the row (node.links, docs/peps/0008): the page knows the joint's name, the tree knows its row;
    // a name with no row stays a label, never a dead link
    const target = (name) => (env.links || {})[`${panel.to}:${name}`];
    const body = names.length ? names.map((name) => (target(name)
      ? `<a class="cp-link link" data-go="${esc(target(name))}" data-cp-link="${esc(panel.to)}:${esc(name)}" tabindex="0" title="open ${esc(panel.to)} ${esc(name)}">${esc(panel.to)} ${esc(name)}</a>`
      : `<span class="cp-link" data-cp-link="${esc(panel.to)}:${esc(name)}" title="no row for this ${esc(panel.to)} in RobotDx">${esc(panel.to)} ${esc(name)}</span>`)).join(' ')
      : '<span class="cp-missing">not linked</span>';
    return `<section class="cp-panel cp-linkp" data-cp-kind="link">${head(panel)}<div class="cp-links">→ ${body}</div></section>`;
  }

  function formPanel(panel, env) {
    const value = sourceValue(panel, env);
    const rows = fieldsOf(panel).map((field) => {
      const current = value ? display(at(value, field.path), field.unit) : { text: '', unit: '' };
      return `<label class="cp-frow"><span>${esc(field.label)}</span><input disabled value="${esc(current.text)}" placeholder="${esc(field.type || '')}"><span class="cp-unit">${esc(current.unit || field.unit || '')}</span></label>`;
    }).join('');
    const where = panel.kind === 'command_form' ? 'the Command console' : 'Configuration';
    // WHY read-only: the page never writes (v1: an act runs only from the Utilities / Configuration flows, with their gates)
    return `<section class="cp-panel cp-form" data-cp-kind="${esc(panel.kind)}">${head(panel)}<div class="cp-dim">${panel.generated ? `generated from the ${esc(panel.source)} type · ` : ''}sent from ${where}, never from this page</div>`
      + `<form class="cp-fields" onsubmit="return false">${rows || '<span class="cp-dim">no fields</span>'}</form></section>`;
  }

  function customPanel(panel, env) {
    const draw = plugins[panel.plugin];
    if (typeof draw !== 'function') return ''; // WHY skipped: a part's own panel needs its own plugin; the standard panels still show
    try { return `<section class="cp-panel cp-custom" data-cp-kind="custom" data-cp-plugin="${esc(panel.plugin)}">${head(panel)}${draw(panel, sourceValue(panel, env), env)}</section>`; } catch (error) {
      return `<section class="cp-panel cp-custom">${head(panel)}<div class="cp-missing">${esc(panel.plugin)} failed: ${esc(error.message)}</div></section>`;
    }
  }

  const PANELS = { values: valuesPanel, plot: plotPanel, stream: streamPanel, link: linkPanel,
    settings_form: formPanel, command_form: formPanel, custom: customPanel };

  function panelHtml(panel, env) {
    const draw = PANELS[panel.kind];
    if (!draw) return `<section class="cp-panel">${head(panel)}<div class="cp-missing">this RobotDx does not know a ${esc(panel.kind)} panel yet</div></section>`;
    return draw(panel, env);
  }

  // ------------------------------------------------------------------------------------ the page ----
  function sections(cp) {
    if (!cp || !cp.page || !Array.isArray(cp.page.sections)) return [];
    return cp.page.sections.map((section, index) => ({ index, title: section.title }));
  }
  // Where a Section is drawn (docs/peps/0017): a Section of settings forms only is a Configuration block; of command forms only, the
  // Command Panel's (its own page, opened from Utilities: never inline); anything else (values, plots, streams, links, mixed) State's.
  function placeOf(section) {
    const kinds = ((section && section.panels) || []).map((panel) => panel.kind);
    if (kinds.length && kinds.every((kind) => kind === 'settings_form')) return 'config';
    if (kinds.length && kinds.every((kind) => kind === 'command_form')) return 'command';
    return 'state';
  }
  // the sections drawn at `place`, in page order: [{index, title}]
  function sectionsIn(cp, place) {
    return sections(cp).filter((s) => placeOf(cp.page.sections[s.index]) === place);
  }
  function plotFields(cp, index) {
    const section = cp && cp.page && cp.page.sections[index];
    return section ? section.panels.filter((p) => p.kind === 'plot').flatMap((p) => fieldsOf(p).map((f) => f.path)) : [];
  }
  function render(cp, index, live, env = {}) {
    const section = cp && cp.page && cp.page.sections[index];
    if (!section) return `<div class="cp-missing">${esc((cp && cp.problem) || 'no page')}</div>`;
    const reading = (live && live.reading) || cp;
    // WHY sources from the reading (record 0.2 addendum, Reading.sources): a settings_form / command_form reads its own source
    // (``settings``), so the form shows the part's values, not only its fields' types; the live poll's reading wins over the node's
    const sources = { ...(env.sources || {}) };
    for (const given of [cp.sources, reading.sources]) {
      for (const [name, message] of Object.entries(given || {})) {
        sources[name] = message && typeof message === 'object' && !Array.isArray(message) ? { ...(sources[name] || {}), ...message } : message;
      }
    }
    const full = { ...env, value: reading.value, sources, live };
    const age = typeof reading.age_s === 'number' ? `read ${reading.age_s < 1 ? 'just now' : `${Math.round(reading.age_s)} s ago`}` : '';
    // WHY (build contract v1 §2; Zach, 2026-12-11, goal (a)): a page drawn from the registry's contract before any owner runs says so
    const behind = registryNote(cp, 'cp-note');
    const note = `${behind}<div class="cp-note">${esc(cp.page.title)} page${cp.contract ? ` · contract ${esc(cp.contract)}` : ''}${age ? ` · ${esc(age)}` : ''}${cp.stale ? ' · <b>stale</b>' : ''}</div>`;
    // WHY env.note === false: the State tab stacks several Sections and draws the page's note once above them, not once per block
    return `<div class="cp-page" data-cp-page="${esc(cp.id)}" data-cp-section="${esc(section.title)}">${env.note === false ? '' : note}${section.panels.map((panel) => panelHtml(panel, full)).join('')}</div>`;
  }

  const CSS = `
.cp-page { display: flex; flex-direction: column; gap: 14px; padding: 4px 0 24px; }
.cp-note { font-size: 12px; color: var(--io-faint); }
.cp-panel { border: 1px solid var(--io-border-soft); border-radius: var(--io-radius); padding: 10px 12px; background: var(--io-surface); min-width: 0; }
.cp-ph { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; font: 600 13px var(--io-font-ui); color: var(--io-text-strong); }
.cp-span { margin-left: auto; font: 400 12px var(--io-font-ui); color: var(--io-faint); }
.cp-danger { font: 600 11px var(--io-font-ui); padding: 1px 8px; border-radius: var(--io-radius-pill, 999px); border: 1px solid var(--io-border); color: var(--io-muted); }
.cp-danger-moves { border-color: var(--io-error); color: var(--io-error); }
.cp-danger-changes, .cp-danger-interrupts { border-color: var(--io-warn); color: var(--io-warn); }
.cp-tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.cp-tbl th, .cp-tbl td { padding: 3px 8px 3px 0; border-bottom: 1px solid var(--io-border-soft); text-align: left; vertical-align: baseline; }
.cp-tbl tbody th { font-weight: 400; color: var(--io-muted); width: 34%; }
.cp-num { font: 12.5px var(--io-font-mono); color: var(--io-text); font-variant-numeric: tabular-nums; }
.cp-unit { color: var(--io-faint); font-size: 12px; }
.cp-missing, .cp-empty, .cp-dim { color: var(--io-faint); font-size: 12px; }
.cp-legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 12px; color: var(--io-muted); margin-bottom: 6px; }
.cp-latest b { font: 600 12.5px var(--io-font-mono); color: var(--io-text-strong); }
.cp-key { display: inline-block; width: 10px; height: 3px; margin-right: 5px; vertical-align: middle; border-radius: 2px; }
.cp-chart { display: grid; grid-template-columns: auto 1fr; gap: 6px; align-items: stretch; }
.cp-chart svg { width: 100%; height: 120px; display: block; }
.cp-axis { display: flex; flex-direction: column; justify-content: space-between; font: 11px var(--io-font-mono); color: var(--io-faint); text-align: right; }
.cp-grid { stroke: var(--io-border-soft); stroke-width: 1; vector-effect: non-scaling-stroke; }
.cp-stream-img { max-width: 100%; border-radius: var(--io-radius-sm); display: block; }
.cp-stream-none { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; aspect-ratio: 16 / 9; max-height: 220px; border: 1px dashed var(--io-border); border-radius: var(--io-radius-sm); color: var(--io-muted); font-size: 12px; }
.cp-links { font-size: 13px; }
a.cp-link { cursor: pointer; }
.cp-link { display: inline-block; padding: 1px 8px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); font: 12px var(--io-font-mono); }
.cp-fields { display: grid; gap: 4px; margin-top: 6px; }
.cp-frow { display: grid; grid-template-columns: minmax(90px, 34%) 1fr auto; gap: 8px; align-items: center; font-size: 12.5px; color: var(--io-muted); }
.cp-frow input { font: 12px var(--io-font-mono); padding: 2px 6px; border: 1px solid var(--io-border-soft); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text); min-width: 0; }
`;
  // ------------------------------------------------------------------------------------ the stream reader ----
  // Every <canvas data-io-stream=URL> on the page reads its MJPEG stream (server.py _mjpeg: multipart parts with X-Frame-Seq
  // and X-Frame-Stamp) with fetch, decodes each JPEG with createImageBitmap (off the main thread), and paints the NEWEST one at the
  // next animation frame (a part that arrived while one was decoding is skipped, never queued). After each paint it appends
  // {path, stream, seq, stamp_ms, painted_ms} to window.IOLatencyLog (stamp: when the sensor took it, host clock; painted:
  // performance.timeOrigin + now), the numbers tests/test_acceptance_foxglove_latency.py holds. A canvas taken off the page
  // stops its reader; a stream that is not there yet (404) is asked again 300 ms later.
  // WHY this and not an <img> (2026-12-11, Zach: "like looking inside of a Foxglove viewer"): Foxglove's own image panel
  // decodes compressed frames client-side from a pushed binary stream and draws the latest; an <img> gives no frame event,
  // so the page could neither paint only the newest nor say how old a picture is.
  const LOG_MAX = 4000;
  const HEADER_END = new Uint8Array([13, 10, 13, 10]);
  function indexOf(buffer, needle, from) {
    outer: for (let i = from; i <= buffer.length - needle.length; i += 1) {
      for (let j = 0; j < needle.length; j += 1) if (buffer[i + j] !== needle[j]) continue outer;
      return i;
    }
    return -1;
  }
  function logPaint(entry) {
    const log = root.IOLatencyLog || (root.IOLatencyLog = []);
    log.push(entry);
    if (log.length > LOG_MAX) log.splice(0, log.length - LOG_MAX);
  }
  async function readStream(canvas) {
    const url = canvas.dataset.ioStream;
    const g = canvas.getContext('2d');
    const abort = new AbortController();
    canvas._ioReader = abort;
    let pending = null; let drawing = false; let decoding = false; let next = null;
    const paint = () => {
      drawing = false;
      if (!pending || !canvas.isConnected) return;
      const { bitmap, meta } = pending;
      pending = null;
      if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) { canvas.width = bitmap.width; canvas.height = bitmap.height; }
      g.drawImage(bitmap, 0, 0);
      bitmap.close();
      logPaint({ path: canvas.dataset.path, stream: canvas.dataset.stream, seq: meta.seq, stamp_ms: meta.stamp * 1000,
        painted_ms: performance.timeOrigin + performance.now() });
    };
    const decode = async (part) => {
      if (decoding) { next = part; return; } // the newest waits; an older one waiting is dropped
      decoding = true;
      try {
        for (let item = part; item; item = next, next = null) {
          let bitmap;
          // WHY decoded to the size the canvas is shown at (2026-12-11, the live 1080p OBSBOT / PIXY: a 1920 x 1080 bitmap drawn
          // into a ~1000 px panel cost a decode and a paint per frame the page could not keep up with): Foxglove's image panel
          // draws at the panel's size too. Never upscaled; the full frame is one click away (the lightbox reads the file)
          const shown = Math.round(((canvas.parentElement && canvas.parentElement.clientWidth) || 0) * (root.devicePixelRatio || 1));  // the panel, not the canvas: a canvas's own size is the last bitmap's (max-width 100 %)
          const options = shown > 0 && item.meta.width > shown ? { resizeWidth: shown, resizeQuality: 'low' } : undefined;
          try { bitmap = await createImageBitmap(new Blob([item.bytes], { type: item.type }), options); } catch (_) { continue; }
          if (pending) pending.bitmap.close();
          pending = { bitmap, meta: item.meta };
          if (!drawing) { drawing = true; requestAnimationFrame(paint); }
        }
      } finally { decoding = false; }
    };
    while (canvas.isConnected && !abort.signal.aborted) {
      try {
        const response = await fetch(url, { cache: 'no-store', signal: abort.signal });
        if (!response.ok || !response.body) { await new Promise((r) => setTimeout(r, 300)); continue; }
        const reader = response.body.getReader();
        // WHY a two-state parser (2026-12-11): joining every chunk onto the whole buffer and scanning it from byte 0 for the
        // header's end copied and searched each 150-350 kB JPEG many times over; a header is searched only in the header bytes,
        // and a body is copied once into its own array
        const text = new TextDecoder();
        let head = new Uint8Array(0); let body = null; let filled = 0; let meta = null;
        for (;;) {
          if (!canvas.isConnected) { abort.abort(); return; }
          const { value, done } = await reader.read();
          if (done) break;
          let chunk = value;
          while (chunk.length) {
            if (body) {
              const take = Math.min(body.length - filled, chunk.length);
              body.set(chunk.subarray(0, take), filled);
              filled += take; chunk = chunk.subarray(take);
              if (filled === body.length) { decode({ bytes: body, type: meta.type, meta: meta.meta }); body = null; }
              continue;
            }
            const from = Math.max(0, head.length - 3);
            const joined = new Uint8Array(head.length + chunk.length);
            joined.set(head); joined.set(chunk, head.length);
            const end = indexOf(joined, HEADER_END, from);
            if (end < 0) { head = joined.length > 65536 ? joined.subarray(joined.length - 3) : joined; chunk = chunk.subarray(chunk.length); continue; }
            const words = text.decode(joined.subarray(0, end));
            chunk = joined.subarray(end + 4); head = new Uint8Array(0);
            const length = Number((/Content-Length:\s*(\d+)/i.exec(words) || [])[1]);
            if (!Number.isFinite(length)) continue;
            const field = (name) => (new RegExp(`${name}:\\s*(\\S+)`, 'i').exec(words) || [])[1];
            meta = { type: (/Content-Type:\s*([^\r\n]+)/i.exec(words) || [])[1] || 'image/jpeg',
              meta: { seq: Number(field('X-Frame-Seq')), stamp: Number(field('X-Frame-Stamp')), width: Number(field('X-Frame-Width')) || 0 } };
            body = new Uint8Array(length); filled = 0;
            if (length === 0) body = null;
          }
        }
      } catch (_) {
        if (abort.signal.aborted) return;
      }
      await new Promise((r) => setTimeout(r, 300));
    }
  }
  function startStreams(scope) {
    for (const canvas of (scope || document).querySelectorAll('canvas[data-io-stream]')) {
      if (!canvas._ioReader) readStream(canvas);
    }
  }
  if (typeof document !== 'undefined' && typeof MutationObserver !== 'undefined') {
    const watchAdded = () => {
      new MutationObserver((records) => {
        for (const record of records) for (const node of record.addedNodes) {
          if (node.nodeType !== 1) continue;
          if (node.matches && node.matches('canvas[data-io-stream]')) startStreams(node.parentNode);
          else if (node.querySelector && node.querySelector('canvas[data-io-stream]')) startStreams(node);
        }
      }).observe(document.documentElement, { childList: true, subtree: true });
      startStreams(document);
    };
    if (document.documentElement) watchAdded();
  }

  function injectCss() {
    if (typeof document === 'undefined' || document.querySelector('style[data-layout="contract-page"]')) return;
    const style = document.createElement('style');
    style.dataset.layout = 'contract-page';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  // WHY (build contract v1 §2; Zach, 2026-12-11, goal (a)): a page drawn from the registry's contract before any owner runs says so,
  // on one renderer's page and on the State tab's stacked note alike (PEP 0018 fix lane: the State tab drew noteHtml, which lacked it)
  function registryNote(cp, cls = '') {
    if (!cp || cp.source !== 'registry') return '';
    return `<div${cls ? ` class="${cls}"` : ''} data-cp-registry>From the contract — no owner attached; values appear when it runs.${(cp.children || []).length ? ` Behind it: ${esc(cp.children.join(', '))}.` : ''}</div>`;
  }
  // the page's one-line note (its title, contract, how fresh), for a tab that stacks several Sections. WHY one element (the registry
  // line inside it): the live poll replaces [data-cp-note] by its outerHTML each second; a sibling would be drawn again each time
  function noteHtml(cp, live) {
    const reading = (live && live.reading) || cp || {};
    const age = typeof reading.age_s === 'number' ? `read ${reading.age_s < 1 ? 'just now' : `${Math.round(reading.age_s)} s ago`}` : '';
    const title = cp && cp.page ? cp.page.title : '';
    return `<div class="cp-note" data-cp-note>${registryNote(cp)}${esc(title)} page${cp && cp.contract ? ` · contract ${esc(cp.contract)}` : ''}${age ? ` · ${esc(age)}` : ''}${cp && cp.stale ? ' · <b>stale</b>' : ''}</div>`;
  }

  root.IOContractPage = { startStreams, sections, sectionsIn, placeOf, noteHtml, registryNote, plotFields, render, display, scaleFor, plugins, PANELS, injectCss, at };
})(typeof window !== 'undefined' ? window : globalThis);
