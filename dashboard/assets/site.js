// OpenSalt site runtime. Each chart names the data it needs; the page loads only those data/<id>.json files,
// runs the derived tables, and (re)draws every [data-draw] element on the page.
window.dash = (() => {
  const calcs = {}, draws = {}, needs = {}, store = {};
  let started = false;
  const get = (id) => store[id] || {status: 'loading', data: []};
  const runDraw = (n) => document.querySelectorAll(`[data-draw="${n}"]`).forEach((el) => {
    try { draws[n](el); } catch (e) { console.error('draw', n, e); el.textContent = 'This chart failed to draw. Reload the page to try again.'; }
  });
  const all = () => Object.keys(draws).forEach(runDraw);
  return {
    calc(id, o) { calcs[id] = o; },
    draw(n, ids, f) { needs[n] = ids; draws[n] = f; if (started) runDraw(n); },
    redraw(...names) { names.forEach(runDraw); },
    data: get,
    async start() {
      started = true; all();
      const want = new Set();
      const add = (id) => { if (want.has(id)) return; want.add(id); if (calcs[id]) calcs[id].inputs.forEach(add); };
      Object.keys(draws).filter((n) => document.querySelector(`[data-draw="${n}"]`)).forEach((n) => needs[n].forEach(add));
      await Promise.all([...want].filter((id) => !calcs[id]).map(async (id) => {
        try {
          const r = await fetch(`data/${id}.json`, {cache: 'no-cache'});
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const answer = await r.json();
          store[id] = {status: 'ok', data: answer.rows, meta: answer.meta};
        } catch (e) { console.error('load', id, e); store[id] = {status: 'error', data: [], error: String(e)}; }
      }));
      for (const [id, c] of Object.entries(calcs)) {   // in registration order: inputs are files or earlier calcs
        if (!want.has(id)) continue;
        const ins = c.inputs.map(get);
        store[id] = ins.every((i) => i.status === 'ok') ? {status: 'ok', data: c.fn(...ins.map((i) => i.data))} : {status: 'error', data: []};
      }
      all();
      let w = innerWidth, t;
      addEventListener('resize', () => { if (innerWidth !== w) { w = innerWidth; clearTimeout(t); t = setTimeout(all, 150); } });
    },
  };
})();

// Derived tables.
const geo = (tasks, cost) => Math.exp(d3.mean(tasks, (t) => Math.log(t.reference_cost / cost(t))));
dash.calc('overall', {inputs: ['scoreboard'], fn: (board) => {
  const score = board.find((b) => b.kind === 'ours').score, goal = 35.0, v30 = board.find((b) => b.build.startsWith('V30')).score,
    top = board.find((b) => b.build.startsWith('Top public')).score;
  return [{score, v30, vs_v30: score - v30, top, vs_top: score - top, goal, to_goal: goal - score}];
}});
dash.calc('task_scores', {inputs: ['tasks'], fn: (tasks) => {
  const score = geo(tasks, (t) => t.our_cost);
  return tasks.map((t) => ({task: t.task, ratio: t.reference_cost / t.our_cost, vs_pct: (t.our_cost / t.public_cost - 1) * 100,
    per_pct: score * (Math.cbrt(1 / 0.99) - 1), score}));
}});
dash.calc('mech_counts', {inputs: ['mechanisms'], fn: (m) => ['open', 'done', 'killed'].map((status) => {
  const r = m.filter((x) => x.status === status);
  return {status, count: r.length, max_points: d3.sum(r, (x) => +x.max_points || 0)};
})});

// Palette. Deep ocean for magnitude, sunset for our marks, sand and salt for outlines.
const C = {bg: '#000000', salt: '#EEEAE2', sand: '#D6BF94', mute: '#BCA986', dim: '#5A5244', rule: '#2A251C',
  navy: '#03045E', blue: '#0077B6', sun: '#F7B267', coral: '#F4845F', ember: '#F25C54'};
const OCEAN = ['#03045E', '#023E8A', '#0077B6', '#0096C7', '#00B4D8'];
const RAMP = d3.interpolateRgbBasis(OCEAN);
const SUNSET = d3.interpolateRgbBasis(['#2B1D12', '#7A3B2A', '#F25C54', '#F4845F', '#F7B267']);
// Diverging: deep blue (less than V30), dark sand neutral, sunset (more than V30).
const DIVERGE = d3.interpolateRgbBasis(['#00B4D8', '#0077B6', '#03045E', '#1C1912', '#7A3B2A', '#F25C54', '#F7B267']);
const ink = (c) => { const {r, g, b} = d3.rgb(c); return 0.2126 * r + 0.7152 * g + 0.0722 * b > 150 ? C.bg : C.salt; };
const W = (el) => Math.max(260, Math.floor(el.clientWidth));
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const f0 = d3.format(','), f1 = d3.format(',.1f'), f2 = d3.format(',.2f');
const signed = (v, d) => (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(d);
const TASK_ORDER = ['invsqrt', 'dqi', 'dfthcsos'];
const TASK_SHADE = {invsqrt: '#F25C54', dqi: '#0096C7', dfthcsos: '#C98A3E'};   // validated on black
const TASK_LABEL = {invsqrt: 'invsqrt', dqi: 'dqi', dfthcsos: 'chemistry', any: 'any task'};
const TASK_PAGE = {invsqrt: 'invsqrt.html', dqi: 'dqi.html', dfthcsos: 'chemistry.html'};
const STATUS_LABEL = {open: 'Open', done: 'Done', killed: 'Ruled out'};
const costText = (task, v) => task === 'dqi' ? d3.format('.5~e')(v).replace(/e\+(\d+)/, ' × 10^$1') : f2(v);
const millions = (v) => (v / 1e6).toFixed(2) + 'M';

function ready(el, ...ids) {
  const ds = ids.map((id) => dash.data(id));
  if (ds.some((d) => d.status === 'error')) {
    el.classList.remove('loading');
    el.innerHTML = '<p class="err">This chart\'s data file did not load. Reload the page to try again.</p>';
    return null;
  }
  if (ds.some((d) => d.status !== 'ok')) { el.classList.add('loading'); return null; }
  el.classList.remove('loading');
  el.replaceChildren();
  return ds.map((d) => d.data);
}
function text(el, src, fn) {
  const d = dash.data(src);
  if (d.status === 'ok' && d.data.length) el.textContent = fn(d.data);
}
function measure(svg, strings, size) {
  const t = svg.append('text').attr('x', -9999).style('font-size', size || '12px');
  let w = 0;
  strings.forEach((s) => { t.text(s); w = Math.max(w, t.node().getComputedTextLength()); });
  t.remove();
  return w;
}
function tipFor(el) {
  const tip = document.createElement('div');
  tip.className = 'tip'; tip.style.display = 'none';
  el.appendChild(tip);
  return {
    show(ev, title, ...lines) {
      tip.replaceChildren(document.createTextNode(title));
      lines.filter(Boolean).forEach((l) => { const s = document.createElement('span'); s.textContent = l; tip.appendChild(s); });
      tip.style.display = 'block';
      const b = el.getBoundingClientRect();
      const x = Math.min(ev.clientX - b.left + 14, el.clientWidth - tip.offsetWidth - 2) + el.scrollLeft;
      tip.style.left = Math.max(0, x) + 'px';
      tip.style.top = (ev.clientY - b.top + 14) + 'px';
    },
    hide() { tip.style.display = 'none'; },
  };
}
function svgIn(el, w, h, label) {
  return d3.select(el).append('svg').attr('width', w).attr('height', h).attr('viewBox', `0 0 ${w} ${h}`).attr('role', 'img').attr('aria-label', label);
}
function gradientLegend(svg, x, y, w, scale, lo, hi, fmt, title) {
  const id = 'g' + Math.random().toString(36).slice(2, 8);
  const g = svg.append('defs').append('linearGradient').attr('id', id);
  d3.range(0, 1.01, 0.1).forEach((t) => g.append('stop').attr('offset', t).attr('stop-color', scale(lo + t * (hi - lo))));
  svg.append('rect').attr('x', x).attr('y', y).attr('width', w).attr('height', 8).attr('rx', 4).attr('fill', `url(#${id})`).attr('stroke', C.sand).attr('stroke-width', 1);
  svg.append('text').attr('x', x).attr('y', y + 22).text(fmt(lo));
  svg.append('text').attr('x', x + w).attr('y', y + 22).attr('text-anchor', 'end').text(fmt(hi));
  if (title) svg.append('text').attr('x', x + w / 2).attr('y', y + 22).attr('text-anchor', 'middle').text(title);
}
// Contour along cell edges where the grid crosses T (grid[i][j], i across, j up).
function cellContour(grid, X, Y, cw, ch, T) {
  let p = '';
  const n = grid.length, m = grid[0].length;
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {
    if (grid[i][j] < T) continue;
    if (i === 0 || grid[i - 1][j] < T) p += `M${X(i)},${Y(j)}V${Y(j) + ch}`;
    if (i === n - 1 || grid[i + 1][j] < T) p += `M${X(i) + cw},${Y(j)}V${Y(j) + ch}`;
    if (j === 0 || grid[i][j - 1] < T) p += `M${X(i)},${Y(j) + ch}H${X(i) + cw}`;
    if (j === m - 1 || grid[i][j + 1] < T) p += `M${X(i)},${Y(j)}H${X(i) + cw}`;
  }
  return p;
}
// The numbers behind a chart, as a table in a disclosure under it.
function numbers(el, head, rows, numeric) {
  const d = document.createElement('details'); d.className = 'numbers';
  const s = document.createElement('summary'); s.textContent = 'Show the numbers';
  const t = document.createElement('table');
  const tr = t.createTHead().insertRow();
  head.forEach((h, i) => { const th = document.createElement('th'); th.textContent = h; if (numeric && numeric[i]) th.className = 'n'; tr.appendChild(th); });
  const tb = t.createTBody();
  rows.forEach((r) => { const row = tb.insertRow(); r.forEach((v, i) => { const c = row.insertCell(); c.textContent = v; if (numeric && numeric[i]) c.className = 'n'; }); });
  const wrap = document.createElement('div'); wrap.className = 'scrollx'; wrap.appendChild(t);
  d.append(s, wrap);
  el.appendChild(d);
}
// Site navigation: a rule under the bar once the page scrolls; on the overview the small mark shows once the big one leaves.
(() => {
  const nav = document.querySelector('.nav'); if (!nav) return;
  const onScroll = () => nav.classList.toggle('scrolled', scrollY > 4);
  addEventListener('scroll', onScroll, {passive: true}); onScroll();
  // On a narrow screen the links scroll sideways: centre the current page and fade the side that has more.
  const ul = nav.querySelector('ul'), cur = ul && ul.querySelector('[aria-current="page"]');
  if (ul) {
    const more = () => {
      const max = ul.scrollWidth - ul.clientWidth, l = ul.scrollLeft > 2, r = ul.scrollLeft < max - 2;
      ul.dataset.more = max <= 2 ? '' : (l ? 'l' : '') + (r ? 'r' : '');
    };
    const centre = () => {
      if (!cur || ul.scrollWidth <= ul.clientWidth) return;
      const a = cur.getBoundingClientRect(), u = ul.getBoundingClientRect();
      ul.scrollLeft += a.left + a.width / 2 - (u.left + u.width / 2);
    };
    ul.addEventListener('scroll', more, {passive: true}); addEventListener('resize', more);
    centre(); more();
    if (document.fonts) document.fonts.ready.then(() => { centre(); more(); });
  }
  const mark = document.querySelector('.wordmark');
  if (mark && 'IntersectionObserver' in window) {
    new IntersectionObserver(([e]) => nav.classList.toggle('past', !e.isIntersecting), {rootMargin: '-54px 0px 0px 0px'}).observe(mark);
  }
})();
