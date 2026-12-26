// OpenSalt charts. dash.draw(name, data ids, fn) fills every [data-draw=name] element on a page.

// ---------- Reused from the original dashboard, unchanged apart from the data each one names ----------
// Headline numbers.
dash.draw('score', ['overall'], (el) => text(el, 'overall', (d) => d[0].score.toFixed(3)));
dash.draw('gap', ['overall'], (el) => text(el, 'overall', (d) => signed(d[0].vs_top, Math.abs(d[0].vs_top) < 0.1 ? 5 : 3)));
dash.draw('togo', ['overall'], (el) => text(el, 'overall', (d) => d[0].to_goal.toFixed(2)));
dash.draw('open', ['mech_counts'], (el) => text(el, 'mech_counts', (d) => {
  const o = d.find((r) => r.status === 'open'); return `${o.count}, up to ${o.max_points.toFixed(2)} pts`;
}));
dash.draw('killed', ['mech_counts'], (el) => text(el, 'mech_counts', (d) => String(d.find((r) => r.status === 'killed').count)));

// Signature strip: V30 as a density band, with the rotation block bracketed.
dash.draw('strip', ['inv_strip', 'inv_strip_marks'], (el) => {
  const r = ready(el, 'inv_strip', 'inv_strip_marks'); if (!r) return;
  const [rows, marks] = r, w = W(el), h = w < 640 ? 54 : 78, total = d3.max(rows, (d) => d.b);
  const x = d3.scaleLinear().domain([0, total]).range([0, w]);
  const c = d3.scaleSequential(RAMP).domain([0, d3.max(rows, (d) => d.toffolis)]);
  const svg = svgIn(el, w, h + 40, `Density strip of the V30 invsqrt circuit, ${f0(total)} ops in ${rows.length} stretches`);
  const tip = tipFor(el);
  const wipe = !reduced && !el.dataset.played; el.dataset.played = '1';
  const clip = svg.append('defs').append('clipPath').attr('id', 'clip-strip').append('rect').attr('width', wipe ? 0 : w).attr('height', h + 1);
  const g = svg.append('g').attr('clip-path', 'url(#clip-strip)');
  rows.forEach((d) => g.append('rect').attr('x', x(d.a)).attr('y', 0).attr('width', Math.max(1, x(d.b) - x(d.a)) + 0.6).attr('height', h).attr('fill', c(d.toffolis)));
  svg.append('rect').attr('x', 0.5).attr('y', 0.5).attr('width', w - 1).attr('height', h - 1).attr('rx', 10).attr('fill', 'none').attr('stroke', C.sand);
  if (wipe) clip.transition().duration(1400).ease(d3.easeCubicOut).attr('width', w);
  marks.forEach((m) => {
    const a = x(m.a), b = x(m.b), y = h + 8;
    svg.append('path').attr('d', `M${a},${y - 4}V${y}H${b}V${y - 4}`).attr('fill', 'none').attr('stroke', C.salt).attr('stroke-width', 1.5);
    svg.append('text').attr('class', 'w').attr('x', (a + b) / 2).attr('y', y + 18).attr('text-anchor', 'middle').text(m.label);
  });
  svg.append('text').attr('x', 2).attr('y', h + 26).text('op 0');
  svg.append('text').attr('x', w - 2).attr('y', h + 26).attr('text-anchor', 'end').text(`op ${f0(total)}`);
  rows.forEach((d) => {
    svg.append('rect').attr('x', x(d.a)).attr('y', 0).attr('width', Math.max(1, x(d.b) - x(d.a))).attr('height', h).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, `ops ${f0(d.a)} to ${f0(d.b)}`, `${f2(d.toffolis)} Toffolis per shot`, d.small_x ? `${f2(d.small_x)} of them serve only x ≤ 4,095` : null))
      .on('mouseleave', () => tip.hide());
  });
});

// Score track with staggered labels; the 22 Dec projection is a hollow mark.
dash.draw('track', ['scoreboard', 'overall'], (el) => {
  const r = ready(el, 'scoreboard', 'overall'); if (!r) return;
  const [rows, [o]] = r, w = W(el), line = 64, lo = 33.5, hi = 37.5;
  const x = d3.scaleLinear().domain([lo, hi]).range([14, w - 14]);
  const items = rows.map((d) => ({...d, x: x(d.score), label: `${d.build} ${d.score.toFixed(3)}`})).sort((a, b) => a.x - b.x);
  const svg0 = svgIn(el, w, 10, '');
  items.forEach((d) => { d.tw = measure(svg0, [d.label]); });
  svg0.remove();
  const ends = [];
  items.filter((d) => d.kind !== 'ours').forEach((d) => {
    let lx = Math.min(Math.max(d.x - d.tw / 2, 0), w - d.tw), lvl = 0;
    while (ends[lvl] != null && ends[lvl] > lx - 12) lvl++;
    ends[lvl] = lx + d.tw; d.lx = lx; d.lvl = lvl;
  });
  const h = line + 44 + ends.length * 20;
  const svg = svgIn(el, w, h, 'Score track: ' + rows.map((d) => `${d.build} ${d.score}`).join(', ') + `; goal ${o.goal}`);
  const tip = tipFor(el);
  svg.append('line').attr('x1', x(lo)).attr('x2', x(hi)).attr('y1', line).attr('y2', line).attr('stroke', C.sand);
  d3.range(lo, hi + 0.01, 0.5).forEach((t) => {
    const major = Number.isInteger(t);
    svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', line - (major ? 6 : 3)).attr('y2', line).attr('stroke', C.sand);
    if (major) svg.append('text').attr('x', x(t)).attr('y', line - 12).attr('text-anchor', 'middle').text(t);
  });
  svg.append('line').attr('x1', x(o.goal)).attr('x2', x(o.goal)).attr('y1', 6).attr('y2', h - 6).attr('stroke', C.salt).attr('stroke-dasharray', '2 4');
  svg.append('text').attr('class', 'w').attr('x', x(o.goal) + 8).attr('y', 14).text(`Goal ${o.goal.toFixed(1)}`);
  const ours = items.find((d) => d.kind === 'ours'), past = items.find((d) => d.kind === 'history');
  if (past) svg.append('rect').attr('x', past.x).attr('y', line - 3).attr('width', ours.x - past.x).attr('height', 6).attr('rx', 3).attr('fill', C.sun)
    .attr('data-m', 'trail').attr('data-from', past.score).attr('data-to', ours.score);
  items.forEach((d) => {
    if (d.kind !== 'ours') {
      const ly = line + 30 + d.lvl * 20;
      svg.append('line').attr('x1', d.x).attr('x2', d.x).attr('y1', line + 8).attr('y2', ly - 12).attr('stroke', C.dim);
      svg.append('text').attr('x', d.lx).attr('y', ly).text(d.label);
    }
  });
  items.forEach((d) => {
    const isOurs = d.kind === 'ours', isPast = d.kind === 'history';
    svg.append('circle').attr('cx', d.x).attr('cy', line).attr('r', isOurs ? 9 : 6)
      .attr('fill', isOurs ? C.sun : C.bg).attr('stroke', isPast ? C.sun : C.salt).attr('stroke-width', isOurs ? 2.5 : 1.5)
      .attr('data-m', isOurs ? 'ours' : null).attr('data-dx', isOurs && past ? past.x - ours.x : null);
    svg.append('circle').attr('cx', d.x).attr('cy', line).attr('r', 16).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, `${d.build}: ${d.score.toFixed(5)}`, `${signed(d.score - o.goal, 3)} against the goal`))
      .on('mouseleave', () => tip.hide());
  });
  svg.append('text').attr('class', 'w').attr('data-m', 'after').attr('x', Math.max(0, ours.x - 6)).attr('y', line + 30 + ends.length * 20).style('font-weight', 500)
    .text(`OpenSalt ${ours.score.toFixed(3)}`);
});

// Lineage heatmap: builds (rows) by input class (columns), shaded by the difference from V30.
dash.draw('lineage', ['inv_lineage'], (el) => {
  const r = ready(el, 'inv_lineage'); if (!r) return;
  const rows = r[0], v30 = rows.find((d) => d.step === 'V30');
  const cols = [['x_small', 'x ≤ 4,095 only'], ['lt1', 'under 1%'], ['lt10', '1 to 10%'], ['lt50', '10 to 50%'], ['ge50', 'over 50%'], ['toffolis', 'All']];
  el.classList.toggle('scrollx', W(el) < 640);
  const w = Math.max(W(el), 640), ml = Math.min(150, w * 0.28), top = 40, ch = 62, cw = (w - ml) / cols.length;
  const diffs = rows.flatMap((d) => cols.slice(0, -1).map(([k]) => d[k] - v30[k]));
  const lim = d3.max(diffs, Math.abs);
  const c = (v) => DIVERGE(0.5 + Math.max(-1, Math.min(1, v / lim)) / 2);
  const svg = svgIn(el, w, top + rows.length * ch + 60, 'Heatmap of Toffolis per shot by build and input class, shaded by difference from V30');
  const tip = tipFor(el);
  svg.append('text').attr('x', ml).attr('y', 12).text('share of inputs a gate acts on →');
  cols.forEach(([, label], j) => svg.append('text').attr('class', 'w').attr('x', ml + j * cw + cw / 2).attr('y', top - 8).attr('text-anchor', 'middle').style('font-size', cw < 80 ? '11px' : '12px').text(label));
  rows.forEach((d, i) => {
    const y0 = top + i * ch;
    svg.append('text').attr('class', 'w').attr('x', 0).attr('y', y0 + ch / 2 - 4).style('font-weight', d === v30 ? 600 : 400).text(d.step);
    svg.append('text').attr('x', 0).attr('y', y0 + ch / 2 + 12).style('font-size', '11px').text(`${f0(Math.round(d.cost))} cost`);
    cols.forEach(([k, label], j) => {
      const diff = d[k] - v30[k], isTotal = k === 'toffolis';
      const fill = isTotal ? C.bg : c(diff), col = isTotal ? C.salt : ink(fill);
      const x0 = ml + j * cw + 2, bw = cw - 4, bh = ch - 4;
      svg.append('rect').attr('x', x0).attr('y', y0 + 2).attr('width', bw).attr('height', bh).attr('rx', 8).attr('fill', fill)
        .attr('stroke', isTotal ? C.salt : d === v30 ? C.sand : C.bg).attr('stroke-width', isTotal ? 1 : d === v30 ? 1.5 : 1)
        .on('mousemove', (ev) => tip.show(ev, `${d.step}, ${label}`, `${f1(d[k])} Toffolis per shot`, d === v30 ? 'the reference row' : `${signed(diff, 1)} against V30`))
        .on('mouseleave', () => tip.hide());
      svg.append('text').attr('x', x0 + 10).attr('y', y0 + 24).style('fill', col).style('font-size', bw < 70 ? '13px' : '16px').style('pointer-events', 'none').text(f1(d[k]));
      if (d !== v30 && bw > 56) svg.append('text').attr('x', x0 + 10).attr('y', y0 + 42).style('fill', col).style('opacity', 0.85).style('font-size', '11px').style('pointer-events', 'none').text(signed(diff, 1));
    });
  });
  const gy = top + rows.length * ch + 22, gw = Math.min(280, w - ml);
  gradientLegend(svg, ml, gy, gw, (v) => c(v), -lim, lim, (v) => signed(v, 0), 'Toffolis per shot against V30');
});

// The V30 line as a dot plot: each step's cost, joined to the step before (no zero baseline, so no bars).
dash.draw('steps', ['inv_steps'], (el) => {
  const r = ready(el, 'inv_steps'); if (!r) return;
  const rows = r[0], w = W(el), rowH = 62, top = 8;
  const x = d3.scaleLinear().domain([d3.min(rows, (d) => d.cost) - 60, d3.max(rows, (d) => d.cost) + 60]).nice().range([10, w - 10]);
  const H = top + rows.length * rowH + 30;
  const svg = svgIn(el, w, H, 'Dot plot of invsqrt cost from R24 to V30: ' + rows.map((d) => `${d.step} ${d.cost}`).join(', '));
  const tip = tipFor(el);
  x.ticks(4).forEach((t) => {
    svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', top).attr('y2', top + rows.length * rowH).attr('stroke', C.rule);
    svg.append('text').attr('x', x(t)).attr('y', H - 8).attr('text-anchor', 'middle').text(f0(t));
  });
  rows.forEach((d, i) => {
    const y = top + i * rowH + 40, prev = rows[i - 1], last = i === rows.length - 1;
    svg.append('text').attr('class', 'w').attr('x', 0).attr('y', y - 22).style('font-weight', last ? 600 : 400).text(d.step);
    if (prev) {
      svg.append('line').attr('x1', x(prev.cost)).attr('x2', x(d.cost)).attr('y1', y - rowH).attr('y2', y).attr('stroke', C.sand).attr('stroke-dasharray', '3 3');
    }
    svg.append('circle').attr('cx', x(d.cost)).attr('cy', y).attr('r', last ? 8 : 6).attr('fill', last ? C.coral : OCEAN[2]).attr('stroke', C.salt).attr('stroke-width', 1.5);
    const lab = prev ? `${f0(Math.round(d.cost))}  ${signed(d.cost - prev.cost, 0)}` : f0(Math.round(d.cost));
    const lw = measure(svg, [lab]), right = x(d.cost) + 14 + lw < w;
    svg.append('text').attr('class', last ? 'w' : null).attr('x', right ? x(d.cost) + 14 : x(d.cost) - 14).attr('y', y).attr('dy', '0.35em')
      .attr('text-anchor', right ? 'start' : 'end').text(lab);
    svg.append('rect').attr('x', 0).attr('y', y - rowH + 18).attr('width', w).attr('height', rowH).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, `${d.step}: ${f2(d.cost)}`, d.why, prev ? `${signed((d.cost / prev.cost - 1) * 100, 2)}% on the step before` : null))
      .on('mouseleave', () => tip.hide());
  });
});

// Treemap of V30's small-input Toffolis by block.
dash.draw('treemap', ['inv_smallx'], (el) => {
  const r = ready(el, 'inv_smallx'); if (!r) return;
  const rows = r[0], w = W(el), h = w < 520 ? 280 : 320;
  const lg = d3.scaleLog().domain([3, 4095]).range([1, 0]);   // fewer inputs served = brighter sunset
  const fillOf = (d) => SUNSET(0.12 + 0.88 * lg(Math.max(3, d.max_inputs)));
  const root = d3.treemap().size([w, h]).paddingInner(3).round(true)(d3.hierarchy({children: rows}).sum((d) => d.toffolis || 0).sort((a, b) => b.value - a.value));
  const svg = svgIn(el, w, h + 40, 'Treemap of V30 small-input Toffolis per shot by block: ' + rows.map((d) => `${d.block} ${d.toffolis}`).join(', '));
  const tip = tipFor(el);
  root.leaves().forEach((n) => {
    const d = n.data, bw = n.x1 - n.x0, bh = n.y1 - n.y0, fill = fillOf(d), col = ink(fill);
    svg.append('rect').attr('x', n.x0 + 0.5).attr('y', n.y0 + 0.5).attr('width', bw - 1).attr('height', bh - 1).attr('rx', 6).attr('fill', fill).attr('stroke', C.sand)
      .on('mousemove', (ev) => tip.show(ev, d.block, `${f2(d.toffolis)} Toffolis per shot`, `acts on at most ${f0(d.max_inputs)} inputs`, `ops ${d.ops}`))
      .on('mouseleave', () => tip.hide());
    const nameFits = measure(svg, [d.block], '12.5px') + 18 < bw && bh > 44;
    if (nameFits) svg.append('text').attr('x', n.x0 + 9).attr('y', n.y0 + 19).style('fill', col).style('font-size', '12.5px').style('font-weight', 500).style('pointer-events', 'none').text(d.block);
    if (bw > 34 && bh > 22) svg.append('text').attr('x', n.x0 + 9).attr('y', nameFits ? n.y0 + 36 : n.y0 + bh / 2 + 4).style('fill', col).style('pointer-events', 'none').text(f1(d.toffolis));
  });
  gradientLegend(svg, 0, h + 14, Math.min(260, w), (v) => SUNSET(v), 0.12, 1, (v) => v < 0.5 ? '4,095 inputs' : '3 inputs', 'serves at most');
});

// What-it-takes heatmap.
dash.draw('sens', ['tasks'], (el) => {
  const r = ready(el, 'tasks'); if (!r) return;
  const [tasks] = r, steps = d3.range(0, 8.0001, 0.5), n = steps.length;
  const score = (a, b) => geo(tasks, (t) => t.our_cost * (t.task === 'invsqrt' ? 1 - a / 100 : t.task === 'dqi' ? 1 - b / 100 : 1));
  const grid = steps.map((a) => steps.map((b) => score(a, b)));
  const w = W(el), ml = 46, mr = 6, mt = 6;
  const cw = (w - ml - mr) / n, ch = Math.max(12, Math.min(20, cw * 0.72)), gh = ch * n, h = mt + gh + 96;
  const lo = grid[0][0], hi = grid[n - 1][n - 1];
  const c = d3.scaleSequential(RAMP).domain([lo, hi]);
  const svg = svgIn(el, w, h, 'Heatmap of projected score by percent cut on invsqrt (x) and dqi (y)');
  const tip = tipFor(el);
  const X = (i) => ml + i * cw, Y = (j) => mt + gh - (j + 1) * ch;
  steps.forEach((a, i) => steps.forEach((b, j) => {
    const v = grid[i][j];
    svg.append('rect').attr('x', X(i) + 0.5).attr('y', Y(j) + 0.5).attr('width', cw - 1).attr('height', ch - 1).attr('rx', 2).attr('fill', c(v))
      .on('mousemove', (ev) => tip.show(ev, `Score ${v.toFixed(3)}`, `invsqrt ${a}% cheaper, dqi ${b}% cheaper`, v >= 35 ? 'Reaches the goal' : `${(35 - v).toFixed(2)} short of the goal`))
      .on('mouseleave', () => tip.hide());
  }));
  [[34.5, '4 3', 1.5], [35, null, 2.5]].forEach(([T, dash_, sw]) => {
    let p = '';
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      if (grid[i][j] < T) continue;
      if (i > 0 && grid[i - 1][j] < T) p += `M${X(i)},${Y(j)}V${Y(j) + ch}`;
      if (j > 0 && grid[i][j - 1] < T) p += `M${X(i)},${Y(j) + ch}H${X(i) + cw}`;
    }
    svg.append('path').attr('d', p).attr('fill', 'none').attr('stroke', C.salt).attr('stroke-width', sw).attr('stroke-linecap', 'round').attr('stroke-dasharray', dash_);
  });
  steps.forEach((s, i) => { if (s % 2 === 0) svg.append('text').attr('x', X(i) + cw / 2).attr('y', mt + gh + 16).attr('text-anchor', 'middle').text(s + '%'); });
  steps.forEach((s, j) => { if (s % 2 === 0) svg.append('text').attr('x', ml - 8).attr('y', Y(j) + ch / 2).attr('dy', '0.35em').attr('text-anchor', 'end').text(s + '%'); });
  svg.append('text').attr('class', 'w').attr('x', ml).attr('y', mt + gh + 36).text('invsqrt cheaper by →');
  svg.append('text').attr('class', 'w').attr('transform', `translate(10,${mt + gh / 2}) rotate(-90)`).attr('text-anchor', 'middle').text('dqi cheaper by →');
  gradientLegend(svg, ml, mt + gh + 56, Math.min(260, w - ml - mr), c, lo, hi, (v) => v.toFixed(2), 'score');
});

// λ_eff bullet.
dash.draw('lambda', ['chem_lambda'], (el) => {
  const r = ready(el, 'chem_lambda'); if (!r) return;
  const rows = r[0], get = (l) => rows.find((d) => d.label === l).lambda_eff;
  const ours = get('OpenSalt'), floor = get('Floor');
  const w = W(el), y = 34;
  const svg = svgIn(el, w, 70, `lambda_eff: ours ${ours}, floor ${floor}`);
  const tip = tipFor(el);
  const x = d3.scaleLinear().domain([46.78, 46.875]).range([8, w - 8]);
  svg.append('text').attr('class', 'w').attr('x', 0).attr('y', 12).style('font-weight', 500).text('λ_eff against its floor');
  svg.append('text').attr('x', w).attr('y', 12).attr('text-anchor', 'end').text(`${((ours / floor - 1) * 100).toFixed(3)}% above the floor`);
  svg.append('rect').attr('x', x(floor)).attr('y', y - 5).attr('width', x(ours) - x(floor)).attr('height', 10).attr('rx', 5).attr('fill', C.sun);
  svg.append('line').attr('x1', x(46.78)).attr('x2', x(46.875)).attr('y1', y).attr('y2', y).attr('stroke', C.dim);
  svg.append('line').attr('x1', x(floor)).attr('x2', x(floor)).attr('y1', y - 12).attr('y2', y + 12).attr('stroke', C.salt).attr('stroke-width', 2);
  svg.append('text').attr('x', x(floor)).attr('y', y + 28).attr('text-anchor', 'middle').text(`floor ${floor.toFixed(2)}`);
  svg.append('circle').attr('cx', x(ours)).attr('cy', y).attr('r', 7).attr('fill', C.sun).attr('stroke', C.salt).attr('stroke-width', 1.5)
    .on('mousemove', (ev) => tip.show(ev, `ours λ_eff ${ours.toFixed(5)}`, 'the same as the best public set')).on('mouseleave', () => tip.hide());
  svg.append('text').attr('class', 'w').attr('x', x(ours) - 4).attr('y', y + 28).attr('text-anchor', 'end').text(`ours ${ours.toFixed(4)}`);
});

dash.draw('ideamap', ['mechanisms'], (el) => {
  const r = ready(el, 'mechanisms'); if (!r) return;
  const m = r[0], w = W(el), ml = 76, top = 26, cw = (w - ml) / STATUS.length, ch = 66;
  const cells = IDEA_TASKS.flatMap((t) => STATUS.map(([s]) => {
    const ms = m.filter((x) => x.task === t && x.status === s);
    return {task: t, status: s, count: ms.length, pts: d3.sum(ms, (x) => +x.max_points || 0)};
  }));
  const c = d3.scaleSequential(RAMP).domain([0, d3.max(cells, (d) => d.count)]);
  const svg = svgIn(el, w, top + IDEA_TASKS.length * ch + 4, 'Heatmap of idea counts by task and status');
  const tip = tipFor(el);
  STATUS.forEach(([, label], j) => svg.append('text').attr('x', ml + j * cw + cw / 2).attr('y', 14).attr('text-anchor', 'middle').text(label));
  IDEA_TASKS.forEach((t, i) => svg.append('text').attr('class', 'w').attr('x', 0).attr('y', top + i * ch + ch / 2).attr('dy', '0.35em').text(TASK_LABEL[t]));
  cells.forEach((d) => {
    const i = IDEA_TASKS.indexOf(d.task), j = STATUS.findIndex(([s]) => s === d.status);
    const x0 = ml + j * cw + 2, y0 = top + i * ch + 2, bw = cw - 4, bh = ch - 4;
    const fill = d.count ? c(d.count) : C.bg, col = d.count ? ink(fill) : C.dim;
    const sel = ideaFilter.task === d.task && ideaFilter.status === d.status;
    const g = svg.append('g').style('cursor', d.count ? 'pointer' : 'default').attr('tabindex', d.count ? 0 : null).attr('role', d.count ? 'button' : null)
      .attr('aria-label', `${d.count} ${TASK_LABEL[d.task]} ideas ${STATUS_LABEL[d.status].toLowerCase()}`);
    g.append('rect').attr('x', x0).attr('y', y0).attr('width', bw).attr('height', bh).attr('rx', 8).attr('fill', fill)
      .attr('stroke', sel ? C.salt : d.count ? C.bg : C.rule).attr('stroke-width', sel ? 2.5 : 1);
    g.append('text').attr('x', x0 + 12).attr('y', y0 + 28).style('fill', col).style('font-size', '22px').style('font-weight', 400).text(d.count);
    if (d.count && bw > 74) g.append('text').attr('x', x0 + 12).attr('y', y0 + 48).style('fill', col).text(`≤ ${d.pts.toFixed(2)} pts`);
    if (d.count) {
      g.on('click', () => cellFilter(d.task, d.status)).on('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); cellFilter(d.task, d.status); } })
        .on('mousemove', (ev) => tip.show(ev, `${d.count} ${TASK_LABEL[d.task]} ideas, ${STATUS[j][1].toLowerCase()}`, `up to ${d.pts.toFixed(3)} points together`, 'Click to filter the list'))
        .on('mouseleave', () => tip.hide());
    }
  });
});


// ===================================================================
// New charts for the site pages.
// ===================================================================
const sup = (s) => String(s).replace(/\d/g, (c) => '⁰¹²³⁴⁵⁶⁷⁸⁹'[c]);
const costFmt = (task, v) => task === 'dqi' ? d3.format('.5~e')(v).replace(/e\+(\d+)/, (m, p) => ' × 10' + sup(p)) : f2(v);
const TASK_WHAT = {invsqrt: 'Applies the phase 1/√x to every input x', dqi: 'A syndrome decoder for decoded quantum interferometry',
  dfthcsos: 'A chemistry block encoding, scored on λ, T and qubits'};
const TASK_SRC = {invsqrt: ['V30', 'by lijiancheng123'], dqi: ['e00da566', 'variant 1, by Vladislav Lavrentev'],
  dfthcsos: ['V2 loaders', 'refit by goodpjw2008']};
const vsTop = (s) => Math.abs(s.vs_pct) < 1e-6 ? 'the same cost as the top public' : `${signed(s.vs_pct, 3)}% against the top public`;
const fitText = (svg, s, max, size) => {   // shorten a label to fit max px, keeping the full text for the tooltip
  if (measure(svg, [s], size) <= max) return s;
  let t = s;
  while (t.length > 4 && measure(svg, [t + '…'], size) > max) t = t.slice(0, -1);
  return t.trimEnd() + '…';
};

// A circuit drawn as a band, shaded by Toffolis per shot in each stretch of ops, with brackets for named parts.
function densityStrip(el, rows, marks, o) {
  const w = W(el), h = o.height(w), lo = d3.min(rows, (d) => d.a), hi = d3.max(rows, (d) => d.b);
  const x = d3.scaleLinear().domain([lo, hi]).range([0, w]);
  const top = d3.max(rows, (d) => d.toffolis), c = d3.scaleSequential(RAMP).domain([0, top]);
  const legend = w >= 520, H = h + (legend ? 70 : 52);
  const svg = svgIn(el, w, H, o.label);
  const tip = tipFor(el);
  const wipe = !reduced && !el.dataset.played; el.dataset.played = '1';
  const clip = svg.append('defs').append('clipPath').attr('id', o.id).append('rect').attr('width', wipe ? 0 : w).attr('height', h + 1);
  const g = svg.append('g').attr('clip-path', `url(#${o.id})`);
  rows.forEach((d) => g.append('rect').attr('x', x(d.a)).attr('y', 0).attr('width', Math.max(1, x(d.b) - x(d.a)) + 0.6).attr('height', h).attr('fill', c(d.toffolis)));
  svg.append('rect').attr('x', 0.5).attr('y', 0.5).attr('width', w - 1).attr('height', h - 1).attr('rx', 10).attr('fill', 'none').attr('stroke', C.sand);
  if (wipe) clip.transition().duration(1400).ease(d3.easeCubicOut).attr('width', w);
  marks.forEach((m) => {
    const a = x(Math.max(lo, m.a)) + 1, b = x(Math.min(hi, m.b)) - 1, y = h + 8;
    svg.append('path').attr('d', `M${a},${y - 4}V${y}H${b}V${y - 4}`).attr('fill', 'none').attr('stroke', C.salt).attr('stroke-width', 1.5);
    const full = o.markText ? o.markText(m) : m.label, room = o.free ? Infinity : b - a;   // a lone bracket may overhang
    const t = measure(svg, [full]) + 8 < room ? full : measure(svg, [m.label]) + 8 < room ? m.label : '';
    if (t) svg.append('text').attr('class', 'w').attr('x', (a + b) / 2).attr('y', y + 18).attr('text-anchor', 'middle').text(t);
  });
  svg.append('text').attr('x', 2).attr('y', h + 46).text(o.unit(lo));
  svg.append('text').attr('x', w - 2).attr('y', h + 46).attr('text-anchor', 'end').text(o.unit(hi));
  if (legend) gradientLegend(svg, w / 2 - 110, h + 38, 220, c, 0, top, (v) => f0(Math.round(v)), 'Toffolis per shot');
  rows.forEach((d) => {
    svg.append('rect').attr('x', x(d.a)).attr('y', 0).attr('width', Math.max(1, x(d.b) - x(d.a))).attr('height', h).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, ...o.tip(d))).on('mouseleave', () => tip.hide());
  });
}

// ---------- Overview ----------
dash.draw('ratios', ['tasks', 'task_scores'], (el) => {
  const r = ready(el, 'tasks', 'task_scores'); if (!r) return;
  const [tasks, scores] = r, score = scores[0].score, rows = [...scores].sort((a, b) => b.ratio - a.ratio);
  const w = W(el), ml = w < 520 ? 84 : 112, mr = 74, top = 30, rowH = 50, ph = rows.length * rowH, h = top + ph + 46;
  const x = d3.scaleLog().domain([8, 128]).range([ml, w - mr]);
  const svg = svgIn(el, w, h, `Each task's reference cost over our cost on a log scale: ${rows.map((d) => `${TASK_LABEL[d.task]} ${d.ratio.toFixed(2)}`).join(', ')}; the score is ${score.toFixed(3)}`);
  const tip = tipFor(el);
  [10, 20, 50, 100].forEach((t) => {
    svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', top).attr('y2', top + ph).attr('stroke', C.rule);
    svg.append('text').attr('x', x(t)).attr('y', top + ph + 20).attr('text-anchor', 'middle').text(`${t}×`);
  });
  svg.append('text').attr('x', ml).attr('y', top + ph + 40).text('reference cost over our cost, log scale →');
  svg.append('line').attr('x1', x(score)).attr('x2', x(score)).attr('y1', top - 6).attr('y2', top + ph).attr('stroke', C.sun).attr('stroke-width', 2);
  svg.append('text').attr('class', 'w').attr('x', x(score)).attr('y', top - 14).attr('text-anchor', 'middle').style('font-weight', 500).text(`score ${score.toFixed(3)}`);
  rows.forEach((d, i) => {
    const y = top + i * rowH + rowH / 2, cx = x(d.ratio), right = d.ratio >= score, t = tasks.find((k) => k.task === d.task);
    svg.append('text').attr('class', 'w').attr('x', 0).attr('y', y).attr('dy', '0.35em').text(TASK_LABEL[d.task]);
    svg.append('line').attr('x1', x(score)).attr('x2', cx).attr('y1', y).attr('y2', y).attr('stroke', TASK_SHADE[d.task]).attr('stroke-width', 2)
      .attr('data-m', 'stem').attr('data-origin', right ? 'left' : 'right');
    svg.append('circle').attr('cx', cx).attr('cy', y).attr('r', 7).attr('fill', TASK_SHADE[d.task]).attr('stroke', C.bg).attr('stroke-width', 2)
      .attr('data-m', 'dot').attr('data-dx', x(score) - cx);
    svg.append('text').attr('class', 'w').attr('data-m', 'after').attr('x', right ? cx + 14 : cx - 14).attr('y', y).attr('dy', '0.35em').attr('text-anchor', right ? 'start' : 'end').text(`${d.ratio.toFixed(2)}×`);
    svg.append('rect').attr('x', 0).attr('y', y - rowH / 2).attr('width', w).attr('height', rowH).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, `${TASK_LABEL[d.task]}: ${d.ratio.toFixed(3)}× cheaper than its reference`,
        `our cost ${costFmt(d.task, t.our_cost)}`, `reference ${costFmt(d.task, t.reference_cost)}`, `${(d.ratio / score).toFixed(2)} times the score`))
      .on('mouseleave', () => tip.hide());
  });
  numbers(el, ['Task', 'Reference cost', 'Our cost', 'Ratio'], rows.map((d) => {
    const t = tasks.find((k) => k.task === d.task);
    return [TASK_LABEL[d.task], costFmt(d.task, t.reference_cost), costFmt(d.task, t.our_cost), d.ratio.toFixed(4) + '×'];
  }).concat([['Score (geometric mean)', '', '', score.toFixed(5)]]), [0, 1, 1, 1]);
});

dash.draw('ledger', ['tasks', 'task_scores'], (el) => {
  const r = ready(el, 'tasks', 'task_scores'); if (!r) return;
  const [tasks, scores] = r;
  const head = document.createElement('div'); head.className = 'lg-head'; head.setAttribute('aria-hidden', 'true');
  ['Task', 'Ratio', 'Our cost', 'Qubits', 'Toffolis', 'Circuit'].forEach((h) => { const s = document.createElement('span'); s.textContent = h; head.appendChild(s); });
  el.appendChild(head);
  TASK_ORDER.forEach((name) => {
    const t = tasks.find((d) => d.task === name), s = scores.find((d) => d.task === name);
    const row = document.createElement('div'); row.className = 'lg-row';
    const nm = document.createElement('div'); nm.className = 'lg-name';
    const a = document.createElement('a'); a.href = TASK_PAGE[name];
    const sw = document.createElement('i'); sw.style.background = TASK_SHADE[name];
    a.append(sw, document.createTextNode(TASK_LABEL[name]));
    const what = document.createElement('span'); what.textContent = TASK_WHAT[name];
    nm.append(a, what);
    const cell = (k, v, small, cls) => {
      const c = document.createElement('div'); c.className = cls || 'lg-c';
      const kk = document.createElement('span'); kk.className = 'lg-k'; kk.textContent = k;
      c.append(kk, document.createTextNode(v));
      if (small) { const sm = document.createElement('small'); sm.textContent = small; c.appendChild(sm); }
      return c;
    };
    row.append(nm, cell('Ratio', s.ratio.toFixed(2) + '×', null, 'lg-ratio'), cell('Our cost', costFmt(name, t.our_cost), vsTop(s)),
      cell('Qubits', f0(t.qubits)), cell('Toffolis', name === 'dfthcsos' ? f0(t.toffolis) : f1(t.toffolis), name === 'dfthcsos' ? 'T count' : 'per shot'),
      cell('Circuit', TASK_SRC[name][0], TASK_SRC[name][1]));
    el.appendChild(row);
  });
});

dash.draw('timeline', ['timeline'], (el) => {
  const r = ready(el, 'timeline'); if (!r) return;
  const parse = d3.timeParse('%Y-%m-%d'), fmt = d3.timeFormat('%-d %b');
  const rows = r[0].map((d, i, a) => ({...d, delta: i ? d.score - a[i - 1].score : null})).reverse();
  rows.forEach((d) => {
    const li = document.createElement('li');
    const t = document.createElement('time'); t.dateTime = d.date; t.textContent = fmt(parse(d.date));
    const s = document.createElement('div'); s.className = 's' + (d.kind === 'board' ? ' board' : ''); s.textContent = d.score.toFixed(5);
    const sm = document.createElement('small'); sm.textContent = (d.kind === 'board' ? 'Leaderboard' : 'Projected') + (d.delta != null ? `, ${signed(d.delta, 3)}` : '');
    s.appendChild(sm);
    const body = document.createElement('div');
    const h = document.createElement('h3'); h.textContent = d.label;
    const p = document.createElement('p'); p.textContent = d.note;
    body.append(h, p);
    li.append(t, s, body);
    el.appendChild(li);
  });
});

dash.draw('leads', ['mechanisms'], (el) => {
  const r = ready(el, 'mechanisms'); if (!r) return;
  const rows = r[0].filter((m) => m.status === 'open').sort((a, b) => (+b.max_points || 0) - (+a.max_points || 0));
  const w = W(el), rowH = 56, bar = 12, lim = d3.max(rows, (d) => +d.max_points || 0) * 1.12;
  const x = d3.scaleLinear().domain([0, lim]).range([0, w - 64]);
  const svg = svgIn(el, w, rows.length * rowH + 6, 'Bar chart of the most each open lead could add: ' + rows.map((d) => `${d.mechanism} ${d.max_points}`).join(', '));
  const tip = tipFor(el);
  rows.forEach((d, i) => {
    const y = i * rowH, v = +d.max_points || 0, task = ' ' + TASK_LABEL[d.task];
    const tw = measure(svg, [task]);
    const t = svg.append('text').attr('class', 'w').attr('x', 0).attr('y', y + 15);
    t.append('tspan').text(fitText(svg, d.mechanism, w - tw - 8));
    t.append('tspan').style('fill', C.mute).text(task);
    svg.append('rect').attr('x', 0).attr('y', y + 25).attr('width', Math.max(2, x(v))).attr('height', bar).attr('rx', 4).attr('fill', C.coral).attr('data-m', 'bar');
    svg.append('text').attr('data-m', 'after').attr('x', Math.max(2, x(v)) + 8).attr('y', y + 25 + bar / 2).attr('dy', '0.35em').text(v ? `${v.toFixed(3)} pts` : 'a checking tool, no points of its own');
    svg.append('rect').attr('x', 0).attr('y', y).attr('width', w).attr('height', rowH).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, d.mechanism, `${TASK_LABEL[d.task]}, up to ${v.toFixed(3)} points`, d.note)).on('mouseleave', () => tip.hide());
  });
});

// ---------- Task pages ----------
const TASK_UNIT = {invsqrt: 'Toffolis per shot', dqi: 'Toffolis per shot', dfthcsos: 'T count'};
dash.draw('taskfacts', ['tasks', 'task_scores'], (el) => {
  const r = ready(el, 'tasks', 'task_scores'); if (!r) return;
  const name = el.dataset.task, t = r[0].find((d) => d.task === name), s = r[1].find((d) => d.task === name);
  [['Ratio', s.ratio.toFixed(2) + '×', 'reference over our cost'], ['Our cost', costFmt(name, t.our_cost), vsTop(s)], ['Qubits', f0(t.qubits), null],
   [TASK_UNIT[name], name === 'dfthcsos' ? f0(t.toffolis) : f1(t.toffolis), null], ['Circuit', TASK_SRC[name][0], TASK_SRC[name][1]]].forEach(([k, v, small]) => {
    const div = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = k; dd.textContent = v;
    if (small) { const sm = document.createElement('small'); sm.textContent = small; dd.appendChild(sm); }
    div.append(dt, dd); el.appendChild(div);
  });
});

dash.draw('invstrip', ['inv_strip', 'inv_strip_marks'], (el) => {
  const r = ready(el, 'inv_strip', 'inv_strip_marks'); if (!r) return;
  const [rows, marks] = r;
  densityStrip(el, rows, marks, {id: 'clip-inv', height: (w) => (w < 640 ? 72 : 120), unit: (v) => `op ${f0(v)}`,
    label: `Density strip of the V30 invsqrt circuit, ${f0(d3.max(rows, (d) => d.b))} ops in ${rows.length} stretches`,
    markText: () => 'The 33 rotations', free: true,
    tip: (d) => [`ops ${f0(d.a)} to ${f0(d.b)}`, `${f2(d.toffolis)} Toffolis per shot`, d.small_x ? `${f2(d.small_x)} of them serve only x ≤ 4,095` : null]});
});

dash.draw('dqistrip', ['dqi_strip', 'dqi_strip_marks'], (el) => {
  const r = ready(el, 'dqi_strip', 'dqi_strip_marks'); if (!r) return;
  const [rows, marks] = r;
  densityStrip(el, rows, marks, {id: 'clip-dqi', height: (w) => (w < 640 ? 72 : 120), unit: (v) => `op ${millions(v)}`,
    label: `Density strip of the e00da566 dqi circuit from op ${millions(rows[0].a)} to the end, in ${rows.length} stretches of 250,000 ops`,
    markText: (m) => `${m.label}: ${f0(m.toffolis)} Toffolis per shot`,
    tip: (d) => [`ops ${millions(d.a)} to ${millions(d.b)}`, `${f1(d.toffolis)} Toffolis per shot`, `${f1(d.hmr)} measurements per shot`]});
});

dash.draw('failcost', ['tasks', 'dqi_lottery', 'dqi_salts'], (el) => {
  const r = ready(el, 'tasks', 'dqi_lottery', 'dqi_salts'); if (!r) return;
  const [tasks, R, salts] = r, r0 = R[0].R;
  const pts = R.map((d) => ({...d, score: geo(tasks, (t) => t.task === 'dqi' ? t.our_cost * d.R / r0 : t.our_cost)}));
  const board = salts.filter((s) => /board/.test(s.salt)).map((s) => ({...s, name: (s.salt.match(/Version \d+/) || [s.salt])[0]}));
  const w = W(el), ml = 58, mr = 18, mt = 16, ih = 230, h = mt + ih + 56;
  const x = d3.scaleLinear().domain([-0.5, R.length - 0.5]).range([ml, w - mr]);
  const y = d3.scaleLinear().domain([d3.min(pts, (d) => d.score) - 0.006, pts[0].score + 0.012]).range([mt + ih, mt]);
  const svg = svgIn(el, w, h, 'Score by number of failed dqi shots: ' + pts.map((d) => `${d.k} failed ${d.score.toFixed(4)}`).join(', '));
  const tip = tipFor(el);
  y.ticks(5).forEach((t) => {
    svg.append('line').attr('x1', ml).attr('x2', w - mr).attr('y1', y(t)).attr('y2', y(t)).attr('stroke', C.rule);
    svg.append('text').attr('x', ml - 10).attr('y', y(t)).attr('dy', '0.35em').attr('text-anchor', 'end').text(t.toFixed(2));
  });
  pts.forEach((d) => svg.append('text').attr('x', x(d.k)).attr('y', mt + ih + 22).attr('text-anchor', 'middle').text(d.k));
  svg.append('text').attr('class', 'w').attr('x', ml).attr('y', mt + ih + 46).text('failed dqi shots out of 102,400 →');
  svg.append('path').attr('d', d3.line().x((d) => x(d.k)).y((d) => y(d.score))(pts)).attr('fill', 'none').attr('stroke', C.sand).attr('stroke-width', 1.5);
  pts.forEach((d) => {
    const b = board.find((s) => s.failures === d.k);
    svg.append('circle').attr('cx', x(d.k)).attr('cy', y(d.score)).attr('r', b ? 8 : 5).attr('fill', b ? (d.k ? C.ember : C.sun) : C.bg)
      .attr('stroke', b ? C.bg : C.salt).attr('stroke-width', b ? 2 : 1.5);
    if (b) svg.append('text').attr('class', 'w').attr('x', x(d.k) + 14).attr('y', y(d.score) - 12).style('font-weight', 500).text(`${b.name} drew ${d.k}: ${d.score.toFixed(3)}`);
    svg.append('rect').attr('x', x(d.k) - (x(1) - x(0)) / 2).attr('y', mt).attr('width', x(1) - x(0)).attr('height', ih).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, `${d.k} failed shot${d.k === 1 ? '' : 's'}: score ${d.score.toFixed(5)}`, `repetition factor R = ${d.R.toFixed(4)}`,
        `dqi cost ${signed((d.R / r0 - 1) * 100, 2)}% against a clean draw`, `${signed(d.score - pts[0].score, 4)} points`, b ? `${b.name} drew this on the leaderboard` : null))
      .on('mouseleave', () => tip.hide());
  });
  numbers(el, ['Failed shots', 'Repetition factor R', 'Score'], pts.map((d) => [d.k, d.R.toFixed(4), d.score.toFixed(5)]), [1, 1, 1]);
});

dash.draw('compare', ['dqi_compare'], (el) => {
  const r = ready(el, 'dqi_compare'); if (!r) return;
  const rows = r[0], w = W(el), ml = Math.min(160, Math.max(118, w * 0.3)), mr = 70, top = 28, rowH = 42, ph = rows.length * rowH, h = top + ph + 52;
  const tot = {e00da: d3.sum(rows, (d) => d.e00da), syed: d3.sum(rows, (d) => d.syed)};
  const lg = document.createElement('div'); lg.className = 'legend-inline';
  lg.innerHTML = `<span><i style="background:${C.sun};border-color:${C.sun}"></i>e00da566, ours</span><span><i></i>Syed Asad Ali's D70</span>`;
  el.appendChild(lg);
  const x = d3.scaleLinear().domain([0, d3.max(rows, (d) => Math.max(d.e00da, d.syed))]).nice().range([ml, w - mr]);
  const svg = svgIn(el, w, h, 'Dot plot of Toffolis per shot by decoder stage: ' + rows.map((d) => `${d.stage} e00da566 ${d.e00da}, D70 ${d.syed}`).join('; '));
  const tip = tipFor(el);
  x.ticks(w < 560 ? 3 : 5).forEach((t) => {
    svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', top - 6).attr('y2', top + ph).attr('stroke', C.rule);
    svg.append('text').attr('x', x(t)).attr('y', top - 12).attr('text-anchor', 'middle').text(w < 560 && t ? `${t / 1000}k` : f0(t));
  });
  rows.forEach((d, i) => {
    const y = top + i * rowH + rowH / 2, diff = d.syed - d.e00da;
    svg.append('text').attr('class', 'w').attr('x', 0).attr('y', y).attr('dy', '0.35em').text(fitText(svg, d.stage, ml - 12));
    svg.append('line').attr('x1', x(d.e00da)).attr('x2', x(d.syed)).attr('y1', y).attr('y2', y).attr('stroke', C.dim).attr('stroke-width', 3);
    svg.append('circle').attr('cx', x(d.syed)).attr('cy', y).attr('r', 6).attr('fill', C.bg).attr('stroke', C.salt).attr('stroke-width', 1.5);
    svg.append('circle').attr('cx', x(d.e00da)).attr('cy', y).attr('r', 6).attr('fill', C.sun).attr('stroke', C.bg).attr('stroke-width', 2);
    svg.append('text').attr('class', Math.abs(diff) > 3000 ? 'w' : null).attr('x', w).attr('y', y).attr('dy', '0.35em').attr('text-anchor', 'end').text(signed(diff, 0).replace(/(\d)(?=(\d{3})+$)/g, '$1,'));
    svg.append('rect').attr('x', 0).attr('y', y - rowH / 2).attr('width', w).attr('height', rowH).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, d.stage, `e00da566: ${f0(d.e00da)} Toffolis per shot`, `D70: ${f0(d.syed)}`, `${signed(diff, 0)} for D70 (${(diff / (tot.syed - tot.e00da) * 100).toFixed(1)}% of the gap)`))
      .on('mouseleave', () => tip.hide());
  });
  const yb = top + ph + 30;
  svg.append('line').attr('x1', 0).attr('x2', w).attr('y1', top + ph + 8).attr('y2', top + ph + 8).attr('stroke', C.sand);
  svg.append('text').attr('class', 'w').attr('x', 0).attr('y', yb).style('font-weight', 500).text('Total per shot');
  svg.append('text').attr('class', 'w').attr('x', w).attr('y', yb).attr('text-anchor', 'end').style('font-weight', 500)
    .text(`${f0(tot.e00da)} against ${f0(tot.syed)}, ${signed(tot.syed - tot.e00da, 0).replace(/(\d)(?=(\d{3})+$)/g, '$1,')}`);
  numbers(el, ['Stage', 'e00da566', "Syed's D70", 'Difference'], rows.map((d) => [d.stage, f0(d.e00da), f0(d.syed), signed(d.syed - d.e00da, 0)])
    .concat([['Total', f0(tot.e00da), f0(tot.syed), signed(tot.syed - tot.e00da, 0)]]), [0, 1, 1, 1]);
});

dash.draw('width', ['dqi_width'], (el) => {
  const r = ready(el, 'dqi_width'); if (!r) return;
  const pts = r[0], ours = pts.find((p) => p.kind === 'ours');
  const rel = (p) => (p.qubits / ours.qubits) ** 2 * p.toffolis / ours.toffolis;
  const w = W(el), ml = 62, mr = 56, mt = 14, ih = Math.round(Math.min(340, Math.max(230, w * 0.46))), h = mt + ih + 52;
  const x = d3.scaleLinear().domain([872, 908]).range([ml, w - mr]);
  const y = d3.scaleLinear().domain([290000, 372000]).range([mt + ih, mt]);
  const svg = svgIn(el, w, h, 'Qubits against Toffolis per shot with lines of equal dqi cost: ' + pts.map((p) => `${p.name} ${p.qubits} qubits, ${f0(Math.round(p.toffolis))} Toffolis, ${rel(p).toFixed(3)} times our cost`).join('; '));
  const tip = tipFor(el);
  svg.append('defs').append('clipPath').attr('id', 'clip-width').append('rect').attr('x', ml).attr('y', mt).attr('width', w - mr - ml).attr('height', ih);
  x.ticks(w < 560 ? 4 : 8).forEach((t) => {
    svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', mt).attr('y2', mt + ih).attr('stroke', C.rule);
    svg.append('text').attr('x', x(t)).attr('y', mt + ih + 20).attr('text-anchor', 'middle').text(t);
  });
  y.ticks(5).forEach((t) => {
    svg.append('line').attr('x1', ml).attr('x2', w - mr).attr('y1', y(t)).attr('y2', y(t)).attr('stroke', C.rule);
    svg.append('text').attr('x', ml - 8).attr('y', y(t)).attr('dy', '0.35em').attr('text-anchor', 'end').text(`${t / 1000}k`);
  });
  svg.append('text').attr('class', 'w').attr('x', ml).attr('y', mt + ih + 44).text('qubits →');
  svg.append('text').attr('class', 'w').attr('transform', `translate(12,${mt + ih / 2}) rotate(-90)`).attr('text-anchor', 'middle').text('Toffolis per shot →');
  const qs = d3.range(872, 908.01, 0.5);
  [0.95, 1, 1.05, 1.1, 1.15].forEach((k) => {
    const line = qs.map((q) => [q, k * ours.toffolis * (ours.qubits / q) ** 2]);
    svg.append('path').attr('clip-path', 'url(#clip-width)').attr('d', d3.line().x((d) => x(d[0])).y((d) => y(d[1]))(line))
      .attr('fill', 'none').attr('stroke', k === 1 ? C.sand : C.dim).attr('stroke-width', k === 1 ? 1.5 : 1).attr('stroke-dasharray', k === 1 ? null : '3 4');
    const end = line[line.length - 1];
    if (end[1] > 290000 && end[1] < 372000) svg.append('text').attr('class', k === 1 ? 'w' : null).attr('x', w - mr + 6).attr('y', y(end[1])).attr('dy', '0.35em').text(`${k.toFixed(2)}×`);
  });
  const idea = pts.find((p) => p.kind === 'idea');
  if (idea) svg.append('line').attr('x1', x(ours.qubits) - 9).attr('x2', x(idea.qubits) + 10).attr('y1', y(ours.toffolis)).attr('y2', y(idea.toffolis)).attr('stroke', C.sun).attr('stroke-dasharray', '2 3');
  pts.forEach((p) => {
    const cx = x(p.qubits), cy = y(p.toffolis), k = rel(p);
    if (p.kind === 'ours') svg.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 8).attr('fill', C.sun).attr('stroke', C.bg).attr('stroke-width', 2);
    else if (p.kind === 'idea') svg.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 8).attr('fill', C.bg).attr('stroke', C.sun).attr('stroke-width', 1.5).attr('stroke-dasharray', '3 2');
    else svg.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 7).attr('fill', C.bg).attr('stroke', C.salt).attr('stroke-width', 1.5);
    const name = w < 520 && p.short ? p.short : p.name;
    const label = p.kind === 'ours' ? (name === p.name ? `${name}, ours` : name) : `${name}: ${k.toFixed(3)}×`;
    const right = cx + 14 + measure(svg, [label]) < (p.kind === 'ours' ? w - 4 : w - mr);
    svg.append('text').attr('class', 'w halo').attr('x', right ? cx + 14 : cx - 14).attr('y', p.kind === 'idea' ? cy + 24 : cy - 14).attr('text-anchor', right ? 'start' : 'end').text(label);
    svg.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 18).attr('fill', 'transparent')
      .on('mousemove', (ev) => tip.show(ev, p.name, `${p.qubits} qubits, ${f1(p.toffolis)} Toffolis per shot`, `${k.toFixed(4)} times our dqi cost`, p.note))
      .on('mouseleave', () => tip.hide());
  });
  numbers(el, ['Decoder', 'Qubits', 'Toffolis per shot', 'Cost against ours'], pts.map((p) => [p.name, p.qubits, f1(p.toffolis), rel(p).toFixed(4) + '×']), [0, 1, 1, 1]);
});

dash.draw('chemstrip', ['chem_cost'], (el) => {
  const r = ready(el, 'chem_cost'); if (!r) return;
  const rows = r[0], load = rows.find((d) => d.part === 'Angle loaders'), fixed = rows.filter((d) => d !== load), order = [...fixed, load];
  const total = d3.sum(rows, (d) => d.toffolis), H = d3.sum(fixed, (d) => d.toffolis), w = W(el), h = w < 640 ? 64 : 96, gap = 3;
  const fills = [OCEAN[1], OCEAN[2], OCEAN[3]], fillOf = (d, i) => (d === load ? C.sun : fills[i % 3]);
  const x = d3.scaleLinear().domain([0, total]).range([0, w]);
  const svg = svgIn(el, w, h + 34, `Chemistry T count by part: ${order.map((d) => `${d.part} ${d.toffolis}`).join(', ')}`);
  const tip = tipFor(el);
  let acc = 0;
  order.forEach((d, i) => {
    const x0 = x(acc) + (i ? gap / 2 : 0), x1 = x(acc + d.toffolis) - (i < order.length - 1 ? gap / 2 : 0), fill = fillOf(d, i), bw = x1 - x0;
    svg.append('rect').attr('x', x0).attr('y', 0).attr('width', Math.max(1, bw)).attr('height', h).attr('rx', 8).attr('fill', fill)
      .on('mousemove', (ev) => tip.show(ev, `${d.part}: ${f0(d.toffolis)} T`, `${(d.toffolis / total * 100).toFixed(1)}% of the T count`, d === load ? 'the only part still open' : 'fixed by the factorization shape'))
      .on('mouseleave', () => tip.hide());
    if (measure(svg, [d.part], '12.5px') + 20 < bw && h > 60) {
      svg.append('text').attr('x', x0 + 12).attr('y', 24).style('fill', ink(fill)).style('font-size', '12.5px').style('font-weight', 500).style('pointer-events', 'none').text(d.part);
      svg.append('text').attr('x', x0 + 12).attr('y', 42).style('fill', ink(fill)).style('pointer-events', 'none').text(f0(d.toffolis));
    }
    acc += d.toffolis;
  });
  const hx = x(H), yb = h + 8;
  [[1, hx - gap / 2 - 1, `Fixed by the shape: ${f0(H)}`], [hx + gap / 2 + 1, w - 1, `Still open: ${f0(load.toffolis)}`]].forEach(([a, b, t]) => {
    svg.append('path').attr('d', `M${a},${yb - 4}V${yb}H${b}V${yb - 4}`).attr('fill', 'none').attr('stroke', C.salt).attr('stroke-width', 1.5);
    if (measure(svg, [t]) + 8 < b - a) svg.append('text').attr('class', 'w').attr('x', (a + b) / 2).attr('y', yb + 18).attr('text-anchor', 'middle').text(t);
  });
  const lg = document.createElement('div'); lg.className = 'legend';
  order.forEach((d, i) => {
    const row = document.createElement('div');
    const sw = document.createElement('i'); sw.style.background = fillOf(d, i);
    const n = document.createElement('span'); n.textContent = d.part;
    const v = document.createElement('span'); v.className = 'v'; v.textContent = f0(d.toffolis);
    const p = document.createElement('span'); p.className = 'p'; p.textContent = (d.toffolis / total * 100).toFixed(1) + '%';
    row.append(sw, n, v, p); lg.appendChild(row);
  });
  el.appendChild(lg);
});

dash.draw('costeq', ['tasks', 'chem_lambda'], (el) => {
  const r = ready(el, 'tasks', 'chem_lambda'); if (!r) return;
  const chem = r[0].find((t) => t.task === 'dfthcsos'), lam = r[1].find((d) => d.label === 'OpenSalt').lambda_eff;
  const eq = document.createElement('div'); eq.className = 'equation';
  const f = (v, k, out) => { const d = document.createElement('div'); d.className = 'f' + (out ? ' out' : ''); const b = document.createElement('b'); b.textContent = v; const s = document.createElement('span'); s.textContent = k; d.append(b, s); return d; };
  const op = (t) => { const s = document.createElement('div'); s.className = 'op'; s.textContent = t; s.setAttribute('aria-hidden', 'true'); return s; };
  eq.append(f(lam.toFixed(3), 'λ_eff, the one-norm'), op('×'), f(f0(chem.toffolis), 'T count'), op('×'), f(f0(chem.qubits), 'qubits'), op('='), f(f0(Math.round(chem.our_cost)), 'our cost', true));
  const p = document.createElement('p'); p.className = 'note';
  p.textContent = `The reference cost is ${f0(Math.round(chem.reference_cost))}, so the ratio is ${(chem.reference_cost / chem.our_cost).toFixed(2)}×. The product shown uses λ_eff rounded to three decimals.`;
  el.append(eq, p);
});

// ---------- Ideas: one filter shared by the map, the controls and the list ----------
const ideaFilter = {task: null, status: null, q: ''};
const STATUS = [['open', 'Open'], ['done', 'Done'], ['killed', 'Ruled out']];
const IDEA_TASKS = ['invsqrt', 'dqi', 'dfthcsos', 'any'];
const setIdea = (patch) => { Object.assign(ideaFilter, patch); dash.redraw('ideamap', 'ideacontrols', 'filterline', 'table'); };
const cellFilter = (task, status) => {
  const same = ideaFilter.task === task && ideaFilter.status === status;
  setIdea(same ? {task: null, status: null} : {task, status});
};
const IDEA_ORDER = {open: 0, done: 1, killed: 2};
const ideaSort = (a, b) => IDEA_ORDER[a.status] - IDEA_ORDER[b.status] || (+b.max_points || 0) - (+a.max_points || 0);
const ideaRows = () => {
  const q = ideaFilter.q.trim().toLowerCase();
  return dash.data('mechanisms').data
    .filter((x) => (!ideaFilter.task || x.task === ideaFilter.task) && (!ideaFilter.status || x.status === ideaFilter.status))
    .filter((x) => !q || [x.id, x.mechanism, x.note, x.where, TASK_LABEL[x.task]].join(' ').toLowerCase().includes(q))
    .sort(ideaSort);
};
function ideaRow(tb, m, withTask) {
  const tr = tb.insertRow();
  const nc = tr.insertCell(); nc.className = 'full lead'; nc.textContent = m.mechanism;
  if (withTask) { const tc = tr.insertCell(); tc.dataset.k = 'Task'; tc.textContent = TASK_LABEL[m.task] || m.task; }
  const sc = tr.insertCell(); sc.dataset.k = 'Status'; const st = document.createElement('span'); st.className = `st ${m.status}`;
  st.append(document.createElement('i'), document.createTextNode(STATUS_LABEL[m.status])); sc.appendChild(st);
  const pc = tr.insertCell(); pc.className = 'n'; pc.dataset.k = 'Max points'; pc.textContent = +m.max_points ? (+m.max_points).toFixed(3) : '0';
  const wc = tr.insertCell(); wc.className = 'full why'; wc.textContent = m.note;
}
dash.draw('ideacounts', ['mech_counts', 'mechanisms'], (el) => {
  const r = ready(el, 'mech_counts', 'mechanisms'); if (!r) return;
  const [c, m] = r, get = (s) => c.find((x) => x.status === s);
  [['Open leads', get('open').count, `up to ${get('open').max_points.toFixed(2)} points`], ['Done', get('done').count, `worth up to ${get('done').max_points.toFixed(2)} points`],
   ['Ruled out', get('killed').count, 'each with a measured reason'], ['All ideas', m.length, 'across the three tasks']].forEach(([k, v, small]) => {
    const div = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = k; dd.textContent = v;
    const sm = document.createElement('small'); sm.textContent = small; dd.appendChild(sm);
    div.append(dt, dd); el.appendChild(div);
  });
});
dash.draw('ideacontrols', ['mechanisms'], (el) => {
  if (dash.data('mechanisms').status !== 'ok') return;
  if (!el.dataset.built) {
    el.dataset.built = '1';
    el.replaceChildren();
    const group = (label, key, opts) => {
      const g = document.createElement('div'); g.className = 'chips'; g.setAttribute('role', 'group'); g.setAttribute('aria-label', label);
      const s = document.createElement('span'); s.textContent = label; g.appendChild(s);
      opts.forEach(([v, name]) => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = name;
        b.dataset.key = key; b.dataset.v = v || '';
        b.addEventListener('click', () => setIdea({[key]: v}));
        g.appendChild(b);
      });
      return g;
    };
    const search = document.createElement('input');
    search.type = 'search'; search.className = 'search'; search.placeholder = 'Search ideas'; search.setAttribute('aria-label', 'Search ideas');
    search.addEventListener('input', () => { ideaFilter.q = search.value; dash.redraw('filterline', 'table'); });
    el.append(group('Status', 'status', [[null, 'All'], ...STATUS]), group('Task', 'task', [[null, 'All'], ...IDEA_TASKS.map((t) => [t, TASK_LABEL[t]])]), search);
  }
  el.querySelectorAll('.chip').forEach((b) => b.setAttribute('aria-pressed', String((ideaFilter[b.dataset.key] || '') === b.dataset.v)));
});
dash.draw('filterline', ['mechanisms'], (el) => {
  if (dash.data('mechanisms').status !== 'ok') return;
  el.replaceChildren();
  const rows = ideaRows(), total = dash.data('mechanisms').data.length, s = document.createElement('span');
  const active = ideaFilter.task || ideaFilter.status || ideaFilter.q.trim();
  s.textContent = active ? `Showing ${rows.length} of ${total} ideas` : `Showing all ${total} ideas, open leads first`;
  el.appendChild(s);
  if (active) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn'; b.textContent = 'Clear filters';
    b.addEventListener('click', () => { const q = document.querySelector('.search'); if (q) q.value = ''; setIdea({task: null, status: null, q: ''}); });
    el.appendChild(b);
  }
});
dash.draw('table', ['mechanisms'], (tb) => {
  const d = dash.data('mechanisms');
  if (d.status === 'error') { tb.innerHTML = '<tr><td colspan="5">The idea list did not load. Reload the page to try again.</td></tr>'; return; }
  if (d.status !== 'ok') return;
  tb.replaceChildren();
  const rows = ideaRows();
  if (!rows.length) {
    const tr = tb.insertRow(); tr.className = 'empty'; const c = tr.insertCell(); c.colSpan = 5;
    c.textContent = 'No idea matches these filters. Clear them to see the full list.';
    return;
  }
  rows.forEach((m) => ideaRow(tb, m, true));
});
dash.draw('taskideas', ['mechanisms'], (el) => {
  const r = ready(el, 'mechanisms'); if (!r) return;
  const rows = r[0].filter((m) => m.task === el.dataset.task).sort(ideaSort);
  const count = (s) => rows.filter((m) => m.status === s).length;
  const p = document.createElement('p'); p.className = 'filterline';
  p.textContent = `${rows.length} ideas: ${count('open')} open, ${count('done')} done, ${count('killed')} ruled out.`;
  const t = document.createElement('table'); t.className = 'idx stack';
  t.innerHTML = '<thead><tr><th>Idea</th><th>Status</th><th class="n">Max points</th><th>Why</th></tr></thead>';
  const tb = t.createTBody();
  rows.forEach((m) => ideaRow(tb, m, false));
  el.append(p, t);
});

// ---------- Method ----------
dash.draw('reftable', ['tasks', 'task_scores'], (el) => {
  const r = ready(el, 'tasks', 'task_scores'); if (!r) return;
  const [tasks, scores] = r, t = document.createElement('table'); t.className = 'reftable stack';
  t.innerHTML = '<thead><tr><th>Task</th><th class="n">Reference cost</th><th class="n">Our cost</th><th class="n">Ratio</th></tr></thead>';
  const tb = t.createTBody();
  TASK_ORDER.forEach((name) => {
    const k = tasks.find((d) => d.task === name), s = scores.find((d) => d.task === name), tr = tb.insertRow();
    [TASK_LABEL[name], costFmt(name, k.reference_cost), costFmt(name, k.our_cost), s.ratio.toFixed(4) + '×'].forEach((v, i) => {
      const c = tr.insertCell(); c.textContent = v;
      if (i) { c.className = 'n'; c.dataset.k = ['', 'Reference cost', 'Our cost', 'Ratio'][i]; } else c.className = 'full lead';
    });
  });
  const tr = tb.insertRow();
  ['Score, the geometric mean', '', '', scores[0].score.toFixed(5)].forEach((v, i) => { const c = tr.insertCell(); c.textContent = v; c.className = i ? 'n' : 'full lead'; c.style.color = C.salt; c.style.fontWeight = 500; });
  el.appendChild(t);
});
const DATA_FILES = [['tasks', 'Reference and our costs for each task'], ['scoreboard', 'Scores on the overview track'], ['timeline', 'Dated scores on the overview'],
  ['mechanisms', 'The idea log'], ['inv_strip', 'The invsqrt strip'], ['inv_strip_marks', 'The invsqrt strip bracket'], ['inv_lineage', 'Four invsqrt generations by gate class'],
  ['inv_steps', 'The V30 line'], ['inv_smallx', 'invsqrt blocks that serve only small inputs'], ['dqi_strip', 'The dqi strip'], ['dqi_strip_marks', 'The dqi stages'],
  ['dqi_lottery', 'The dqi repetition factor by failed shots'], ['dqi_salts', 'Our leaderboard draws'], ['dqi_compare', 'e00da566 against D70, stage by stage'],
  ['dqi_width', 'Width against Toffolis'], ['chem_cost', 'The chemistry T split'], ['chem_lambda', 'λ_eff and its floor']];
dash.draw('sources', DATA_FILES.map(([id]) => id), (el) => {
  const r = ready(el, ...DATA_FILES.map(([id]) => id)); if (!r) return;
  const t = document.createElement('table'); t.className = 'idx stack';
  t.innerHTML = '<thead><tr><th>File</th><th>What it holds</th><th class="n">Rows</th><th>Source</th></tr></thead>';
  const tb = t.createTBody();
  DATA_FILES.forEach(([id, what], i) => {
    const tr = tb.insertRow(), meta = dash.data(id).meta || [];
    [`data/${id}.json`, what, r[i].length, meta.map((m) => m.value).join('; ')].forEach((v, j) => {
      const c = tr.insertCell(); c.textContent = v; c.className = ['full lead', 'full', 'n', 'full why'][j];
      if (j === 2) c.dataset.k = 'Rows'; if (j === 3) c.dataset.k = 'Source';
    });
  });
  el.appendChild(t);
});

dash.start();
