// OpenSalt motion layer, built on Motion 15 (formerly Framer Motion), vendored in assets/vendor.
// Each chart's entrance plays once per page load, when the chart first scrolls into view with its data. A redraw
// (a resize) shows the final state, and nothing here runs under prefers-reduced-motion.
// Charts tag the marks that move with data-m: trail / ours (the score track), stem / dot (task ratios), bar (open
// leads) and after (labels that fade in once their mark has arrived).
(() => {
  const M = window.Motion;
  if (!M || !window.dash || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const {animate, inView, stagger} = M;
  const out = [0.22, 1, 0.36, 1];
  const q = (svg, m) => [...svg.querySelectorAll(`[data-m="${m}"]`)];
  const box = (els, origin) => els.forEach((e) => { e.style.transformBox = 'fill-box'; e.style.transformOrigin = origin || 'left center'; });
  const hide = (els) => els.forEach((e) => { e.style.opacity = 0; });

  // prime(svg) puts the marks in their start state at once; it returns run(), which plays them.
  const plays = {
    // The one orchestrated moment: our mark travels from the first full build to today's score while the trail
    // fills behind it and the headline number counts up with it.
    track(svg) {
      const trail = q(svg, 'trail')[0], ours = q(svg, 'ours')[0], after = q(svg, 'after');
      if (!trail || !ours) return null;
      const dx = +ours.dataset.dx || 0, from = +trail.dataset.from, to = +trail.dataset.to;
      const big = document.querySelector('[data-draw="score"]');
      box([trail]); trail.style.transform = 'scaleX(0)'; ours.style.transform = `translateX(${dx}px)`; hide(after);
      if (big && Number.isFinite(from)) big.textContent = from.toFixed(3);
      return () => {
        const o = {duration: 1.4, ease: out, delay: 0.25};
        animate(trail, {scaleX: [0, 1]}, o);
        animate(ours, {x: [dx, 0]}, o);
        if (big && Number.isFinite(from)) animate(from, to, {...o, onUpdate: (v) => { big.textContent = v.toFixed(3); }});
        animate(after, {opacity: [0, 1]}, {duration: 0.4, delay: 1.5});
      };
    },
    // Each task's dot leaves the score line and settles at its own ratio.
    ratios(svg) {
      const stems = q(svg, 'stem'), dots = q(svg, 'dot'), after = q(svg, 'after');
      if (!dots.length) return null;
      stems.forEach((s) => { box([s], `${s.dataset.origin} center`); s.style.transform = 'scaleX(0)'; });
      dots.forEach((d) => { d.style.transform = `translateX(${+d.dataset.dx || 0}px)`; });
      hide(after);
      return () => {
        const o = {duration: 0.9, ease: out, delay: stagger(0.12)};
        animate(stems, {scaleX: [0, 1]}, o);
        dots.forEach((d, i) => animate(d, {x: [+d.dataset.dx || 0, 0]}, {duration: 0.9, ease: out, delay: i * 0.12}));
        animate(after, {opacity: [0, 1]}, {duration: 0.35, delay: stagger(0.12, {startDelay: 0.7})});
      };
    },
    // The open leads grow from zero, largest first.
    leads(svg) {
      const bars = q(svg, 'bar'), after = q(svg, 'after');
      if (!bars.length) return null;
      box(bars); bars.forEach((b) => { b.style.transform = 'scaleX(0)'; }); hide(after);
      return () => {
        animate(bars, {scaleX: [0, 1]}, {duration: 0.7, ease: out, delay: stagger(0.07)});
        animate(after, {opacity: [0, 1]}, {duration: 0.3, delay: stagger(0.07, {startDelay: 0.45})});
      };
    },
  };

  const primed = new WeakSet();
  const watch = (el) => {
    const play = plays[el.dataset.draw];
    if (!play) return;
    const tryPrime = () => {
      const svg = el.querySelector('svg');
      if (!svg || primed.has(el)) return;
      primed.add(el);
      mo.disconnect();
      const run = play(svg);
      if (!run) return;
      const stop = inView(el, () => {
        stop();
        if (el.querySelector('svg') === svg) run();   // redrawn meanwhile: the new drawing is already final
      }, {amount: 0.35});
    };
    const mo = new MutationObserver(tryPrime);
    mo.observe(el, {childList: true});
    tryPrime();
  };
  document.querySelectorAll('[data-draw]').forEach(watch);

  // "Show the numbers" opens smoothly.
  document.addEventListener('toggle', (ev) => {
    const d = ev.target;
    if (!(d instanceof HTMLDetailsElement) || !d.open || !d.classList.contains('numbers')) return;
    const body = d.querySelector('.scrollx');
    if (!body) return;
    const h = body.scrollHeight, overflow = body.style.overflow;
    body.style.overflow = 'hidden';
    animate(body, {height: [0, h], opacity: [0, 1]}, {duration: 0.32, ease: out}).then(() => {
      body.style.height = ''; body.style.overflow = overflow;
    });
  }, true);

  // The idea list: after a filter or a search, the rows that match settle in.
  const redraw = dash.redraw;
  dash.redraw = (...names) => {
    redraw(...names);
    if (!names.includes('table')) return;
    const rows = [...document.querySelectorAll('[data-draw="table"] tr')].slice(0, 24);
    if (rows.length) animate(rows, {opacity: [0, 1], y: [6, 0]}, {duration: 0.22, ease: out, delay: stagger(0.015)});
  };
})();
