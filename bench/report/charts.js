'use strict';
const data = /*DATA*/;
const $ = id => document.getElementById(id);
const pairFor = (name, count, group = 'all', source = data.web) =>
  source.find(([a]) => a.case === name && a.clients === count && a.group === group);
const colors = ['eagle', 'phx', 'cap', 'both'];
const names = ['Blood Eagle', 'Phoenix', 'Eagle · 4 writers', 'Eagle · 4 total'];
const titles = {
  lookup: 'JSON lookup', html: 'HTML list', quote: 'JSON quote', missing: 'Invalid / missing ID',
  health: 'Health · inline on Eagle', echo: '64 KiB echo', read: 'SQLite read', bump: 'SQLite update',
  heartbeat: 'WebSocket heartbeat', fanout: 'Room broadcast', wait: '5 ms wait',
  paced: 'Paced JSON', isolation: '32 waits + health'
};
const metrics = {
  ops_s: ['Throughput', 'ops/s', 0], p50_ms: ['Median latency', 'ms', 3],
  p95_ms: ['p95 latency', 'ms', 3], p99_ms: ['p99 latency', 'ms', 3],
  cpu_us: ['App CPU', 'µs/op', 1], app_us: ['App CPU', 'µs/req', 1],
  pg_us: ['Database CPU', 'µs/req', 1], rss_MiB: ['Resident memory', 'MiB', 1],
  up_B: ['To server', 'B/op', 1], down_B: ['From server', 'B/op', 1],
  lock_pct: ['Lock waits', '% of sessions', 1]
};
const common = ['ops_s', 'p50_ms', 'p95_ms', 'p99_ms'];
const format = (value, digits = 0) => Number(value).toLocaleString('en-US', {
  minimumFractionDigits: digits, maximumFractionDigits: digits
});
const value = (v, key) => format(v, metrics[key][2]);
const direction = key => key === 'ops_s' ? '↑ Higher' : '↓ Lower';
const unit = key => metrics[key][1] + ' · ' + direction(key);

const percentileTip = pct => `The latency at or below which ${pct}% of requests finished in a run. The chart shows the median across runs.`;
const tips = {
  baseline: 'No per-book limit. Requests for one book can use the entire PostgreSQL connection pool.',
  cap1: 'Blood Eagle lets one update per book reach a worker at a time. Reads bypass the limit.',
  cap2: 'Blood Eagle lets two updates per book reach workers at a time. Reads bypass the limit.',
  cap4: 'Blood Eagle allows up to four updates at a time per book. Reads bypass this limit. A fifth update waits without taking a worker or database connection.',
  book4: 'Reads and updates share four slots per book in Blood Eagle. Three reads and one update fill all four. The next request for that book waits.',
  pool: 'The number of PostgreSQL connections each app can use at once. Per-book limits leave this pool size unchanged.',
  mix: 'Reads first, updates second. An 80 / 20 mix sends four reads for every update.',
  separate: 'Each client uses its own book. Clients never compete for the same row.',
  shared: 'All clients target the same book. If two updates overlap, PostgreSQL makes one wait for the other.',
  original: 'The first test measured 30 requests per client in each round.',
  longer: 'The repeat measured 120 requests per client, four times as many as the first test.',
  fresh: 'A fresh set of six rounds at 120 requests per client checked whether the earlier result held up.',
  steal: 'Time the host withheld from the virtual CPUs assigned to PostgreSQL, averaged across those CPUs.',
  lock_pct: 'Share of sampled PostgreSQL sessions waiting for a lock. The total includes idle connections.',
  p50_ms: percentileTip(50), p95_ms: percentileTip(95), p99_ms: percentileTip(99),
  scheduled: 'Start the clock when the client was due to send the request. Any delay before sending counts.',
  sent: 'Start the clock when the client sends the request. Stop when it finishes checking the reply.',
  cpu_us: 'Microseconds of app CPU time per request, summed across threads. Time spent waiting adds no CPU time.',
  rss_MiB: 'Resident set size in mebibytes. This counts physical memory mapped by the app, including shared pages, at the end of the run.',
  down_B: 'Bytes received per reply, including HTTP headers and body. Network packet headers are excluded.',
  rounds: 'Each marker shows who led that round for the selected metric. A hollow marker means a tie.'
};
const term = (key, label) => `<button type="button" aria-describedby="tip-${key}">${label}</button>`;
const buildName = i => term(['baseline', 'baseline', 'cap4', 'book4'][i], names[i]);
const legend = (order = [0, 1], label = i => names[i]) => order.map(i =>
  `<span class="${colors[i]}"><i></i>${label(i)}</span>`).join('');
document.querySelectorAll('.legend').forEach(el => el.innerHTML = legend());

// Keep descriptions available to assistive technology before focus, even after a chart redraw.
function setupTooltips() {
  for (const [key, text] of Object.entries(tips)) {
    const node = document.createElement('div');
    node.id = 'tip-' + key;
    node.setAttribute('role', 'tooltip');
    node.hidden = true;
    node.textContent = text;
    document.body.append(node);
  }
  let anchor, tip, leaveTimer;
  const trigger = event => event.target.closest('button[aria-describedby^="tip-"]');
  function hide() {
    clearTimeout(leaveTimer);
    if (tip) {
      tip.hidden = true;
      if (tip.parentNode !== document.body) document.body.append(tip);
    }
    tip = anchor = null;
  }
  function position() {
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const top = document.querySelector('header').getBoundingClientRect().bottom;
    if (!anchor.isConnected || rect.bottom < top || rect.top > innerHeight) return hide();
    const gap = 9, w = tip.offsetWidth, h = tip.offsetHeight;
    const center = rect.left + rect.width / 2;
    const x = Math.max(gap, Math.min(center - w / 2, root.clientWidth - w - gap));
    const y = rect.top - gap - h;
    tip.style.left = x + 'px';
    tip.style.top = (y >= top ? y : Math.min(rect.bottom + gap, innerHeight - h - gap)) + 'px';
    tip.style.setProperty('--point', (center - x) + 'px');
    tip.classList.toggle('below', y < top);
  }
  function show(button) {
    hide();
    anchor = button;
    tip = $(button.getAttribute('aria-describedby'));
    // A modal dialog sits above the rest of the page and makes it inert.
    button.closest('dialog')?.append(tip);
    tip.hidden = false;
    position();
  }
  document.addEventListener('pointerover', event => {
    if (event.pointerType === 'touch') return;
    if (event.target === tip) clearTimeout(leaveTimer);
    const button = trigger(event);
    if (button) show(button);
  });
  document.addEventListener('pointerout', event => {
    if (event.pointerType === 'touch') return;
    // Give the pointer time to cross the gap and hover over the explanation.
    if (tip && (event.target === tip || event.target === anchor)) leaveTimer = setTimeout(hide, 160);
  });
  document.addEventListener('focusin', event => {
    const button = trigger(event);
    if (button && button.matches(':focus-visible')) show(button);
  });
  document.addEventListener('focusout', event => {
    if (event.target === anchor) hide();
  });
  document.addEventListener('click', event => {
    const button = trigger(event);
    if (button && (button !== anchor || event.pointerType !== 'touch')) show(button);
    else if (event.target !== tip) hide();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && tip) {
      event.preventDefault();
      hide();
    }
  });
  document.addEventListener('change', hide, true);
  document.addEventListener('scroll', () => {
    // Tab can scroll a newly focused label into view.
    if (anchor?.matches(':focus-visible')) position();
    else hide();
  }, true);
  window.addEventListener('resize', hide);
}
setupTooltips();

function toggle(id, callback) {
  const group = $(id);
  const set = key => {
    for (const b of group.children) b.setAttribute('aria-pressed', b.dataset.value === key);
    callback(key);
  };
  for (const b of group.children) b.onclick = () => set(b.dataset.value);
  return set;
}
function options(id, keys) {
  for (const key of keys) $(id).add(new Option(metrics[key][0], key));
}
function watch(ids, draw) {
  for (const id of ids) $(id).onchange = draw;
  draw();
}
function leaders(pair, key) {
  const winners = pair[0].runs.map((a, i) => {
    const b = pair[1].runs[i];
    const diff = (a[key] - b[key]) * (key === 'ops_s' ? 1 : -1);
    return diff === 0 ? -1 : diff > 0 ? 0 : 1;
  });
  const label = winners.map((v, i) => {
    const scores = pair.map(row => value(row.runs[i][key],key)).join(' / ');
    return `Round ${i + 1} · ${names[v] || 'Tie'} · ${scores}`;
  }).join('\n');
  return `<div class="rounds" role="img" aria-label="${label}" title="${label}">` +
    winners.map(v => `<i class="${colors[v] || 'tie'}"></i>`).join('') + '</div>';
}

// Straight segments connect observed loads. No interpolated samples or smoothed peaks.
function plot(id, lines, {max, ticks, labels, active, height, digits, memory = false}) {
  const container = $(id);
  const width = Math.max(240, Math.round(container.getBoundingClientRect().width));
  const tiny = width < 410;
  const left = memory ? 38 : tiny ? 36 : 46, right = width - (memory ? 16 : 27);
  const bottom = height - (memory ? 34 : 46), top = 24;
  const x = i => left + (right - left) * i / (labels.length - 1);
  const y = n => bottom - n / max * (bottom - top);
  const stamp = n => n >= 1000 ? format(n / 1000, 0) + 'k' : format(n, n % 1 ? 2 : 0);
  const text = (a, b, s, attr = '') => `<text x="${a}" y="${b}" ${attr}>${s}</text>`;
  let marks = '';
  for (let i = 0; i <= ticks; i++) {
    const tick = max * i / ticks;
    marks += `<path d="M${left} ${y(tick)}H${right}" class="gridline"/>`;
    marks += text(left - 9, y(tick) + 4, stamp(tick), 'text-anchor="end"');
  }
  labels.forEach((s, i) => {
    if (i === active) {
      marks += `<rect x="${x(i)-23}" y="5" width="46" height="${bottom-3}" rx="4" class="band"/>
        <path class="guide" d="M${x(i)} 6V${bottom}"/>`;
    }
    marks += text(x(i), height - 8, s, `text-anchor="middle" class="${active === i ? 'active' : ''}"`);
  });
  const toX = point => memory ? left + (right - left) * point[0] / 20 : x(point[0]);
  const desc = [];
  for (const [j, line] of lines.entries()) {
    const path = 'M' + line.map(p => toX(p) + ',' + y(p[1])).join(' L');
    const gid = id + '-' + j;
    marks += `<g class="${colors[j]}">
      <defs><linearGradient id="${gid}" x2="0" y2="1">
        <stop stop-color="currentColor" stop-opacity=".18"/><stop offset="1" stop-color="currentColor" stop-opacity=".015"/>
      </linearGradient></defs>
      <path d="${path} V${bottom}H${left}Z" fill="url(#${gid})"/>
      <path d="${path}" stroke="currentColor" fill="none" stroke-width="3" stroke-linejoin="round"/>`;
    line.forEach((p, i) => {
      const px = toX(p), py = y(p[1]), selected = active === i;
      const label = format(p[1], digits);
      desc.push(names[j] + ' · ' + (memory ? format(p[0], 1) + ' s' : labels[i] + ' clients') + ' · ' + label);
      if (memory && i % 5 !== 0) return;
      const r = selected ? 6.5 : 4.7;
      if (selected) marks += `<circle cx="${px}" cy="${py}" r="12" fill="currentColor" opacity=".15"/>`;
      marks += j === 0
        ? `<circle class="point" cx="${px}" cy="${py}" r="${r}"/>`
        : `<rect class="point" x="${px-r}" y="${py-r}" width="${2*r}" height="${2*r}" rx="1.5"/>`;
      if (memory && i !== 0 && i !== line.length - 1) return;
      const lower = p[1] < lines[1-j][i][1];
      const offset = lower ? (tiny ? 18 : 22) : -14;
      const inset = memory ? (i ? -14 : 22) : (i ? 0 : (tiny ? 17 : 21));
      const attr = `class="point-text" text-anchor="middle"`;
      marks += text(px + inset, py + offset, label, attr);
    });
    marks += '</g>';
  }
  container.innerHTML = `<svg role="img" aria-label="${desc.join(', ')}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${marks}</svg>`;
  if (!memory) {
    labels.forEach((load, i) => {
      const target = document.createElement('button');
      target.className = 'plot-target';
      target.style.left = (i ? (x(i - 1) + x(i)) / 2 : 0) + 'px';
      target.style.right = (i < labels.length - 1 ? width - (x(i + 1) + x(i)) / 2 : 0) + 'px';
      target.setAttribute('aria-label', 'Inspect ' + load + ' clients');
      target.setAttribute('aria-pressed', active === i);
      target.tabIndex = -1; // Keyboard controls are in the adjacent client picker.
      target.onclick = () => changeLoad(String(load));
      container.append(target);
    });
  }
}

const loads = [1, 4, 16, 64];
const lookups = loads.map(n => pairFor('lookup', n));
let selected = 16, metric = 'ops_s', trace = 1;
function drawLookup() {
  const idx = loads.indexOf(selected);
  const pair = lookups[idx];
  const lines = [0, 1].map(j => lookups.map((p, i) => [i, p[j][metric]]));
  const bounds = {ops_s: [80000, 4], p95_ms: [5, 5], p99_ms: [10, 5]};
  const [max, ticks] = bounds[metric];
  const throughput = metric === 'ops_s';
  $('lookup-unit').textContent = throughput ? 'Requests / second' : metrics[metric][0] + ' · ms';
  plot('scaling', lines, {
    max, ticks, labels: loads, active: idx, height: innerWidth > 736 ? 268 : 214,
    digits: throughput ? 0 : 2
  });
  $('load-name').textContent = selected === 1 ? '1 client' : selected + ' clients';
  const fields = [metric, throughput ? 'p95_ms' : 'ops_s', 'cpu_us', 'rss_MiB', 'down_B'];
  const row = (key, label) => `<div class="score-row">
    <span>${tips[key] ? term(key, label) : label}</span>${pair.map((v, i) =>
      `<b class="${colors[i]}">${value(v[key], key)}</b>`).join('')}</div>`;
  $('score').innerHTML = `<div class="score-row key-row"><span></span>${legend()}</div>` +
    fields.map(k => row(k, {ops_s:'Requests/s', p95_ms:'p95 · ms', p99_ms:'p99 · ms',
      cpu_us:'CPU · µs/req', rss_MiB:'RSS · MiB', down_B:'Reply · B'}[k])).join('');
}
const changeLoad = toggle('load', n => { selected = Number(n); drawLookup(); });
toggle('lookup-metric', key => { metric = key; drawLookup(); });

// A common zero baseline within each labeled group. A tie gets a hollow marker.
function bars(pair, key, max, order = [0, 1], digits = metrics[key]?.[2] ?? 1) {
  return `<div class="bars">${pair.map((row, i) => {
    const v = Number(row[key]), printed = format(v, digits);
    return `<div class="bar ${colors[order[i]]}" aria-label="${names[order[i]]} ${printed}">
      <span><i style="width:${max ? 100 * v / max : 0}%"></i></span><b>${printed}</b></div>`;
  }).join('')}</div>`;
}
function grouped(container, items, key, digits, withLeaders = false) {
  const max = Math.max(...items.flatMap(([, pair]) => pair.map(v => v[key])));
  $(container).innerHTML = items.map(([label, pair]) =>
    `<div class="group${withLeaders ? ' with-rounds' : ''}"><div>${label}</div>
     ${bars(pair, key, max, [0, 1], digits)}${withLeaders ? leaders(pair, key) : ''}</div>`).join('');
}

options('web-metric', [...common, 'cpu_us', 'rss_MiB', 'up_B', 'down_B']);
watch(['web-load', 'web-metric'], () => {
  const load = $('web-load').value;
  const picker = $('web-metric'), special = load === 'special';
  for (const option of picker.options) option.disabled = special && !common.includes(option.value);
  if (special && !common.includes(picker.value)) picker.value = 'p95_ms';
  const key = picker.value;
  const rows = data.web.filter(([a]) => {
    if (special) return (a.case === 'isolation' && a.group !== 'all') ||
      (a.case === 'paced' && (a.group === 'all' || key !== 'ops_s'));
    if (a.group !== 'all' || ['isolation','paced'].includes(a.case)) return false;
    if (load === 'websocket') return ['heartbeat', 'fanout'].includes(a.case);
    if (load === 'sqlite') return ['read', 'bump'].includes(a.case);
    return load === 'all' || a.clients === Number(load);
  });
  const order = Object.keys(titles);
  rows.sort(([a], [b]) => order.indexOf(a.case) - order.indexOf(b.case) || a.clients - b.clients);
  const items = rows.map(pair => {
    const a = pair[0];
    const extra = {health: 'Health probe', wait: 'Waiters', scheduled: 'From schedule', all: 'From send'};
    const label = special ? titles[a.case] + ' · ' + extra[a.group]
      : titles[a.case] + (isNaN(Number(load)) ? ` <small>× ${a.clients}</small>` : '');
    return [label, pair];
  });
  $('web-unit').textContent = unit(key);
  grouped('web-bars', items, key, undefined, true);
  $('web-caption').textContent = special ? 'Paced target 8,000/s · Mixed paths shown separately'
    : 'In-memory SQLite · Different engines · Broadcasts include all deliveries';
});
grouped('rooms', [1, 16, 64].map(n => [n + (n === 1 ? ' socket' : ' sockets'), pairFor('fanout', n)]), 'p99_ms');
function drawPaced(group) {
  const pair = pairFor('paced', 16, group);
  const keys = ['p50_ms', 'p95_ms', 'p99_ms'];
  const max = Math.max(...pair.map(r => r.p99_ms));
  $('paced').innerHTML = keys.map(k => {
    const [a, b] = pair.map(r => r[k] * 100 / max);
    return `<div class="quantile"><strong>${term(k, k.slice(0,3))}</strong>
      <b class="eagle">${value(pair[0][k],k)}</b>
      <div class="link-line"><i style="left:${Math.min(a,b)}%;width:${Math.abs(a-b)}%"></i>
      <span class="eagle" style="left:${a}%"></span><span class="phx" style="left:${b}%"></span></div>
      <b class="phx">${value(pair[1][k],k)}</b></div>`;
  }).join('');
}
toggle('clock', drawPaced);
drawPaced('scheduled');

function drawMemory() {
  const lines = ['eagle', 'phoenix'].map(name => data.memory.find(r => r.round === trace && r.server === name));
  plot('memory', lines.map(r => r.points), {
    max: 180, ticks: 3, height: 236, labels: ['0', '5 s', '10 s', '15 s', '20 s'], digits: 1, memory: true
  });
  $('closed').innerHTML = '1 s after close · ' + lines.map((r, i) =>
    `<b class="${colors[i]}">${format(r.closed, 1)} MiB</b>`).join(' / ');
}
toggle('trace', n => { trace = Number(n); drawMemory(); });
$('starts').textContent = data.startup[0].starts;
grouped('launch', [['Startup · ms', data.startup]], 'ms', 2);
const periods = [['Baseline','base'], ['Joined','warm'], ['After close','closed']];
grouped('idle', periods.map(([name,key]) => [name,data.startup.map(r => ({m:r[key]}))]), 'm', 2);

watch(['wire-case'], () => {
  const key = $('wire-case').value;
  const pg = data.traffic.filter(row => row.case === key);
  const hasDB = pg.length > 0;
  const pair = hasDB ? ['eagle','phoenix'].map(n => pg.find(r => r.server === n)) : pairFor(key, 16);
  const keys = hasDB ? ['http_up_B', 'http_down_B', 'db_up_B', 'db_down_B'] : ['up_B','down_B'];
  const db = ['Client → app','App → client','App → DB','DB → app'];
  const totals = pair.map(row => keys.reduce((n, k) => n + Number(row[k]), 0));
  const max = Math.max(...totals);
  $('wire-label').textContent = 'Stream bytes / operation · 16 clients' + (hasDB ? ' · Pool 8' : '');
  $('bytes').innerHTML = pair.map((row,i) =>
    `<div class="wire ${colors[i]}"><b>${names[i]}</b><div class="stack">` +
    keys.map((key, j) => `<i class="part${j}" title="${db[j]} · ${format(row[key],1)} B"
      style="width:${100 * row[key] / max}%"></i>`).join('') +
    `</div><b>${format(totals[i],1)} B</b></div>`).join('') +
    '<div class="directions">' + keys.map((key, j) =>
      `<div><span><i class="part${j}"></i>${db[j]}</span>` +
      pair.map((r,i) => `<b class="${colors[i]}">${format(r[key],1)}</b>`).join(' / ') + '</div>').join('') + '</div>';
});

const pgNames = {
  read:'100 / 0', mixed80:'80 / 20', mixed50:'50 / 50', spread:'50 / 50', bump:'0 / 100'
};
options('pg-metric', [...common, 'app_us', 'pg_us', 'rss_MiB', 'up_B', 'down_B']);
watch(['pg-load', 'pg-group', 'pg-metric'], () => {
  const load = $('pg-load').value, key = $('pg-metric').value;
  const request = $('pg-group');
  request.disabled = !common.includes(key);
  if (request.disabled) request.value = 'all';
  const cells = data.pg.filter(([a]) => a.group === request.value &&
    (load === 'repeat' ? a.repeat : !a.repeat && a.clients === Number(load)));
  const pools = [...new Set(cells.map(([a]) => a.pool))].sort((a,b) => a-b);
  const body = Object.keys(pgNames).map(name => {
    const rows = pools.map(pool => cells.find(([a]) => a.case === name && a.pool === pool));
    if (!rows[0]) return '';
    const max = Math.max(...rows.flatMap(pair => pair.map(r => r[key])));
    const title = name === 'spread' ? term('separate', 'Separate rows') : term('shared', 'One row');
    const label = `<div class="mix">${pgNames[name]}<small>${title}</small></div>`;
    return label + rows.map(pair => {
      const diff = (pair[0][key] - pair[1][key]) * (key === 'ops_s' ? 1 : -1);
      const color = diff > 0 ? 'eagle' : diff < 0 ? 'phx' : 'even';
      return `<div class="cell ${color}">${bars(pair,key,max)}${leaders(pair,key)}</div>`;
    }).join('');
  }).join('');
  const matrix = $('matrix');
  matrix.style.setProperty('--pools', pools.length);
  matrix.innerHTML = `<div class="pool">${term('mix', 'Mix')}</div>` +
    pools.map(n => `<div class="pool">${term('pool', 'Pool ' + n)}</div>`).join('') + body;
  $('pg-unit').textContent = unit(key) + ' · Tint marks the better median';
});

const attempts = ['original', 'longer', 'fresh'].map((batch,i) => {
  const samples = data.schedule.filter(row => row.experiment === batch);
  const results = ['eagle','phoenix'].map(name => {
    const runs = samples.map(r => ({p99_ms: Number(r[name + '_p99_ms'])}));
    const sorted = runs.map(r => r.p99_ms).sort((x,y) => x-y);
    return {runs, p99_ms:(sorted[2]+sorted[3])/2};
  });
  return [term(batch, ['First', 'Longer', 'Retest'][i]), results];
});
grouped('repeats', attempts, 'p99_ms', 2, true);
const aligned = data.schedule.filter(s => s.better_ops_s === s.better_db_steal_pct).length;
$('steal').innerHTML = `<b>${aligned}/${data.schedule.length}</b> higher-throughput runs had less ${term('steal','DB CPU steal')}. Cause uncertain.`;
const builds = ['eagle', 'phoenix', 'cap4'];
$('locks').innerHTML = builds.map((server, i) => {
  const {blocked} = data.blocked.find(r => r.server === server);
  const marks = Array.from({length:8}, (_, n) => `<i class="${n < blocked ? 'filled' : ''}"></i>`).join('');
  return `<div class="lock-row ${colors[i]}"><b>${buildName(i)}</b><span>${marks}</span><b>${blocked} / 8</b></div>`;
}).join('');

options('policy-metric', ['p99_ms','p95_ms','p50_ms','ops_s','app_us','pg_us','rss_MiB','lock_pct']);
watch(['policy-load','policy-metric'], () => {
  const [name, count] = $('policy-load').value.split('/');
  const picker = $('policy-metric');
  picker.querySelector('[value="lock_pct"]').disabled = !!count;
  if (count && picker.value === 'lock_pct') picker.value = 'p99_ms';
  const key = picker.value, profile = key === 'lock_pct';
  const mode = count ? 'bookwide' : profile ? 'profile' : 'focus';
  const rows = data.study.filter(r => r.case === name && r.mode === mode && (!count || count === r.clients));
  const order = [0,2,count ? 3 : 1], lines = ['eagle','cap4',count ? 'book4' : 'phoenix'];
  const groups = key.endsWith('_ms') && !['read','bump'].includes(name) ? ['read','bump','all'] : ['all'];
  const max = Math.max(...rows.filter(r => groups.includes(r.group)).map(r => Number(r[key])));
  $('policy-key').innerHTML = legend(order, buildName);
  $('policy-unit').innerHTML = term('pool', 'Pool ' + rows[0].pool) + ' · ' +
    (profile ? '3 profile runs · ' + term(key, metrics[key][1]) + ' · ' + direction(key) : unit(key));
  $('policies').innerHTML = groups.map(g => {
    const chunk = lines.map(s => rows.find(r => r.group === g && r.server === s));
    const label = {read:'Reads', bump:'Updates', all:'All requests'}[g];
    return `<div><h4>${label}</h4>${bars(chunk, key, max, order, key.endsWith('_ms') ? 2 : undefined)}</div>`;
  }).join('');
});

// Each paired-dot plot shares one zero-based axis across its six timed rounds.
const pgUpdates = n => data.pg.find(([r]) => !r.repeat && r.case === 'bump' &&
  r.group === 'all' && r.clients === 16 && r.pool === n);
const strengths = [
  ['5 ms wait','64 clients · 32 Eagle workers', pairFor('wait',64), 'ops_s'],
  ['64 KiB echo','1 client · Round trip', pairFor('echo',1), 'p99_ms'],
  ['One-row updates','16 clients · PostgreSQL pool 4', pgUpdates(4), 'p99_ms']
];
function pairedPlot([title, label, pair, key]) {
  const rate = key === 'ops_s';
  const unit = rate ? 'req/s' : 'ms';
  const fmt = x => format(x, rate ? 0 : 2);
  const ceiling = Math.max(...pair.flatMap(row => row.runs.map(r => r[key])));
  const tick = rate ? 2000 : ceiling > 10 ? 20 : 1;
  const max = Math.ceil(ceiling / tick) * tick;
  let wins = 0;
  const links = pair[0].runs.map((row,i) => {
    const a = row[key], b = pair[1].runs[i][key];
    const x = a * 100 / max, y = b * 100 / max;
    if (rate ? a < b : a > b) wins++;
    const info = `Round ${i+1} · Eagle ${fmt(a)} / Phoenix ${fmt(b)} ${unit}`;
    return `<div role="img" class="link-line" aria-label="${info}" title="${info}">
      <i style="left:${Math.min(x,y)}%;width:${Math.abs(x-y)}%"></i>
      <span class="eagle" style="left:${x}%"></span><span class="phx" style="left:${y}%"></span></div>`;
  }).join('');
  return `<article><h3>${title}</h3><p>${label}</p>
    <div class="win-numbers">${pair.map((v,i) =>
      `<b class="${colors[i]}">${fmt(v[key])}</b>`).join(' <small>vs.</small> ')}</div>
    <div class="hint">${rate ? 'Throughput' : term('p99_ms', 'p99 latency')} · ${unit} · ${direction(key)}</div>
    <div class="link-plot">${links}</div>
    <div class="scale"><span>0</span><span>${format(max/2,max%2?1:0)}</span><span>${format(max)}</span></div>
    <div class="count phx">Phoenix led ${wins}/6 rounds</div></article>`;
}
$('wins').innerHTML = strengths.map(pairedPlot).join('');
grouped('followups', [
  ['Wait · 64 Eagle workers', pairFor('wait',64,'all',data.workers)],
  ['Echo · 16 clients', pairFor('echo',16)],
  ['Updates · pool 8', pgUpdates(8)]
], 'ops_s', 0, true);

$('open-steal').onclick = () => $('steal-chart').showModal();
$('close-steal').onclick = () => $('steal-chart').close();
const dialog = $('data');
const tab = toggle('data-type', page => {
  $('files').hidden = page !== 'files';
  $('tables').hidden = page !== 'tables';
});
$('open-data').onclick = () => { tab('files'); dialog.showModal(); };
$('open-tables').onclick = () => { tab('tables'); dialog.showModal(); };
$('close').onclick = () => dialog.close();
dialog.onclick = event => {
  if (event.target !== dialog) return;
  const rect = dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
};
data.tables.forEach(({group,name}, i) => {
  $('table-list').add(new Option(`${i+1} · ${group} · ${name}`, i));
});
const tableTerms = new Map([
  ['cap1', 'cap1'], ['cap2', 'cap2'], ['cap4', 'cap4'], ['book4', 'book4'],
  ['Four writers per book', 'cap4'], ['Four writers', 'cap4'], ['Pool', 'pool']
]);
watch(['table-list'], () => {
  const wrapper = dialog.querySelector('.scroller');
  const table = document.createElement('table');
  data.tables[$('table-list').value].rows.forEach((cells,index) => {
    const row = table.insertRow();
    for (const text of cells) {
      const cell = document.createElement(index === 0 ? 'th' : 'td');
      if (tableTerms.has(text)) cell.innerHTML = term(tableTerms.get(text), text);
      else cell.textContent = text;
      row.append(cell);
    }
  });
  wrapper.replaceChildren(table);
  wrapper.scrollTo(0,0);
});

function themeLabel() {
  const label = root.dataset.theme === 'iron' ? 'Use Parchment (light)' : 'Use Iron (dark)';
  $('theme').setAttribute('aria-label', label);
  $('theme').title = label;
}
themeLabel();
systemTheme.addEventListener('change', themeLabel);
$('theme').onclick = () => {
  chosen = root.dataset.theme === 'iron' ? 'parchment' : 'iron';
  applyTheme(chosen);
  themeLabel();
  try { localStorage.setItem('eagle-benchmark-theme', chosen); } catch {}
};

const nav = $('chapters'), menu = $('menu');
function toggleMenu(open) {
  menu.setAttribute('aria-expanded', open);
  nav.classList.toggle('open', open);
}
menu.onclick = () => toggleMenu(!nav.classList.contains('open'));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    toggleMenu(false);
    menu.focus();
  }
});
document.addEventListener('click', event => {
  if (!menu.contains(event.target)) toggleMenu(false);
});
function currentChapter() {
  let active = nav.firstElementChild;
  for (const link of nav.children) {
    if ($(link.hash.slice(1)).getBoundingClientRect().top < 125) active = link;
  }
  if (scrollY + innerHeight >= document.documentElement.scrollHeight - 1) active = nav.lastElementChild;
  for (const link of nav.children) {
    if (link === active) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
}
window.addEventListener('scroll', currentChapter, {passive: true});
currentChapter();
const resize = new ResizeObserver(() => { drawLookup(); drawMemory(); });
resize.observe($('scaling'));
resize.observe($('memory'));
