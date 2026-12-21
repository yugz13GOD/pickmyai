/* Golden fiber iris, drawn on a 2D canvas. Iris(canvas, {count, ring, progress}) -> {set(progress)} */
(function (root) {
  const reduce = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function sprite() {
    const c = document.createElement("canvas"); c.width = c.height = 32;
    const g = c.getContext("2d"), rg = g.createRadialGradient(16, 16, 0, 16, 16, 16);
    rg.addColorStop(0, "rgba(255,240,170,1)"); rg.addColorStop(0.25, "rgba(255,200,70,.9)");
    rg.addColorStop(0.6, "rgba(255,160,20,.25)"); rg.addColorStop(1, "rgba(255,150,0,0)");
    g.fillStyle = rg; g.fillRect(0, 0, 32, 32); return c;
  }
  let SPRITE = null;

  function Iris(canvas, opts = {}) {
    const ctx = canvas.getContext("2d");
    SPRITE = SPRITE || sprite();
    const N = opts.count || 300, ring = opts.ring !== false;
    let seed = opts.seed || 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const strands = Array.from({ length: N }, (_, i) => ({
      a: (i / N) * Math.PI * 2 + (rnd() - 0.5) * 0.05,
      len: 0.55 + rnd() * 0.45, curl: (rnd() - 0.5) * 0.5, w: 0.5 + rnd() * 1.4,
      bucket: i % 3, tip: rnd() > 0.45, ph: rnd() * 6.28,
    }));
    const ticks = 44;
    let target = opts.progress ?? 1, shown = reduce ? target : Math.min(target, 0.08);
    let w = 0, h = 0, dpr = 1, running = false, visible = true, t0 = performance.now(), raf = 0;

    function resize() {
      const r = canvas.getBoundingClientRect();
      dpr = Math.min(2, root.devicePixelRatio || 1);
      w = Math.max(10, r.width); h = Math.max(10, r.height);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      draw(performance.now());
    }

    function draw(now) {
      const t = (now - t0) / 1000;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const size = Math.min(w, h), cx = w / 2, cy = h / 2;
      const breath = reduce ? 1 : 1 + Math.sin(t * 0.8) * 0.012;
      const R = size * (ring ? 0.34 : 0.42) * breath, r = R * 0.34;
      const rot = reduce ? 0 : t * 0.06;

      // floor shadow
      const sg = ctx.createRadialGradient(cx, cy + R * 0.25, R * 0.2, cx, cy + R * 0.25, R * 1.25);
      sg.addColorStop(0, "rgba(0,0,0,.20)"); sg.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = sg; ctx.beginPath(); ctx.ellipse(cx + R * 0.08, cy + R * 0.25, R * 1.25, R * 1.1, 0, 0, 6.283); ctx.fill();

      if (ring) {
        ctx.strokeStyle = "rgba(255,255,255,.45)"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(cx, cy, R * 1.24, 0, 6.283); ctx.stroke();
        ctx.lineCap = "round";
        for (let i = 0; i < ticks; i++) {
          const a = (i / ticks) * 6.283 - rot * 0.5, inner = R * 1.04, outer = R * (1.24 + (i % 2) * 0.07);
          ctx.strokeStyle = "rgba(255,255,255,.9)"; ctx.lineWidth = 2.2;
          ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
          ctx.lineTo(cx + Math.cos(a) * outer, cy + Math.sin(a) * outer); ctx.stroke();
        }
      }

      const vis = Math.max(1, Math.floor(N * shown));
      const ends = [];
      const pass = (from, to, color, scale) => {
        for (let b = 0; b < 3; b++) {
          ctx.beginPath();
          for (let i = 0; i < vis; i++) {
            const s = strands[i]; if (s.bucket !== b) continue;
            const a = s.a + rot, L = r + (R - r) * s.len * (reduce ? 1 : 1 + Math.sin(t * 1.3 + s.ph) * 0.015);
            const p = k => { // point along a curled path, k in 0..1
              const rad = r * 1.02 + (L - r * 1.02) * k, ang = a + s.curl * k * k;
              return [cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad];
            };
            const [x0, y0] = p(from), [xm, ym] = p((from + to) / 2), [x1, y1] = p(to);
            ctx.moveTo(x0, y0); ctx.quadraticCurveTo(xm * 2 - (x0 + x1) / 2, ym * 2 - (y0 + y1) / 2, x1, y1);
            if (to === 1 && s.tip) ends.push([x1, y1, s.w]);
          }
          ctx.strokeStyle = color; ctx.lineWidth = (0.6 + b * 0.55) * scale; ctx.stroke();
        }
      };
      ctx.lineCap = "round";
      pass(0, 0.6, "rgba(92,48,10,.55)", Math.max(0.8, size / 420));
      pass(0.35, 1, "rgba(236,158,30,.70)", Math.max(0.7, size / 480));
      pass(0.7, 1, "rgba(255,214,110,.75)", Math.max(0.5, size / 640));
      const gs = Math.max(6, size / 34);
      ctx.globalCompositeOperation = "lighter";
      for (const [x, y, sw] of ends) ctx.drawImage(SPRITE, x - gs * sw / 2, y - gs * sw / 2, gs * sw, gs * sw);
      ctx.globalCompositeOperation = "source-over";

      // pupil
      const hg = ctx.createRadialGradient(cx - r * 0.2, cy - r * 0.25, r * 0.1, cx, cy, r);
      hg.addColorStop(0, "#e6e6e7"); hg.addColorStop(0.7, "#cfcfd1"); hg.addColorStop(1, "#a9a9ac");
      ctx.fillStyle = hg; ctx.beginPath(); ctx.arc(cx, cy, r * 0.98, 0, 6.283); ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,.7)"; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(cx, cy, r * 0.98, 0, 6.283); ctx.stroke();
    }

    function loop(now) {
      raf = 0;
      if (!running) return;
      shown += (target - shown) * 0.06;
      draw(now);
      raf = requestAnimationFrame(loop);
    }
    function wake() {
      const should = visible && !document.hidden && canvas.offsetParent !== null;
      if (reduce) { shown = target; draw(performance.now()); return; }
      if (should && !running) { running = true; raf = requestAnimationFrame(loop); }
      if (!should) { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; }
    }

    const irisResize = new ResizeObserver(() => { resize(); wake(); });
    irisResize.observe(canvas);
    const irisSeen = new IntersectionObserver(es => { visible = es[0].isIntersecting; wake(); });
    irisSeen.observe(canvas);
    document.addEventListener("visibilitychange", wake);

    return {
      set(p) { target = Math.max(0.05, Math.min(1, p)); if (reduce) { shown = target; draw(performance.now()); } wake(); },
      wake,
    };
  }
  root.Iris = Iris;
})(window);
