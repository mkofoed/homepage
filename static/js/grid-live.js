/*
 * Live power grid page: flow map, current stats and 24-hour charts.
 *
 * Initial state comes from json_script blocks; updates arrive over ws/grid/ every
 * minute, with JSON polling as a fallback. All text is set through textContent and
 * all graphics through DOM APIs.
 */
(function () {
  'use strict';

  var root = document.querySelector('[data-grid-live]');
  if (!root) return;

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var API_URL = root.getAttribute('data-api-url');
  var POLL_MS = 60 * 1000;
  var HISTORY_REFRESH_MS = 5 * 60 * 1000;
  var IDLE_MW = 5;

  var number = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
  var clock = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Copenhagen' });
  var hourOnly = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hourCycle: 'h23', timeZone: 'Europe/Copenhagen' });

  // Positions match the coastline drawn in dashboard/partials/grid_coastline.html.
  // Great Britain lies off the map, so its node sits at the western edge of the North Sea.
  // `label` places the name where no cable arrives: above, below, right, or inside the disc.
  var NODES = {
    NO: { x: 222, y: 66, r: 26, name: 'Norway', label: 'above' },
    SE: { x: 483, y: 174, r: 26, name: 'Sweden', label: 'above' },
    GB: { x: 68, y: 270, r: 26, name: 'Great Britain', label: 'below' },
    NL: { x: 134, y: 500, r: 26, name: 'Netherlands', label: 'right' },
    DE: { x: 329, y: 478, r: 26, name: 'Germany', label: 'below' },
    DK1: { x: 271, y: 262, r: 40, name: 'West Denmark', short: 'West', label: 'inside', home: true },
    DK2: { x: 397, y: 322, r: 32, name: 'East Denmark', short: 'East', label: 'inside', home: true },
    BH: { x: 539, y: 351, r: 20, name: 'Bornholm', label: 'below', home: true }
  };
  var NODE_CODES = { DK1: 'DK1', DK2: 'DK2', BH: 'BH' };

  function readJson(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }

  function svg(tag, attrs, parent) {
    var el = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(function (key) { el.setAttribute(key, attrs[key]); });
    if (parent) parent.appendChild(el);
    return el;
  }

  function fmt(value) {
    return value === null || value === undefined ? '–' : number.format(value);
  }

  function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }

  /* ---------- Flow map ---------- */

  var map = root.querySelector('[data-grid-map]');
  var linkLayer = map.querySelector('[data-grid-links]');
  var nodeLayer = map.querySelector('[data-grid-nodes]');
  var mapDesc = map.querySelector('[data-grid-map-desc]');
  var linkEls = {};

  function drawNodes() {
    Object.keys(NODES).forEach(function (key) {
      var node = NODES[key];
      var g = svg('g', { class: 'grid-node' + (node.home ? ' grid-node--home' : '') }, nodeLayer);
      svg('circle', { cx: node.x, cy: node.y, r: node.r, class: 'grid-node__disc' }, g);
      var inside = node.label === 'inside';
      var code = svg('text', { x: node.x, y: node.y + (inside ? -2 : 5), class: 'grid-node__code' }, g);
      code.textContent = NODE_CODES[key] || key;
      var side = node.label === 'right';
      var labelX = side ? node.x + node.r + 8 : node.x;
      var labelY = inside ? node.y + 16 : side ? node.y + 5 : node.label === 'above' ? node.y - node.r - 10 : node.y + node.r + 18;
      var label = svg('text', {
        x: labelX,
        y: labelY,
        class: 'grid-node__name' + (inside ? ' grid-node__name--inside' : '') + (side ? ' grid-node__name--side' : '')
      }, g);
      label.textContent = inside ? node.short : node.name;
    });
  }

  // A gently curved path between two nodes, trimmed so it starts and ends at their rims.
  function curve(from, to) {
    var dx = to.x - from.x;
    var dy = to.y - from.y;
    var length = Math.hypot(dx, dy) || 1;
    var ux = dx / length;
    var uy = dy / length;
    var start = { x: from.x + ux * (from.r + 6), y: from.y + uy * (from.r + 6) };
    var end = { x: to.x - ux * (to.r + 8), y: to.y - uy * (to.r + 8) };
    var bend = Math.min(26, length * 0.12);
    var control = { x: (start.x + end.x) / 2 - uy * bend, y: (start.y + end.y) / 2 + ux * bend };
    var mid = {
      x: 0.25 * start.x + 0.5 * control.x + 0.25 * end.x,
      y: 0.25 * start.y + 0.5 * control.y + 0.25 * end.y
    };
    return {
      d: 'M ' + start.x.toFixed(1) + ' ' + start.y.toFixed(1) +
        ' Q ' + control.x.toFixed(1) + ' ' + control.y.toFixed(1) +
        ' ' + end.x.toFixed(1) + ' ' + end.y.toFixed(1),
      mid: mid
    };
  }

  function ensureLink(flow) {
    if (linkEls[flow.id]) return linkEls[flow.id];
    var g = svg('g', { class: 'grid-link', 'data-link': flow.id }, linkLayer);
    var a = NODES[flow.area];
    var b = NODES[flow.neighbour];
    var track = svg('path', { class: 'grid-link__track', d: curve(a, b).d }, g);
    var stream = svg('path', { class: 'grid-link__flow', 'marker-end': 'url(#grid-arrow)' }, g);
    var label = svg('text', { class: 'grid-link__label' }, g);
    linkEls[flow.id] = { group: g, track: track, stream: stream, label: label };
    return linkEls[flow.id];
  }

  function renderFlows(flows) {
    var sentences = [];
    flows.forEach(function (flow) {
      if (!NODES[flow.area] || !NODES[flow.neighbour]) return;
      var el = ensureLink(flow);
      var mw = flow.mw;
      if (mw === null || mw === undefined) {
        el.group.classList.add('is-unknown');
        el.label.textContent = '';
        return;
      }
      el.group.classList.remove('is-unknown');

      // Positive values flow into the Danish side.
      var into = mw >= 0;
      var from = into ? NODES[flow.neighbour] : NODES[flow.area];
      var to = into ? NODES[flow.area] : NODES[flow.neighbour];
      var path = curve(from, to);
      var magnitude = Math.abs(mw);
      var share = clamp(magnitude / 1500, 0, 1);

      el.stream.setAttribute('d', path.d);
      el.stream.style.strokeWidth = (2.5 + share * 6).toFixed(1) + 'px';
      el.stream.style.animationDuration = (3.6 - share * 2.8).toFixed(2) + 's';
      el.group.classList.toggle('is-idle', magnitude < IDLE_MW);

      el.label.setAttribute('x', path.mid.x.toFixed(1));
      el.label.setAttribute('y', (path.mid.y - 8).toFixed(1));
      el.label.textContent = fmt(magnitude) + ' MW';

      if (magnitude >= IDLE_MW) {
        sentences.push(fmt(magnitude) + ' MW from ' + from.name + ' to ' + to.name);
      }
    });
    mapDesc.textContent = sentences.length
      ? 'Current flows: ' + sentences.join('; ') + '.'
      : 'No significant flows right now.';
  }

  /* ---------- Stats and production mix ---------- */

  function setText(selector, value) {
    var el = root.querySelector(selector);
    if (el) el.textContent = value;
  }

  var statusText = root.querySelector('[data-grid-status-text]');
  var statusEl = root.querySelector('[data-grid-status]');
  var liveTransport = 'connecting';
  var lastSnapshot = null;

  function renderStatus() {
    if (!lastSnapshot) return;
    var time = clock.format(new Date(lastSnapshot.timestamp));
    var stale = lastSnapshot.stale;
    statusEl.classList.toggle('is-stale', stale);
    statusEl.classList.toggle('is-live', !stale && liveTransport === 'socket');
    if (stale) {
      statusText.textContent = "Energinet's feed is delayed. Last reading " + time + ' Copenhagen time.';
    } else if (liveTransport === 'socket') {
      statusText.textContent = 'Live. Reading from ' + time + ' Copenhagen time.';
    } else {
      statusText.textContent = 'Reading from ' + time + ' Copenhagen time. Refreshing every minute.';
    }
  }

  function renderSnapshot(snapshot) {
    if (!snapshot) return;
    lastSnapshot = snapshot;

    setText('[data-grid-stat="co2"]', fmt(snapshot.co2_g_per_kwh));
    setText('[data-grid-stat="renewable"]', fmt(snapshot.renewable_share_pct));
    setText('[data-grid-stat="production"]', fmt(snapshot.total_production_mw));
    setText('[data-grid-stat="consumption"]', fmt(snapshot.consumption_mw));
    var net = snapshot.net_import_mw;
    setText('[data-grid-stat-label="net"]', net === null ? 'Net exchange' : net >= 0 ? 'Net import' : 'Net export');
    setText('[data-grid-stat="net"]', fmt(net === null ? null : Math.abs(net)));

    var production = snapshot.production || {};
    var total = snapshot.total_production_mw || 0;
    Object.keys(production).forEach(function (key) {
      setText('[data-grid-mix="' + key + '"]', fmt(production[key]));
      var seg = root.querySelector('[data-grid-seg="' + key + '"]');
      if (seg) seg.style.flexGrow = total > 0 ? String(Math.max(production[key] || 0, 0)) : '0';
    });

    renderFlows(snapshot.flows || []);
    renderStatus();
  }

  /* ---------- 24-hour charts ---------- */

  var history = [];
  var charts = {
    production: {
      el: root.ownerDocument.querySelector('[data-grid-chart="production"]'),
      layers: [
        { key: 'wind', className: 'grid-area--wind', label: 'Wind' },
        { key: 'solar', className: 'grid-area--solar', label: 'Solar' },
        { key: 'plants', className: 'grid-area--plants', label: 'Power plants' }
      ],
      unit: 'MW',
      stacked: true
    },
    co2: {
      el: root.ownerDocument.querySelector('[data-grid-chart="co2"]'),
      layers: [{ key: 'co2', className: 'grid-area--co2', label: 'CO₂' }],
      unit: 'g/kWh',
      stacked: false
    }
  };

  function niceMax(value) {
    if (value <= 0) return 1;
    var magnitude = Math.pow(10, Math.floor(Math.log10(value)));
    var steps = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
    for (var i = 0; i < steps.length; i++) {
      if (steps[i] * magnitude >= value) return steps[i] * magnitude;
    }
    return 10 * magnitude;
  }

  function drawChart(chart) {
    var el = chart.el;
    if (!el) return;
    el.replaceChildren();

    if (history.length < 2) {
      var empty = document.createElement('p');
      empty.className = 'grid-chart__empty';
      empty.textContent = 'History builds up as readings arrive. Check back in a little while.';
      el.appendChild(empty);
      return;
    }

    var width = Math.max(el.clientWidth, 280);
    var height = width < 480 ? 200 : 240;
    var pad = { top: 12, right: 12, bottom: 26, left: 44 };
    var innerW = width - pad.left - pad.right;
    var innerH = height - pad.top - pad.bottom;

    var tops = history.map(function (row) {
      var sum = 0;
      chart.layers.forEach(function (layer) {
        var v = row[layer.key] || 0;
        sum = chart.stacked ? sum + Math.max(v, 0) : Math.max(sum, v);
      });
      return sum;
    });
    var yMax = niceMax(Math.max.apply(null, tops) * 1.05);
    var t0 = new Date(history[0].t).getTime();
    var t1 = new Date(history[history.length - 1].t).getTime();
    var span = Math.max(t1 - t0, 1);

    function x(row) { return pad.left + ((new Date(row.t).getTime() - t0) / span) * innerW; }
    function y(value) { return pad.top + innerH - (value / yMax) * innerH; }

    var root2 = svg('svg', {
      viewBox: '0 0 ' + width + ' ' + height,
      width: width,
      height: height,
      class: 'grid-chart__svg',
      role: 'img',
      'aria-label': chart === charts.co2
        ? 'CO2 intensity over the last 24 hours, in grams per kilowatt-hour'
        : 'Production by source over the last 24 hours, in megawatts'
    }, el);

    // Horizontal grid and y labels.
    [0, 0.5, 1].forEach(function (fraction) {
      var value = yMax * fraction;
      var gy = y(value);
      svg('line', { x1: pad.left, x2: width - pad.right, y1: gy, y2: gy, class: 'grid-chart__rule' }, root2);
      var label = svg('text', { x: pad.left - 8, y: gy + 4, class: 'grid-chart__ylabel' }, root2);
      label.textContent = number.format(value);
    });

    // X labels on whole Copenhagen hours divisible by six.
    history.forEach(function (row) {
      var date = new Date(row.t);
      if (date.getUTCMinutes() !== 0) return;
      var hour = Number(hourOnly.format(date));
      if (hour % 6 !== 0) return;
      var label = svg('text', { x: x(row), y: height - 6, class: 'grid-chart__xlabel' }, root2);
      label.textContent = clock.format(date);
    });

    // Areas, stacked bottom-up.
    var base = history.map(function () { return 0; });
    chart.layers.forEach(function (layer) {
      var topLine = history.map(function (row, i) {
        var v = Math.max(row[layer.key] || 0, 0);
        return chart.stacked ? base[i] + v : v;
      });
      var d = 'M ' + x(history[0]).toFixed(1) + ' ' + y(topLine[0]).toFixed(1);
      for (var i = 1; i < history.length; i++) d += ' L ' + x(history[i]).toFixed(1) + ' ' + y(topLine[i]).toFixed(1);
      var line = d;
      for (var j = history.length - 1; j >= 0; j--) d += ' L ' + x(history[j]).toFixed(1) + ' ' + y(base[j]).toFixed(1);
      svg('path', { d: d + ' Z', class: 'grid-area ' + layer.className }, root2);
      svg('path', { d: line, class: 'grid-line ' + layer.className }, root2);
      if (chart.stacked) base = topLine;
    });

    // Hover readout.
    var cursor = svg('line', { y1: pad.top, y2: pad.top + innerH, class: 'grid-chart__cursor' }, root2);
    var hit = svg('rect', { x: pad.left, y: pad.top, width: innerW, height: innerH, class: 'grid-chart__hit' }, root2);
    var tip = document.createElement('div');
    tip.className = 'grid-chart__tip';
    tip.hidden = true;
    el.appendChild(tip);

    function show(event) {
      var box = hit.getBoundingClientRect();
      var ratio = clamp((event.clientX - box.left) / box.width, 0, 1);
      var target = t0 + ratio * span;
      var index = 0;
      var best = Infinity;
      history.forEach(function (row, i) {
        var dist = Math.abs(new Date(row.t).getTime() - target);
        if (dist < best) { best = dist; index = i; }
      });
      var row = history[index];
      var px = x(row);
      cursor.setAttribute('x1', px);
      cursor.setAttribute('x2', px);
      cursor.classList.add('is-visible');

      tip.replaceChildren();
      var head = document.createElement('strong');
      head.textContent = clock.format(new Date(row.t));
      tip.appendChild(head);
      chart.layers.slice().reverse().forEach(function (layer) {
        var line = document.createElement('span');
        line.textContent = layer.label + ': ' + fmt(row[layer.key]) + ' ' + chart.unit;
        tip.appendChild(line);
      });
      tip.hidden = false;
      var left = (px / width) * el.clientWidth;
      tip.style.left = clamp(left, 70, el.clientWidth - 70) + 'px';
    }

    function hide() {
      cursor.classList.remove('is-visible');
      tip.hidden = true;
    }

    hit.addEventListener('pointermove', show);
    hit.addEventListener('pointerdown', show);
    hit.addEventListener('pointerleave', hide);
  }

  function drawCharts() {
    drawChart(charts.production);
    drawChart(charts.co2);
  }

  /* ---------- Transport: WebSocket first, polling as fallback ---------- */

  var pollTimer = null;
  var reconnectDelay = 2000;

  function fetchLatest() {
    return fetch(API_URL, { headers: { Accept: 'application/json' } })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        if (!data) return;
        if (data.snapshot) renderSnapshot(data.snapshot);
        if (Array.isArray(data.history)) {
          history = data.history;
          drawCharts();
        }
      })
      .catch(function () { /* keep showing the last known state */ });
  }

  function startPolling() {
    if (pollTimer) return;
    pollTimer = window.setInterval(fetchLatest, POLL_MS);
  }

  function stopPolling() {
    if (!pollTimer) return;
    window.clearInterval(pollTimer);
    pollTimer = null;
  }

  function connect() {
    if (!('WebSocket' in window)) {
      liveTransport = 'polling';
      startPolling();
      return;
    }
    var scheme = window.location.protocol === 'https:' ? 'wss://' : 'ws://';
    var socket = new WebSocket(scheme + window.location.host + '/ws/grid/');

    socket.addEventListener('open', function () {
      liveTransport = 'socket';
      reconnectDelay = 2000;
      stopPolling();
      renderStatus();
    });
    socket.addEventListener('message', function (event) {
      try {
        var message = JSON.parse(event.data);
        if (message.type === 'grid_update') renderSnapshot(message.snapshot);
      } catch (e) { /* ignore malformed frames */ }
    });
    socket.addEventListener('close', function () {
      liveTransport = 'polling';
      renderStatus();
      startPolling();
      window.setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(reconnectDelay * 2, 60 * 1000);
    });
  }

  /* ---------- Boot ---------- */

  drawNodes();
  history = readJson('grid-history') || [];
  renderSnapshot(readJson('grid-snapshot'));
  drawCharts();

  var resizeFrame = null;
  if ('ResizeObserver' in window) {
    var lastWidth = 0;
    new ResizeObserver(function (entries) {
      var width = Math.round(entries[0].contentRect.width);
      if (width === lastWidth) return;
      lastWidth = width;
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(drawCharts);
    }).observe(charts.production.el);
  }

  window.setInterval(fetchLatest, HISTORY_REFRESH_MS);
  connect();
})();
