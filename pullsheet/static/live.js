/*
  Sift, Live watch. Vanilla JS, no build step.

  Two polls every two seconds: the watcher's state, and the selected notice.
  A section is redrawn only when its data changes, so a name being typed, a
  scroll position and the toggle all survive a poll. Every string from the API
  goes through textContent; nothing from the API is ever parsed as HTML.

  Add ?mock=1 to the address to run on embedded sample data with no network.
*/
(function () {
  'use strict';

  var MOCK = new URLSearchParams(window.location.search).has('mock');
  var API = '/api/v1';
  var POLL_MS = 2000;

  var ui = {
    state: null,
    detail: null,
    detailFor: null,
    selectedId: null,
    userPicked: false,
    inProgress: {},      // notice ids seen mid-pipeline, to auto-follow a new one
    mode: 'live',        // 'live' | 'feed'
    sigs: {},
    drafts: {},          // match_id -> {actor, note}
    actor: '',
    errors: {},          // match_id -> message
    pending: {},         // match_id -> true while a sign-off is in flight
    hadLines: {},        // notice id -> line count last drawn (for the print-in)
    offline: false,
    photoRows: null
  };

  try { ui.actor = window.sessionStorage.getItem('sift.actor') || ''; } catch (e) { /* private mode */ }

  // ---- small helpers ------------------------------------------------------

  function $(id) { return document.getElementById(id); }

  function append(el, kid) {
    if (kid == null || kid === false) return;
    if (Array.isArray(kid)) { kid.forEach(function (k) { append(el, k); }); return; }
    el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }

  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v == null || v === false) return;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = String(v);
        else if (k === 'value') el.value = v;
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }

  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }

  function changed(key, value) {
    var s;
    try { s = JSON.stringify(value); } catch (e) { s = String(Math.random()); }
    if (ui.sigs[key] === s) return false;
    ui.sigs[key] = s;
    return true;
  }

  function has(v) { return v !== null && v !== undefined && String(v).trim() !== ''; }

  function unstated() { return h('span', { class: 'unstated', text: 'not stated' }); }

  function valueOrUnstated(v) { return has(v) ? String(v) : unstated(); }

  function timeOf(iso) {
    if (!has(iso)) return null;
    var d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  }

  function shortTime(iso) {
    if (!has(iso)) return null;
    var d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  }

  function duration(ms) {
    if (typeof ms !== 'number' || !isFinite(ms)) return null;
    if (ms < 1000) return Math.round(ms) + ' ms';
    var s = ms / 1000;
    return (s < 10 ? s.toFixed(1) : String(Math.round(s))) + ' s';
  }

  function seconds(s) {
    if (typeof s !== 'number' || !isFinite(s)) return null;
    if (s < 90) return (s < 10 ? s.toFixed(1) : String(Math.round(s))) + ' s';
    return Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s';
  }

  function safeUrl(u) {
    if (!has(u)) return null;
    try {
      var p = new URL(String(u), window.location.href);
      return (p.protocol === 'http:' || p.protocol === 'https:') ? p.href : null;
    } catch (e) { return null; }
  }

  function link(u, text) {
    var href = safeUrl(u);
    if (!href) return document.createTextNode(text);
    return h('a', { href: href, target: '_blank', rel: 'noopener noreferrer', text: text });
  }

  function plural(n, one, many) { return n === 1 ? one : (many || one + 's'); }

  function quantityText(q, unit) {
    var n = typeof q === 'number' ? q : parseFloat(q);
    var u = String(unit || '').trim();
    var isCase = /^(cs|case|cases|ca)$/i.test(u);
    if (!isFinite(n)) return has(u) ? 'quantity not stated, ' + u : 'quantity not stated';
    var shown = Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100);
    if (isCase) return shown + ' ' + plural(n, 'case');
    return has(u) ? shown + ' ' + u : shown;
  }

  function cssEscape(s) {
    return (window.CSS && CSS.escape) ? CSS.escape(s) : String(s).replace(/["\\]/g, '\\$&');
  }

  // Redraw without losing the caret of a field the person is typing in.
  function keepFocus(fn) {
    var a = document.activeElement;
    var key = a && a.dataset ? a.dataset.key : null;
    var start = null, end = null;
    if (key) { try { start = a.selectionStart; end = a.selectionEnd; } catch (e) { /* not a text field */ } }
    fn();
    if (!key) return;
    var again = document.querySelector('[data-key="' + cssEscape(key) + '"]');
    if (again && again !== document.activeElement) {
      again.focus({ preventScroll: true });
      if (start != null) { try { again.setSelectionRange(start, end); } catch (e) { /* ignore */ } }
    }
  }

  function redraw(el, build) {
    var top = el.scrollTop;
    keepFocus(function () { clear(el); append(el, build()); });
    el.scrollTop = top;
  }

  function announce(text) { $('announcer').textContent = text; }

  // ---- network ------------------------------------------------------------

  function getJSON(path) {
    return fetch(API + path, { headers: { Accept: 'application/json' } }).then(function (r) {
      if (!r.ok) throw new Error('The server answered ' + r.status + '.');
      return r.json();
    });
  }

  function postJSON(path, body) {
    return fetch(API + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (data) {
        return { ok: r.ok, status: r.status, data: data };
      });
    });
  }

  function errorMessage(res, fallback) {
    var d = res && res.data;
    if (d && d.error && has(d.error.message)) return String(d.error.message);
    if (d && has(d.detail) && typeof d.detail === 'string') return d.detail;
    return fallback;
  }

  function loop(fn) {
    function run() {
      var p;
      try { p = fn(); } catch (e) { p = null; }
      Promise.resolve(p).catch(function () { /* shown by the caller */ }).then(function () {
        window.setTimeout(run, POLL_MS);
      });
    }
    run();
  }

  // ---- polling ------------------------------------------------------------

  function pollState() {
    var p = MOCK ? Promise.resolve(mock.state()) : getJSON('/live/state');
    return p.then(function (state) {
      ui.state = state || {};
      ui.offline = false;
      chooseSelection();
      renderChrome();
      renderStage();
      var sel = selectedSummary();
      if (sel && ui.detail && ui.detailFor === sel.id && has(ui.detail.stage) && ui.detail.stage !== sel.stage) pollDetailNow();
    }, function (err) {
      ui.offline = true;
      var line = $('watch-line');
      line.textContent = 'Cannot reach the watcher. Retrying every 2 seconds.';
      line.classList.add('is-offline');
      $('watch-meta').textContent = err && err.message ? err.message : '';
    });
  }

  function pollDetail() {
    var id = ui.selectedId;
    if (id == null) return null;
    var p = MOCK ? Promise.resolve(mock.detail(id)) : getJSON('/live/notices/' + encodeURIComponent(id));
    return p.then(function (detail) {
      if (id !== ui.selectedId) return;
      ui.detail = detail || {};
      ui.detailFor = id;
      renderStage();
    }, function () { /* the state poll reports connection trouble */ });
  }

  function notices() { return (ui.state && Array.isArray(ui.state.notices)) ? ui.state.notices : []; }

  function newestFirst(list) {
    return list.slice().sort(function (a, b) {
      var ta = Date.parse(a.first_seen_at) || 0, tb = Date.parse(b.first_seen_at) || 0;
      if (tb !== ta) return tb - ta;
      return (Number(b.id) || 0) - (Number(a.id) || 0);
    });
  }

  function isWorking(stage) { return stage === 'found' || stage === 'reading' || stage === 'read'; }

  // Follow the work: a notice the watcher has just found takes the stage, even
  // over a manual pick, because that is the moment worth watching. Otherwise
  // the newest matched notice, otherwise the newest of any kind.
  function chooseSelection() {
    var list = newestFirst(notices());
    var fresh = null;
    var seen = {};
    list.forEach(function (n) {
      var key = n.id + '|' + (n.first_seen_at || '');
      if (isWorking(n.stage)) {
        seen[key] = true;
        if (!ui.inProgress[key] && fresh == null) fresh = n.id;
      }
    });
    ui.inProgress = seen;

    var exists = list.some(function (n) { return n.id === ui.selectedId; });
    var next = ui.selectedId;
    if (fresh != null && !list.some(function (n) { return n.id === ui.selectedId && isWorking(n.stage); })) { next = fresh; ui.userPicked = false; }
    else if (!exists || !ui.userPicked) {
      // Stay with a notice until its sheet is done; then prefer one with cases to pull.
      var current = list.filter(function (n) { return n.id === ui.selectedId && isWorking(n.stage); })[0];
      var working = list.filter(function (n) { return isWorking(n.stage); })[0];
      var withPulls = list.filter(function (n) { return n.stage === 'matched' && n.pull_count > 0; })[0];
      var matched = list.filter(function (n) { return n.stage === 'matched'; })[0];
      var auto = current || working || withPulls || matched || list[0] || null;
      if (!exists || (auto && !ui.userPicked)) next = auto ? auto.id : null;
    }
    if (next !== ui.selectedId) select(next, false);
  }

  function select(id, byUser) {
    ui.selectedId = id;
    if (byUser) ui.userPicked = true;
    if (ui.detailFor !== id) { ui.detail = null; }
    renderNotices();
    renderStage();
    pollDetailNow();
  }

  function pollDetailNow() { var p = pollDetail(); if (p && p.catch) p.catch(function () {}); }

  // ---- header, sources, notices list -------------------------------------

  function renderChrome() {
    var s = ui.state || {};
    var k = s.kitchen || {};
    if (changed('kitchen', k)) {
      $('kitchen-name').textContent = has(k.name) ? k.name : 'Kitchen not named';
      var note = $('kitchen-note');
      var bits = [];
      if (has(k.note)) bits.push(k.note);
      if (typeof k.line_count === 'number') bits.push(k.line_count + ' ' + plural(k.line_count, 'line') + ' on record');
      note.textContent = bits.join(' · ');
      note.classList.toggle('is-sample', !!k.is_sample);
    }
    renderWatchLine();
    var w = s.watch || {};
    var meta = [];
    if (typeof w.tavily_calls === 'number') meta.push('Tavily calls ' + w.tavily_calls);
    if (typeof w.claude_calls === 'number') meta.push('Claude calls ' + w.claude_calls);
    if (has(w.model)) meta.push(w.model);
    renderStats();

    if (changed('sources', s.sources)) renderSources();
    renderNotices();
  }

  function renderStats() {
    var s = ui.state || {};
    var w = s.watch || {};
    var k = s.kitchen || {};
    var feed = s.feed || {};
    var n = Array.isArray(s.sources) ? s.sources.length : 0;
    var figs = [[n, plural(n, 'page') + ' watched']];
    if (typeof feed.median_days === 'number') figs.push([feed.median_days + ' days', 'data feed lag, median']);
    if (typeof w.tavily_calls === 'number') figs.push([w.tavily_calls, 'Tavily calls']);
    if (typeof w.claude_calls === 'number') figs.push([w.claude_calls, 'Claude calls']);
    if (typeof k.line_count === 'number') figs.push([k.line_count, 'kitchen lines']);
    if (!changed('stats', figs)) return;
    var root = $('stats');
    clear(root);
    figs.forEach(function (f) {
      root.appendChild(h('li', { class: 'stat' }, h('span', { class: 'stat__value', text: String(f[0]) }), h('span', { class: 'stat__label', text: f[1] })));
    });
  }

  function renderWatchLine() {
    if (ui.offline) return;
    var s = ui.state || {};
    var w = s.watch || {};
    var n = Array.isArray(s.sources) ? s.sources.length : 0;
    var parts = [];
    parts.push(w.running === false ? 'Watcher paused' : 'Watching ' + n + ' ' + plural(n, 'page'));
    var last = timeOf(w.last_tick_at);
    parts.push(last ? 'last check ' + last : 'no check yet');
    if (w.busy) parts.push('checking now');
    else if (w.running !== false && has(w.next_tick_at)) {
      var left = Math.round((Date.parse(w.next_tick_at) - Date.now()) / 1000);
      if (isFinite(left)) parts.push(left > 0 ? 'next in ' + left + ' s' : 'next check due');
    }
    var line = $('watch-line');
    line.classList.remove('is-offline');
    var text = parts.join(' · ');
    if (line.textContent !== text) line.textContent = text;
  }

  var SCOPE = { national: 'National', state: 'Washington State', county: 'King County' };

  function renderSources() {
    var list = (ui.state && Array.isArray(ui.state.sources)) ? ui.state.sources : [];
    var root = $('sources');
    clear(root);
    if (!list.length) { root.appendChild(h('li', { class: 'empty', text: 'No pages are being watched yet.' })); return; }
    list.forEach(function (src) {
      var scope = SCOPE[String(src.scope || '').toLowerCase()] || (has(src.scope) ? src.scope : null);
      var feed = has(src.feed_note) ? src.feed_note : (src.has_feed ? 'has a data feed' : 'no data feed');
      var isError = src.status === 'error';
      var state = h('p', { class: 'source__state' + (isError ? ' is-error' : '') });
      if (isError) {
        append(state, [h('strong', { text: 'Error' }), ': ', has(src.error) ? src.error : 'the page could not be read']);
      } else if (src.status === 'never' || !has(src.last_checked_at)) {
        append(state, 'Not checked yet');
      } else {
        var bits = [h('strong', { text: 'OK' }), ' · checked ' + (timeOf(src.last_checked_at) || 'earlier')];
        if (typeof src.items_seen === 'number') bits.push(' · ' + src.items_seen + ' ' + plural(src.items_seen, 'notice'));
        append(state, bits);
        if (typeof src.new_count === 'number' && src.new_count > 0) {
          append(state, [' · ', h('span', { class: 'source__new', text: src.new_count + ' new' })]);
        }
        if (src.from_cache) append(state, ' · from the saved copy');
      }
      var feedTag = src.has_feed ? (has(src.feed_note) && /late/.test(src.feed_note) ? 'feed runs late' : 'has a feed') : 'no data feed';
      if (src.key === 'fsis') feedTag = 'not in the FDA feed';
      root.appendChild(h('li', { class: 'source' + (isError ? ' is-error' : ''), title: (scope ? scope + ' · ' : '') + feed },
        link(src.url, has(src.agency) ? src.agency : 'Agency not stated'),
        h('span', { class: 'source__count', text: typeof src.items_seen === 'number' ? String(src.items_seen) : '–' }),
        (typeof src.new_count === 'number' && src.new_count > 0) ? h('span', { class: 'source__new', text: src.new_count + ' new' }) : null,
        h('span', { class: 'source__feed', text: isError ? 'error' : (src.from_cache ? 'saved copy' : feedTag) })));
    });
    fitStage();
  }

  // Size the three panels to what is left of the window, so the pull sheet is
  // on screen without scrolling. On a tall screen the timeline gets room too.
  function fitStage() {
    var grid = document.querySelector('.stage__grid');
    if (!grid) return;
    if (window.innerWidth <= 960) { grid.style.height = ''; return; }
    var top = grid.getBoundingClientRect().top + window.scrollY;
    var reserve = 16;
    var tl = $('timeline');
    if (window.innerHeight >= 900 && tl && tl.offsetHeight) reserve += tl.offsetHeight + 16;
    grid.style.height = Math.max(416, Math.round(window.innerHeight - top - reserve)) + 'px';
  }

  var STAGE = {
    found:          { label: 'Found',              cls: 'chip--working', progress: 'Fetching the full notice' },
    reading:        { label: 'Reading',            cls: 'chip--working', progress: 'Claude is reading the notice' },
    read:           { label: 'Read',               cls: 'chip--working', progress: 'Matching against the kitchen' },
    matched:        { label: 'Matched',            cls: 'chip--matched' },
    not_applicable: { label: 'Outside Washington', cls: 'chip--idle' },
    error:          { label: 'Error',              cls: 'chip--error' }
  };

  function stageInfo(stage) { return STAGE[stage] || { label: has(stage) ? String(stage) : 'Unknown', cls: 'chip--idle' }; }

  function renderNotices() {
    var list = newestFirst(notices());
    if (!changed('notices', [list, ui.selectedId])) return;
    var root = $('notices');
    keepFocus(function () {
      clear(root);
      if (!list.length) {
        root.appendChild(h('li', { class: 'empty', text: 'No notices yet. The watcher lists each one here as it finds it.' }));
        return;
      }
      list.forEach(function (n) {
        var info = stageInfo(n.stage);
        var pull = typeof n.pull_count === 'number' ? n.pull_count : 0;
        var held = typeof n.held_count === 'number' ? n.held_count : 0;
        var countsEl = h('span', { class: 'notice-row__counts' });
        if (n.stage === 'matched') {
          if (pull || held) append(countsEl, [h('strong', { text: pull + ' pull' }), ' · ' + held + ' held']);
          else append(countsEl, 'no match');
        }
        var title = h('span', { class: 'notice-row__title', text: has(n.title) ? n.title : 'Untitled notice' });
        if (info.progress) title.appendChild(h('span', { class: 'notice-row__progress', text: info.progress + '…' }));
        if (n.stage === 'error' && has(n.error)) title.appendChild(h('span', { class: 'notice-row__progress', text: n.error }));
        root.appendChild(h('li', null,
          h('button', {
            type: 'button', class: 'notice-row', 'data-key': 'notice-' + n.id,
            'aria-pressed': n.id === ui.selectedId ? 'true' : 'false',
            onclick: function () { select(n.id, true); }
          },
            h('span', null, h('span', { class: 'chip ' + info.cls, text: info.label })),
            h('span', { class: 'notice-row__source', text: has(n.source_name) ? n.source_name : (has(n.source_key) ? n.source_key : '') }),
            title,
            h('span', { class: 'notice-row__seen', text: timeOf(n.first_seen_at) ? 'seen ' + timeOf(n.first_seen_at) : '' }),
            countsEl)));
      });
    });
  }

  // ---- the stage ----------------------------------------------------------

  function selectedSummary() {
    var id = ui.selectedId;
    return notices().filter(function (n) { return n.id === id; })[0] || null;
  }

  function currentDetail() { return (ui.detail && ui.detailFor === ui.selectedId) ? ui.detail : null; }

  function renderStage() {
    var summary = selectedSummary();
    var detail = currentDetail();
    var n = {};
    if (summary) Object.keys(summary).forEach(function (k) { n[k] = summary[k]; });
    if (detail) Object.keys(detail).forEach(function (k) { if (detail[k] !== undefined) n[k] = detail[k]; });
    if (summary && has(summary.stage)) n.stage = summary.stage;   // the state poll is the fresher of the two
    var none = !summary && !detail;
    // A detail fetched before the notice changed stage is behind: wait for the next one
    // instead of drawing an empty sheet for a notice that has just been matched.
    var detailCurrent = !!detail && (!summary || !has(detail.stage) || detail.stage === summary.stage);

    if (changed('p1', [none, n.id, n.title, n.url, n.source_name, n.source_key, n.fetched_at, n.source_text, n.stage])) {
      redraw($('p1'), function () { return buildNotice(n, none); });
    }
    if (changed('p2', [none, n.id, n.stage, n.error, n.fields, n.reach, n.reasoning, n.entity])) {
      redraw($('p2'), function () { return buildRead(n, none); });
    }
    var feed = ui.state ? ui.state.feed : null;
    if (changed('p3', [none, n.id, n.stage, n.error, ui.mode, n.lines, n.feed_check, feed, n.reach, ui.errors, ui.pending, detailCurrent])) {
      var linesNow = Array.isArray(n.lines) ? n.lines.length : 0;
      var before = ui.hadLines[n.id];
      var fresh = ui.mode === 'live' && linesNow > 0 && before === 0;
      if (detailCurrent || (detail && n.stage !== 'matched')) ui.hadLines[n.id] = linesNow;
      redraw($('p3'), function () { return buildSheet(n, none, feed, detailCurrent, fresh); });
      keepFocus(function () {
        var slot = $('lines-slot');
        var moved = $('p3').querySelector('ul.lines');
        clear(slot);
        if (moved) slot.appendChild(moved);
        else slot.appendChild(h('p', { class: 'waiting', text: ui.mode === 'feed'
          ? 'Nothing. On the data feed alone, this kitchen would not know about this recall yet.'
          : 'The lines print here as soon as the notice is matched.' }));
      });
      if (fresh) {
        var pulls = n.lines.filter(function (l) { return l.status === 'PULL'; }).length;
        announce('Pull sheet ready: ' + pulls + ' ' + plural(pulls, 'line') + ' to pull.');
      }
    }
    if (changed('timeline', [n.id, n.timeline, n.elapsed_seconds])) renderTimeline(n);
  }

  function buildNotice(n, none) {
    if (none) return h('p', { class: 'waiting', text: 'No notice selected yet. When the watcher finds one it appears here.' });
    var meta = h('p', { class: 'notice__meta' });
    append(meta, ['Seen on ', h('strong', { text: has(n.source_name) ? n.source_name : (has(n.source_key) ? n.source_key : 'an agency page') })]);
    if (safeUrl(n.url)) append(meta, [' · ', link(n.url, 'Open the notice')]);
    var fetched = timeOf(n.fetched_at);
    if (fetched) append(meta, ' · fetched ' + fetched + ' through Tavily Extract');
    var out = [h('p', { class: 'notice__title', text: has(n.title) ? n.title : 'Untitled notice' }), meta];
    if (has(n.source_text)) {
      out.push(h('pre', { class: 'notice__text', tabindex: '0', 'aria-label': 'Text of the notice', text: n.source_text }));
    } else if (n.stage === 'error') {
      out.push(h('p', { class: 'waiting', text: 'The text of this notice could not be fetched.' }));
    } else {
      out.push(h('p', { class: 'waiting' }, h('strong', { text: 'Fetching the notice…' }), ' Tavily Extract is reading the page.'));
    }
    return out;
  }

  function fieldRow(label, f) {
    var value = f && typeof f === 'object' ? f.value : f;
    var quote = f && typeof f === 'object' ? f.quote : null;
    var dd = h('dd', null, valueOrUnstated(value));
    if (has(quote)) dd.appendChild(h('q', { class: 'quote', text: quote }));
    return h('div', { class: 'read__row' }, h('dt', { text: label }), dd);
  }

  function codesLine(label, list) {
    if (!Array.isArray(list) || !list.length) return null;
    var p = h('p', { class: 'codes' }, h('span', { text: label + ': ' }));
    list.forEach(function (c, i) { if (i) p.appendChild(document.createTextNode(', ')); p.appendChild(h('code', { text: c })); });
    return p;
  }

  function buildRead(n, none) {
    if (none) return h('p', { class: 'waiting', text: 'Nothing to read yet.' });
    var f = n.fields;
    if (!f) {
      if (n.stage === 'error') return h('p', { class: 'waiting' }, h('strong', { text: 'Reading stopped. ' }), has(n.error) ? n.error : 'No reason was recorded.');
      if (n.stage === 'found') return h('p', { class: 'waiting', text: 'Waiting for the full notice before Claude reads it.' });
      return h('p', { class: 'waiting' }, h('strong', { text: 'Claude is reading the notice…' }), ' Each field will show the words it came from.');
    }
    var dl = h('dl', { class: 'read' });
    dl.appendChild(fieldRow('Recalling firm', f.recalling_firm));
    dl.appendChild(fieldRow('Hazard', f.hazard));
    dl.appendChild(fieldRow('Classification', f.classification));
    dl.appendChild(fieldRow('Where it was shipped', f.distribution));
    dl.appendChild(fieldRow('Agency recall number', f.agency_recall_number));

    var products = Array.isArray(f.products) ? f.products : [];
    var pdd = h('dd');
    if (!products.length) pdd.appendChild(unstated());
    products.forEach(function (p) {
      var name = [p.brand, p.description].filter(has).join(' · ');
      var item = h('div', { class: 'product' },
        h('p', { class: 'product__name' }, has(name) ? name : unstated(), has(p.size) ? ' (' + p.size + ')' : null),
        codesLine('UPC', p.upcs), codesLine('Lot', p.lot_codes),
        codesLine('Date codes', p.date_codes), codesLine('Item codes', p.item_codes));
      if (has(p.quote)) item.appendChild(h('q', { class: 'quote', text: p.quote }));
      pdd.appendChild(item);
    });
    dl.appendChild(h('div', { class: 'read__row' }, h('dt', { text: 'Products (' + products.length + ')' }), pdd));

    if (Array.isArray(f.establishment_numbers) && f.establishment_numbers.length) {
      dl.appendChild(h('div', { class: 'read__row' }, h('dt', { text: 'Establishment numbers' }),
        h('dd', null, codesLine('EST', f.establishment_numbers))));
    }
    if (Array.isArray(f.dropped_codes) && f.dropped_codes.length) {
      var dropped = h('dd', { class: 'dropped' });
      f.dropped_codes.forEach(function (c, i) {
        if (i) dropped.appendChild(document.createTextNode(', '));
        dropped.appendChild(h('code', { text: typeof c === 'string' ? c : (c && (c.code || c.value)) || JSON.stringify(c) }));
      });
      dl.appendChild(h('div', { class: 'read__row' }, h('dt', { text: 'Dropped: not found in the notice' }), dropped));
    }

    var out = [dl];
    var r = n.reach;
    if (r) {
      var word = r.decision === 'yes' ? 'Yes' : r.decision === 'no' ? 'No' : 'Unclear, so treated as yes';
      var box = h('div', { class: 'reach reach--' + (r.decision === 'yes' ? 'yes' : r.decision === 'no' ? 'no' : 'unclear') },
        h('p', { class: 'reach__decision', text: 'Does it reach Washington? ' + word }),
        has(r.reason) ? h('p', { class: 'reach__reason', text: r.reason }) : null,
        has(r.quote) ? h('q', { class: 'quote', text: r.quote }) : null);
      out.push(box);
    }
    var e = n.entity;
    if (e && Array.isArray(e.brands) && e.brands.length) {
      var brands = h('dd');
      e.brands.forEach(function (b, i) {
        if (i) brands.appendChild(document.createTextNode(', '));
        var name = b && typeof b === 'object' ? b.name : b;
        brands.appendChild(link(b && b.source_url, has(name) ? String(name) : 'unnamed'));
      });
      var edl = h('dl', { class: 'read' }, h('div', { class: 'read__row' },
        h('dt', { text: 'Brands sold by ' + (has(e.firm) ? e.firm : 'this firm') + ' (Tavily search)' }), brands));
      if (has(e.summary)) edl.firstChild.appendChild(h('p', { class: 'quote', text: e.summary }));
      out.push(edl);
    }
    if (has(n.reasoning)) {
      out.push(h('details', { class: 'reasoning' }, h('summary', { text: "Claude's reasoning, summarised" }), h('p', { text: n.reasoning })));
    }
    return out;
  }

  var EVIDENCE = {
    gtin: 'GTIN', upc: 'UPC', mfr_item: 'manufacturer item number', lot: 'lot code',
    secondary_code: 'product code', firm_and_name: 'firm and product name', name: 'product name only'
  };

  function draft(id) { if (!ui.drafts[id]) ui.drafts[id] = {}; return ui.drafts[id]; }

  function signedText(l) {
    var who = has(l.decided_by) ? l.decided_by : 'name not recorded';
    var when = shortTime(l.decided_at);
    var verb = l.confirmed ? 'Pulled' : 'Cleared as not affected';
    return verb + ', signed ' + who + (when ? ' ' + when : '');
  }

  function checkIcon() {
    var ns = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 20 20'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('fill', 'none');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', 'M4 10.5l4 4 8-9'); path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '2.2'); path.setAttribute('stroke-linecap', 'round'); path.setAttribute('stroke-linejoin', 'round');
    svg.appendChild(path);
    return svg;
  }

  function buildLine(l) {
    var isPull = l.status === 'PULL';
    var signed = !!(l.confirmed || l.cleared);
    var id = l.match_id;
    var li = h('li', { class: 'line ' + (isPull ? 'line--pull' : 'line--held') + (signed ? ' is-signed' : '') });

    li.appendChild(h('div', { class: 'line__head' },
      h('span', { class: 'status ' + (isPull ? 'status--pull' : 'status--held'), text: isPull ? 'PULL' : 'HELD' }),
      h('span', { class: 'line__qty', text: quantityText(l.quantity, l.unit) }),
      h('span', { class: 'line__desc' }, valueOrUnstated(l.description))));

    var facts = h('dl', { class: 'line__facts' });
    facts.appendChild(h('div', null, h('dt', { text: 'Where' }), h('dd', null, valueOrUnstated(l.storage_location))));
    facts.appendChild(h('div', null, h('dt', { text: 'Lot' }), h('dd', null, has(l.lot_code) ? h('code', { text: l.lot_code }) : h('span', { class: 'unstated', text: 'not on the kitchen record' }))));
    if (has(l.brand)) facts.appendChild(h('div', null, h('dt', { text: 'Brand' }), h('dd', { text: l.brand })));
    if (has(l.pack_size)) facts.appendChild(h('div', null, h('dt', { text: 'Pack' }), h('dd', { text: l.pack_size })));
    li.appendChild(facts);

    var ev = h('p', { class: 'line__evidence' }, h('strong', { text: 'Matched on ' + (EVIDENCE[l.evidence_kind] || (has(l.evidence_kind) ? l.evidence_kind : 'evidence not stated')) + '.' }));
    if (has(l.trigger_inventory_text)) append(ev, [' Kitchen record: ', h('code', { text: l.trigger_inventory_text })]);
    if (has(l.trigger_recall_text)) append(ev, [' Notice: ', h('code', { text: l.trigger_recall_text })]);
    li.appendChild(ev);
    if (has(l.lot_note)) li.appendChild(h('p', { class: 'line__note', text: (isPull ? 'Note: ' : 'Held because: ') + l.lot_note }));
    if (has(l.recall_product)) {
      var also = l.also_count > 0 ? ' It also resembles ' + l.also_count + ' other product' + (l.also_count === 1 ? '' : 's') + ' in this notice; one signature covers them.' : '';
      li.appendChild(h('p', { class: 'line__note', text: 'Recalled product: ' + l.recall_product + '.' + also }));
    }

    if (signed) {
      li.appendChild(h('p', { class: 'signed' }, checkIcon(), signedText(l)));
      return li;
    }

    var d = draft(id);
    var err = ui.errors[id];
    var busy = !!ui.pending[id];
    var nameId = 'actor-' + id, noteId = 'note-' + id, errId = 'err-' + id;
    var form = h('form', { class: 'signoff', novalidate: true, onsubmit: function (e) { e.preventDefault(); signOff(l); } });
    form.appendChild(h('label', { class: 'field', for: nameId }, h('span', { text: 'Your name' }),
      h('input', {
        id: nameId, type: 'text', autocomplete: 'name', 'data-key': nameId,
        value: d.actor != null ? d.actor : ui.actor,
        'aria-invalid': err ? 'true' : null, 'aria-describedby': err ? errId : null,
        oninput: function (e) { draft(id).actor = e.target.value; }
      })));
    if (!isPull) {
      form.appendChild(h('label', { class: 'field', for: noteId }, h('span', { text: 'Why it is not affected' }),
        h('input', {
          id: noteId, type: 'text', 'data-key': noteId, value: d.note || '',
          placeholder: 'For example: lot on the case is 3B114',
          oninput: function (e) { draft(id).note = e.target.value; }
        })));
    }
    form.appendChild(h('button', {
      type: 'submit', class: 'btn' + (isPull ? ' btn--primary' : ''), 'data-key': 'sign-' + id,
      disabled: busy ? true : null, text: busy ? 'Saving…' : (isPull ? 'Confirm pulled' : 'Clear: not affected')
    }));
    if (err) form.appendChild(h('p', { class: 'signoff__error', id: errId, role: 'alert', text: err }));
    li.appendChild(form);
    return li;
  }

  function buildSheet(n, none, feed, hasDetail, fresh) {
    if (none) return h('p', { class: 'waiting', text: 'The pull sheet prints here as soon as a notice has been read and matched.' });
    return ui.mode === 'feed' ? buildFeedView(n, feed) : buildLiveView(n, hasDetail, fresh);
  }

  function buildLiveView(n, hasDetail, fresh) {
    var stage = n.stage;
    if (stage === 'error') {
      return h('p', { class: 'waiting' }, h('strong', { text: 'No pull sheet for this notice. ' }), has(n.error) ? n.error : 'The pipeline stopped before matching.');
    }
    if (stage === 'not_applicable') {
      return [
        h('p', { class: 'sheet__count sheet__count--none', text: 'Not matched: the notice says it did not ship to Washington.' }),
        h('p', { class: 'sheet__sub', text: (n.reach && has(n.reach.reason)) ? n.reach.reason : 'It stays on record. A person can still ask for a match.' }),
        h('p', { class: 'rows__actions' }, h('button', { type: 'button', class: 'btn', 'data-key': 'force-' + n.id, text: 'Match anyway', onclick: function () { forceMatch(n.id); } }))
      ];
    }
    if (stage !== 'matched') {
      var info = stageInfo(stage);
      return h('p', { class: 'waiting' }, h('strong', { text: (info.progress || 'Working') + '…' }), ' The sheet prints when matching finishes. Nobody has to ask for it.');
    }
    if (!hasDetail) return h('p', { class: 'waiting', text: 'Loading the pull sheet…' });

    var lines = Array.isArray(n.lines) ? n.lines : [];
    if (!lines.length) {
      return [
        h('p', { class: 'sheet__count sheet__count--none', text: "Nothing on this kitchen's shelves matches this notice." }),
        h('p', { class: 'sheet__sub', text: 'Every line on the kitchen record was checked against every code in the notice.' })
      ];
    }
    var pulls = lines.filter(function (l) { return l.status === 'PULL'; });
    var helds = lines.filter(function (l) { return l.status !== 'PULL'; });
    var units = {};
    var total = 0, countable = pulls.length > 0;
    pulls.forEach(function (l) {
      var q = typeof l.quantity === 'number' ? l.quantity : parseFloat(l.quantity);
      if (!isFinite(q)) countable = false; else total += q;
      units[/^(cs|case|cases|ca)$/i.test(String(l.unit || '').trim()) ? 'case' : String(l.unit || '').trim().toLowerCase()] = true;
    });
    var unitKeys = Object.keys(units);
    var heroN, heroLabel;
    if (!pulls.length) { heroN = '0'; heroLabel = 'to pull'; }
    else if (countable && unitKeys.length === 1 && unitKeys[0] === 'case') { heroN = String(total); heroLabel = plural(total, 'case') + ' to pull'; }
    else { heroN = String(pulls.length); heroLabel = plural(pulls.length, 'line') + ' to pull'; }

    var signedPulls = pulls.filter(function (l) { return l.confirmed || l.cleared; }).length;
    var sub = h('p', { class: 'sheet__sub' });
    append(sub, [h('strong', { text: pulls.length + ' ' + plural(pulls.length, 'line') + ' to pull' }),
      pulls.length ? ', ' + signedPulls + ' signed' : null]);
    if (helds.length) append(sub, [' · ', h('strong', { text: helds.length + ' held' }), ' until a named person clears ' + (helds.length === 1 ? 'it' : 'them')]);
    if (has(n.run_id)) append(sub, ' · run ' + n.run_id);

    var ul = h('ul', { class: 'lines' + (fresh ? ' is-fresh' : '') });
    pulls.concat(helds).forEach(function (l) { ul.appendChild(buildLine(l)); });
    return [h('p', { class: 'sheet__count' + (pulls.length ? '' : ' sheet__count--none') },
      h('span', { class: 'hero__n', text: heroN }), h('span', { class: 'hero__label', text: heroLabel })), sub, ul];
  }

  function buildFeedView(n, feed) {
    var fc = n.feed_check;
    var out = [];
    if (!fc) {
      out.push(h('p', { class: 'waiting', text: 'The data feed has not been checked for this notice yet.' }));
    } else if (fc.in_feed) {
      var count = typeof fc.feed_records === 'number' ? fc.feed_records : null;
      out.push(h('p', { class: 'feed__big', text: 'The data feed has this recall' + (count != null ? ' (' + count + ' ' + plural(count, 'record') + ').' : '.') }));
    } else {
      out.push(h('p', { class: 'feed__big', text: 'Nothing to pull. The data feed does not have this recall yet.' }));
    }
    if (fc && has(fc.note)) out.push(h('p', { class: 'feed__note', text: fc.note }));
    if (fc && timeOf(fc.checked_at)) out.push(h('p', { class: 'sheet__sub', text: 'Feed checked ' + timeOf(fc.checked_at) }));
    if (feed) {
      var stats = h('p', { class: 'feed__stats' });
      if (typeof feed.median_days === 'number') {
        append(stats, ['Median ', h('strong', { text: feed.median_days + ' days' }), ' from recall start to appearing in the feed']);
        if (typeof feed.fastest_days === 'number') append(stats, '; fastest ' + feed.fastest_days);
        if (typeof feed.q3_days === 'number') append(stats, '; one in four took ' + feed.q3_days + ' or more');
        if (typeof feed.sample_size === 'number') append(stats, '; measured on the ' + feed.sample_size + ' newest records');
        append(stats, '.');
      }
      if (has(feed.last_updated)) append(stats, ' Feed last updated ' + feed.last_updated + '.');
      out.push(stats);
      if (has(feed.note)) out.push(h('p', { class: 'sheet__sub', text: feed.note }));
    }
    return out;
  }

  function renderTimeline(n) {
    var root = $('timeline');
    var steps = Array.isArray(n.timeline) ? n.timeline : [];
    clear(root);
    steps.forEach(function (s) {
      var li = h('li', { class: 'step' }, h('p', { class: 'step__name', text: has(s.step) ? s.step : 'Step' }));
      var tool = h('p', { class: 'step__tool' });
      append(tool, has(s.tool) ? s.tool : 'tool not stated');
      var d = duration(s.ms);
      if (d) append(tool, [' · ', h('span', { class: 'step__ms', text: d })]);
      li.appendChild(tool);
      if (has(s.detail)) li.appendChild(h('p', { class: 'step__detail', text: s.detail }));
      root.appendChild(li);
    });
    var total = seconds(n.elapsed_seconds);
    $('stage-total').textContent = total ? 'Notice to pull sheet: ' + total : '';
    fitStage();
  }

  // ---- actions ------------------------------------------------------------

  function setActionStatus(text) { $('action-status').textContent = text; }

  function signOff(l) {
    var id = l.match_id;
    var d = draft(id);
    var isPull = l.status === 'PULL';
    var actor = String(d.actor != null ? d.actor : ui.actor).trim();
    var note = String(d.note || '').trim();
    delete ui.errors[id];
    if (!isPull && !note) { ui.errors[id] = 'Write why this line is not affected. The reason is kept with your name.'; renderStage(); return; }
    ui.pending[id] = true;
    renderStage();

    var done = function (res) {
      delete ui.pending[id];
      if (res.ok) {
        ui.actor = actor;
        try { window.sessionStorage.setItem('sift.actor', actor); } catch (e) { /* ignore */ }
        delete ui.drafts[id];
        announce((isPull ? 'Pull confirmed' : 'Line cleared') + ', signed ' + actor + '.');
        pollDetailNow();
      } else {
        ui.errors[id] = errorMessage(res, res.status === 400 ? 'Type your name. Nothing is cleared without one.' : 'That did not save. Try again.');
      }
      renderStage();
    };

    if (MOCK) { window.setTimeout(function () { done(mock.sign(id, isPull, actor)); }, 250); return; }
    var path = '/live/matches/' + encodeURIComponent(id) + (isPull ? '/confirm-pulled' : '/clear');
    postJSON(path, isPull ? { actor: actor } : { actor: actor, note: note })
      .then(done, function () { done({ ok: false, status: 0, data: null }); });
  }

  function forceMatch(id) {
    if (MOCK) { setActionStatus('Mock mode: no match was run.'); return; }
    postJSON('/live/notices/' + encodeURIComponent(id) + '/match', {}).then(function (res) {
      setActionStatus(res.ok ? 'Matching this notice now.' : errorMessage(res, 'The match could not be started.'));
      pollDetailNow();
    }, function () { setActionStatus('The match could not be started.'); });
  }

  function wireActions() {
    $('btn-check').addEventListener('click', function () {
      setActionStatus('Asking the watcher to check all pages…');
      if (MOCK) { setActionStatus('Mock mode: no pages were checked.'); return; }
      postJSON('/live/check', {}).then(function (res) {
        setActionStatus(res.ok ? 'Check started.' : errorMessage(res, 'The check could not be started.'));
        pollState();
      }, function () { setActionStatus('The check could not be started.'); });
    });
    $('btn-replay').addEventListener('click', function () {
      ui.userPicked = false;
      setActionStatus('Forgetting the newest notice…');
      if (MOCK) { setActionStatus('Mock mode: nothing was forgotten.'); return; }
      postJSON('/live/replay', {}).then(function (res) {
        setActionStatus(res.ok ? 'Forgotten. The watcher will find it again on its next check.' : errorMessage(res, 'Replay did not work.'));
        pollState();
      }, function () { setActionStatus('Replay did not work.'); });
    });
    $('mode-live').addEventListener('click', function () { setMode('live'); });
    $('mode-feed').addEventListener('click', function () { setMode('feed'); });
    $('photo').addEventListener('change', onPhoto);
  }

  function setMode(mode) {
    ui.mode = mode;
    $('mode-live').setAttribute('aria-pressed', mode === 'live' ? 'true' : 'false');
    $('mode-feed').setAttribute('aria-pressed', mode === 'feed' ? 'true' : 'false');
    renderStage();
  }

  // ---- kitchen records from a photo --------------------------------------

  var COLUMNS = [
    ['storage_location', 'Where it is kept', ''],
    ['description', 'Item description', 'col-desc'],
    ['quantity', 'Qty', 'col-qty'],
    ['unit', 'Unit', 'col-qty'],
    ['pack_size', 'Pack size', ''],
    ['upc', 'Case UPC', ''],
    ['lot_code', 'Lot', ''],
    ['brand', 'Brand', ''],
    ['manufacturer', 'Manufacturer', '']
  ];

  function setPhotoStatus(text, isError) {
    var el = $('photo-status');
    el.textContent = text;
    el.classList.toggle('is-error', !!isError);
  }

  function onPhoto(e) {
    var file = e.target.files && e.target.files[0];
    if (!file) return;
    setPhotoStatus('Claude is reading the photo…');
    if (MOCK) { window.setTimeout(function () { gotRows(mock.photo()); }, 400); return; }
    var body = new FormData();
    body.append('file', file);
    fetch(API + '/live/kitchen/photo', { method: 'POST', body: body, headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json().catch(function () { return null; }).then(function (data) { return { ok: r.ok, status: r.status, data: data }; }); })
      .then(function (res) {
        if (!res.ok) { setPhotoStatus(errorMessage(res, 'The photo could not be read. Try a closer, sharper photo.'), true); return; }
        gotRows(res.data || {});
      }, function () { setPhotoStatus('The photo could not be sent. Check the connection and try again.', true); });
  }

  function gotRows(data) {
    var rows = Array.isArray(data.rows) ? data.rows : [];
    ui.photoRows = rows.map(function (r) { var o = {}; COLUMNS.forEach(function (c) { o[c[0]] = (r && r[c[0]] != null) ? String(r[c[0]]) : ''; }); return o; });
    if (!rows.length) { setPhotoStatus(has(data.note) ? data.note : 'Nothing readable was found in that photo.', true); renderPhotoRows(); return; }
    setPhotoStatus(rows.length + ' ' + plural(rows.length, 'row') + ' read. Check each one against the label, then add.' + (has(data.note) ? ' ' + data.note : ''));
    renderPhotoRows();
  }

  function renderPhotoRows() {
    var root = $('photo-rows');
    clear(root);
    var rows = ui.photoRows;
    if (!rows || !rows.length) return;
    var table = h('table', { class: 'rows' });
    var head = h('tr');
    COLUMNS.forEach(function (c) { head.appendChild(h('th', { scope: 'col', class: c[2], text: c[1] })); });
    head.appendChild(h('th', { scope: 'col' }, h('span', { class: 'sr-only', text: 'Remove row' })));
    table.appendChild(h('thead', null, head));
    var body = h('tbody');
    rows.forEach(function (row, i) {
      var tr = h('tr');
      COLUMNS.forEach(function (c) {
        tr.appendChild(h('td', { class: c[2] }, h('input', {
          type: 'text', value: row[c[0]], 'aria-label': c[1] + ', row ' + (i + 1),
          oninput: function (e) { row[c[0]] = e.target.value; }
        })));
      });
      tr.appendChild(h('td', null, h('button', {
        type: 'button', class: 'btn btn--quiet', text: 'Remove', 'aria-label': 'Remove row ' + (i + 1),
        onclick: function () { ui.photoRows.splice(i, 1); renderPhotoRows(); }
      })));
      body.appendChild(tr);
    });
    table.appendChild(body);
    root.appendChild(h('div', { class: 'rows-wrap' }, table));
    root.appendChild(h('p', { class: 'rows__actions' },
      h('button', { type: 'button', class: 'btn btn--primary', text: 'Add to kitchen records', onclick: addRows }),
      h('button', { type: 'button', class: 'btn btn--quiet', text: 'Discard', onclick: function () { ui.photoRows = null; renderPhotoRows(); setPhotoStatus(''); } })));
  }

  function addRows() {
    var rows = (ui.photoRows || []).filter(function (r) { return has(r.description); });
    if (!rows.length) { setPhotoStatus('Every row needs an item description before it can be added.', true); return; }
    setPhotoStatus('Adding ' + rows.length + ' ' + plural(rows.length, 'row') + ' and matching again…');
    var done = function (res) {
      if (!res.ok) { setPhotoStatus(errorMessage(res, 'The rows were not added. Try again.'), true); return; }
      var d = res.data || {};
      var added = typeof d.added === 'number' ? d.added : rows.length;
      setPhotoStatus('Added ' + added + ' ' + plural(added, 'line') + ' to the kitchen records' + (has(d.run_id) ? ' (run ' + d.run_id + ')' : '') + '. The pull sheet above is matched again.');
      ui.photoRows = null;
      renderPhotoRows();
      $('photo').value = '';
      pollState(); pollDetailNow();
    };
    if (MOCK) { window.setTimeout(function () { done({ ok: true, data: { status: 'ok', run_id: 14, added: rows.length } }); }, 300); return; }
    postJSON('/live/kitchen/rows', { rows: rows }).then(done, function () { done({ ok: false, status: 0, data: null }); });
  }

  // ---- mock data: layout checks only -------------------------------------

  var mock = (function () {
    var t0 = Date.now();
    function ago(s) { return new Date(t0 - s * 1000).toISOString(); }
    var lines = [
      { match_id: 501, status: 'PULL', tier: 'CONFIRMED', storage_location: 'Dry storage, rack 2', description: 'CEREAL TOASTED OATS WG BULK 4/35 OZ', quantity: 3, unit: 'CS', pack_size: '4/35 oz', lot_code: 'L6305B', brand: 'Malt-O-Meal', evidence_kind: 'upc', trigger_inventory_text: '042400912345', trigger_recall_text: '0 42400 91234 5', lot_note: null, recall_product: 'Malt-O-Meal Toasted Oats 35 oz', cleared: false, confirmed: false, decided_by: null, decided_at: null },
      { match_id: 502, status: 'PULL', tier: 'PROBABLE', storage_location: 'Dry storage, rack 2', description: 'CEREAL FROSTED FLAKES BAG 4/40 OZ', quantity: 1, unit: 'CS', pack_size: '4/40 oz', lot_code: 'L6311A', brand: 'Malt-O-Meal', evidence_kind: 'lot', trigger_inventory_text: 'L6311A', trigger_recall_text: 'L6311A', lot_note: null, recall_product: 'Malt-O-Meal Frosted Flakes 40 oz', cleared: false, confirmed: false, decided_by: null, decided_at: null },
      { match_id: 503, status: 'HELD', tier: 'POSSIBLE', storage_location: 'Classroom breakfast cart', description: 'CEREAL CUP ASSORTED 96 CT', quantity: 2, unit: 'CS', pack_size: '96 ct', lot_code: null, brand: null, evidence_kind: 'name', trigger_inventory_text: 'CEREAL CUP', trigger_recall_text: 'cereal', lot_note: 'recall lot not tracked in inventory', recall_product: 'Select cereal products', cleared: false, confirmed: false, decided_by: null, decided_at: null }
    ];
    var noticeList = [
      { id: 7, source_key: 'fda', source_name: 'FDA recalls page', title: 'Post Consumer Brands Recalls Select Cereal Products Due to Potential Choking Hazard', url: 'https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts', first_seen_at: ago(95), stage: 'matched', reaches_washington: true, pull_count: 2, held_count: 1, elapsed_seconds: 41.2, error: null },
      { id: 6, source_key: 'fsis', source_name: 'USDA FSIS recalls', title: 'Kayem Foods Inc. Recalls Meat and Poultry Products Due to Possible Temperature Abuse', url: 'https://www.fsis.usda.gov/recalls', first_seen_at: ago(40), stage: 'reading', reaches_washington: null, pull_count: 0, held_count: 0, elapsed_seconds: null, error: null },
      { id: 5, source_key: 'wa_doh', source_name: 'WA Dept of Health recalls', title: 'KIND Voluntarily Recalls One Variety of Granola for Potential Undeclared Peanut Allergen', url: 'https://doh.wa.gov/you-and-your-family/food-safety/recalls', first_seen_at: ago(900), stage: 'matched', reaches_washington: true, pull_count: 0, held_count: 0, elapsed_seconds: 33.0, error: null },
      { id: 4, source_key: 'fsis', source_name: 'USDA FSIS recalls', title: 'Brett Anthony Foods Recalls Frozen Fully Cooked Cheeseburger Products Due to Misbranding', url: 'https://www.fsis.usda.gov/recalls', first_seen_at: ago(1500), stage: 'not_applicable', reaches_washington: false, pull_count: 0, held_count: 0, elapsed_seconds: 28.4, error: null }
    ];
    return {
      state: function () {
        var pulls = lines.filter(function (l) { return l.status === 'PULL'; }).length;
        noticeList[0].pull_count = pulls;
        return {
          generated_at: new Date().toISOString(),
          kitchen: { name: 'Sample school kitchen, Seattle', note: 'Mock data for layout checks. Not a real kitchen\u2019s records.', is_sample: true, line_count: 31 },
          watch: { running: true, interval_seconds: 30, last_tick_at: ago(12), next_tick_at: new Date(Date.now() + 18000).toISOString(), busy: false, tavily_calls: 37, claude_calls: 9, model: 'claude-fable-5-2' },
          sources: [
            { key: 'fsis', agency: 'USDA FSIS', name: 'Meat and poultry recalls', url: 'https://www.fsis.usda.gov/recalls', scope: 'national', has_feed: false, feed_note: 'not in the FDA data feed', last_checked_at: ago(12), status: 'ok', error: null, items_seen: 11, new_count: 1, from_cache: false },
            { key: 'fda', agency: 'FDA', name: 'Recalls, withdrawals and safety alerts', url: 'https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts', scope: 'national', has_feed: true, feed_note: 'feed: median 36 days late', last_checked_at: ago(12), status: 'ok', error: null, items_seen: 10, new_count: 0, from_cache: false },
            { key: 'wa_doh', agency: 'WA Department of Health', name: 'Food recalls and safety alerts', url: 'https://doh.wa.gov/you-and-your-family/food-safety/recalls', scope: 'state', has_feed: false, feed_note: 'no data feed', last_checked_at: ago(13), status: 'ok', error: null, items_seen: 42, new_count: 0, from_cache: true },
            { key: 'king_county', agency: 'Public Health, Seattle and King County', name: 'Foodborne illness outbreaks', url: 'https://kingcounty.gov/outbreak', scope: 'county', has_feed: false, feed_note: 'no data feed', last_checked_at: ago(14), status: 'error', error: 'the page timed out', items_seen: 6, new_count: 0, from_cache: false }
          ],
          feed: { measured_at: ago(3600), sample_size: 100, median_days: 36, fastest_days: 12, q3_days: 65, last_updated: '2026-12-02', note: 'The feed covers FDA foods only. It carries no meat or poultry recalls.' },
          notices: noticeList
        };
      },
      detail: function (id) {
        var n = noticeList.filter(function (x) { return x.id === id; })[0];
        if (!n) return {};
        var d = JSON.parse(JSON.stringify(n));
        if (id !== 7) {
          d.source_text = n.stage === 'reading' ? 'WASHINGTON, Oct. 17, 2026. Kayem Foods Inc., a Chelsea, Mass. establishment, is recalling approximately 1,584,361 pounds of ready-to-eat meat and poultry products…' : 'Sample notice text.';
          d.fetched_at = ago(38); d.fields = null; d.reach = n.stage === 'not_applicable' ? { decision: 'no', reason: 'The notice lists retail locations in Illinois and Wisconsin only.', quote: 'shipped to retail locations in Illinois and Wisconsin' } : null;
          d.reasoning = null; d.entity = null; d.timeline = [{ step: 'Found on the page', tool: 'Tavily Extract', detail: 'new link on the FSIS recalls page', ms: 3700, at: ago(40) }];
          d.feed_check = { in_feed: false, feed_records: 0, note: 'The FDA data feed carries no meat or poultry recalls, so this notice will never appear in it.', checked_at: ago(30) };
          d.lines = []; d.run_id = null;
          return d;
        }
        d.fetched_at = ago(92);
        d.source_text = 'COMPANY ANNOUNCEMENT\n\nPost Consumer Brands Recalls Select Cereal Products Due to Potential Choking Hazard\n\nLAKEVILLE, Minn. Post Consumer Brands is voluntarily recalling select cereal products sold under the Millville, Malt-O-Meal, Great Value, Mom\u2019s Best Cereals, Chestnut Hill, Amazon Grocery, Golden Valley Cereals, Bowl & Basket, Kiggins, Wegmans and Harris Teeter brands because they may contain small pieces of hard plastic.\n\nThe products were distributed nationwide through retail stores and foodservice distributors.\n\nAffected products:\nMalt-O-Meal Toasted Oats 35 oz, UPC 0 42400 91234 5, lot codes L6305B and L6306B, Best By 06/2027.\nMalt-O-Meal Frosted Flakes 40 oz, UPC 0 42400 91277 2, lot L6311A, Best By 06/2027.\n\nConsumers who have these products should not eat them. No injuries have been reported to date.\n\n(Mock text for layout checks.)';
        d.fields = {
          recalling_firm: { value: 'Post Consumer Brands', quote: 'Post Consumer Brands is voluntarily recalling select cereal products' },
          hazard: { value: 'Possible pieces of hard plastic (choking hazard)', quote: 'because they may contain small pieces of hard plastic' },
          classification: { value: null, quote: null },
          distribution: { value: 'Nationwide, retail and foodservice', quote: 'distributed nationwide through retail stores and foodservice distributors' },
          agency_recall_number: { value: null, quote: null },
          products: [
            { description: 'Toasted Oats', brand: 'Malt-O-Meal', size: '35 oz', upcs: ['0 42400 91234 5'], lot_codes: ['L6305B', 'L6306B'], date_codes: ['06/2027'], item_codes: [], quote: 'Malt-O-Meal Toasted Oats 35 oz, UPC 0 42400 91234 5, lot codes L6305B and L6306B' },
            { description: 'Frosted Flakes', brand: 'Malt-O-Meal', size: '40 oz', upcs: ['0 42400 91277 2'], lot_codes: ['L6311A'], date_codes: ['06/2027'], item_codes: [], quote: 'Malt-O-Meal Frosted Flakes 40 oz, UPC 0 42400 91277 2, lot L6311A' }
          ],
          establishment_numbers: [],
          dropped_codes: ['L6312A']
        };
        d.reach = { decision: 'yes', reason: 'The notice says the products went out nationwide, including through foodservice distributors.', quote: 'distributed nationwide through retail stores and foodservice distributors' };
        d.reasoning = 'The notice names two products with UPCs and lot codes. Distribution is stated as nationwide and includes foodservice, so it can reach a Washington school kitchen. One lot code I first read as L6312A does not appear in the text and was dropped by the check.';
        d.entity = { firm: 'Post Consumer Brands', brands: [{ name: 'Malt-O-Meal', source_url: 'https://www.postconsumerbrands.com/' }, { name: 'Great Value (made for Walmart)', source_url: null }, { name: "Mom's Best Cereals", source_url: null }], summary: 'Kitchen records usually carry the brand on the case, not the maker, so these names are matched too.' };
        d.timeline = [
          { step: 'Found on the page', tool: 'Tavily Extract', detail: 'new row on the FDA recalls page', ms: 3700, at: ago(95) },
          { step: 'Fetched the notice', tool: 'Tavily Extract', detail: 'full announcement, 4,180 characters', ms: 2900, at: ago(92) },
          { step: 'Read into fields', tool: 'Claude', detail: '2 products, 3 lot codes, 1 code dropped', ms: 27400, at: ago(64) },
          { step: 'Looked up brands', tool: 'Tavily Search', detail: '3 brand names for the firm', ms: 5100, at: ago(59) },
          { step: 'Matched the kitchen', tool: 'Sift matcher', detail: '31 lines checked, 2 PULL, 1 HELD', ms: 180, at: ago(54) }
        ];
        d.feed_check = { in_feed: false, feed_records: 0, note: 'The FDA data feed has no record for Post Consumer Brands dated after 2026-11-01.', checked_at: ago(54) };
        d.lines = JSON.parse(JSON.stringify(lines));
        d.run_id = 13;
        return d;
      },
      sign: function (id, isPull, actor) {
        if (!actor) return { ok: false, status: 400, data: { error: { code: 'actor_required', message: 'A name is required. Nothing is cleared without one.' } } };
        lines.forEach(function (l) {
          if (l.match_id !== id) return;
          if (isPull) l.confirmed = true; else l.cleared = true;
          l.decided_by = actor; l.decided_at = new Date().toISOString();
        });
        return { ok: true, status: 200, data: {} };
      },
      photo: function () {
        return { note: 'Mock rows.', rows: [
          { storage_location: 'Walk-in cooler', description: 'YOGURT STRAWBERRY LOWFAT 48/4 OZ', quantity: 4, unit: 'CS', pack_size: '48/4 oz', upc: '070470003016', lot_code: '24NOV26', brand: 'Yoplait', manufacturer: 'General Mills' },
          { storage_location: 'Dry storage', description: 'GRANOLA OATS HONEY 6/11 OZ', quantity: 2, unit: 'CS', pack_size: '6/11 oz', upc: '', lot_code: '', brand: 'KIND', manufacturer: '' }
        ] };
      }
    };
  })();

  // ---- start --------------------------------------------------------------

  function start() {
    wireActions();
    loop(pollState);
    window.setTimeout(function () { loop(pollDetail); }, 600);
    window.setInterval(renderWatchLine, 1000);
    window.addEventListener('resize', fitStage);
    fitStage();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
