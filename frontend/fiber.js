/* Scroll-driven golden fiber field: bundle -> wave -> iris.
   FiberField(canvas) -> { setProgress(0..1) }  Progress is driven by page scroll. */
(function (root) {
  const reduce = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const K = 14; // points per strand

  function glowSprite() {
    const c = document.createElement("canvas"); c.width = c.height = 48;
    const g = c.getContext("2d"), rg = g.createRadialGradient(24, 24, 0, 24, 24, 24);
    rg.addColorStop(0, "rgba(255,247,200,1)"); rg.addColorStop(0.18, "rgba(255,206,80,.9)");
    rg.addColorStop(0.45, "rgba(255,160,25,.28)"); rg.addColorStop(1, "rgba(255,140,0,0)");
    g.fillStyle = rg; g.fillRect(0, 0, 48, 48); return c;
  }
  const smooth = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x);
  const lerp = (a, b, t) => a + (b - a) * t;
  function bez(p0, p1, p2, p3, t) { const u = 1 - t; return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3; }

  function FiberField(canvas, opts = {}) {
    const ctx = canvas.getContext("2d");
    const SPRITE = glowSprite();
    const N = opts.count || 420;
    let seed = 1234567;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const S = Array.from({ length: N }, (_, i) => ({
      i, u: rnd(), v: rnd(), v2: rnd(), ph: rnd() * 6.283, len: 0.5 + rnd() * 0.5,
      curl: (rnd() - 0.5) * 0.55, bucket: i % 3, tip: rnd() > 0.5,
    }));
    const dust = Array.from({ length: 46 }, () => ({ x: rnd(), y: rnd(), s: 0.4 + rnd(), sp: 0.2 + rnd() * 0.6, ph: rnd() * 6.283 }));
    let w = 0, h = 0, dpr = 1, target = 0, prog = 0, running = false, visible = true, raf = 0;
    const pointer = { x: -9999, y: -9999, on: false };
    const t0 = performance.now();
    const A = new Float32Array(K * 2), B = new Float32Array(K * 2), P = new Float32Array(N * K * 2);

    function resize() {
      const r = canvas.getBoundingClientRect();
      dpr = Math.min(1.6, root.devicePixelRatio || 1);
      w = Math.max(10, r.width); h = Math.max(10, r.height);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      frame(performance.now());
    }

    // --- three shapes, each fills out[] with K points ---
    function bundle(s, out) {
      // a cable of fibres entering from the top right, tight in the middle, splaying into a fan of beads
      const narrow = w < 700;
      const ax = w * (narrow ? 0.86 : 0.8), ay = -h * 0.14, bx = w * (narrow ? 0.62 : 0.47), by = h * (narrow ? 0.42 : 0.52);
      const dx = bx - ax, dy = by - ay, L = Math.hypot(dx, dy), nx = -dy / L, ny = dx / L;
      const spread = (s.u - 0.5), reach = 0.62 + s.len * 0.5 + (s.v2 - 0.5) * 0.12;
      const sx = ax + nx * spread * w * 0.09, sy = ay + ny * spread * w * 0.09;
      const c1x = ax + dx * 0.33 + nx * spread * w * 0.05, c1y = ay + dy * 0.33 + ny * spread * w * 0.05;
      const c2x = ax + dx * 0.6 * reach + nx * spread * w * 0.09, c2y = ay + dy * 0.6 * reach + ny * spread * w * 0.09;
      const fan = spread * (0.13 + 0.17 * s.v) * w + Math.sin(s.u * 31) * w * 0.012;
      const ex = ax + dx * reach + nx * fan, ey = ay + dy * reach + ny * fan;
      for (let k = 0; k < K; k++) { const t = k / (K - 1); out[k * 2] = bez(sx, c1x, c2x, ex, t); out[k * 2 + 1] = bez(sy, c1y, c2y, ey, t); }
    }
    function wave(s, out) {
      const cx = w * (0.08 + 0.84 * s.u), base = h * (0.62 + 0.1 * Math.sin(s.u * 7.5 + 0.8));
      const sx = cx + (s.v - 0.5) * w * 0.02, sy = base + h * 0.05 * s.v;
      const ex = cx - w * (0.01 + 0.05 * s.v) + w * 0.02, ey = base - h * (0.1 + 0.2 * s.v2 * (0.6 + 0.4 * Math.sin(s.u * 3.1)));
      const mx = (sx + ex) / 2 + w * 0.025 * (s.v2 - 0.3), my = (sy + ey) / 2;
      for (let k = 0; k < K; k++) { const t = k / (K - 1), u = 1 - t; out[k * 2] = u * u * sx + 2 * u * t * mx + t * t * ex; out[k * 2 + 1] = u * u * sy + 2 * u * t * my + t * t * ey; }
    }
    function iris(s, out, rot) {
      const size = Math.min(w, h), cx = w * 0.5, cy = h * 0.52, R = size * 0.3, r = R * 0.34;
      const a = -Math.PI / 2 + (s.i / N) * 6.283 + (s.u - 0.5) * 0.03 + rot, L = r + (R - r) * s.len;
      for (let k = 0; k < K; k++) {
        const t = k / (K - 1), rad = r * 1.03 + (L - r * 1.03) * t, ang = a + s.curl * t * t;
        out[k * 2] = cx + Math.cos(ang) * rad; out[k * 2 + 1] = cy + Math.sin(ang) * rad;
      }
    }

    function frame(now) {
      const t = (now - t0) / 1000;
      const live = reduce ? 0 : 1;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const p = prog;
      const irisAmt = smooth((p - 0.5) / 0.4);
      const rot = live * t * 0.05;
      const size = Math.min(w, h);

      // floor shadow for the iris
      if (irisAmt > 0.01) {
        const cx = w * 0.5, cy = h * 0.52, R = size * 0.3;
        const sg = ctx.createRadialGradient(cx + R * 0.1, cy + R * 0.28, R * 0.2, cx + R * 0.1, cy + R * 0.28, R * 1.3);
        sg.addColorStop(0, `rgba(0,0,0,${0.2 * irisAmt})`); sg.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = sg; ctx.fillRect(0, 0, w, h);
      }

      // compute every strand's points
      for (const s of S) {
        let seg, from, to;
        if (p < 0.45) { seg = p / 0.45; from = 0; to = 1; } else { seg = Math.min(1, (p - 0.45) / 0.45); from = 1; to = 2; }
        const local = smooth(seg * 1.4 - s.u * 0.4);
        (from === 0 ? bundle : wave)(s, A);
        if (to === 1) wave(s, B); else iris(s, B, rot);
        const amp = live * (5 * (1 - irisAmt) + 1.2);
        for (let k = 0; k < K; k++) {
          const f = k / (K - 1);
          let x = lerp(A[k * 2], B[k * 2], local), y = lerp(A[k * 2 + 1], B[k * 2 + 1], local);
          x += Math.sin(t * 0.9 + s.ph + k * 0.45) * amp * f;
          y += Math.cos(t * 0.7 + s.ph + k * 0.3) * amp * 0.5 * f;
          if (pointer.on) {
            const dx = x - pointer.x, dy = y - pointer.y, d = Math.hypot(dx, dy), R = 130;
            if (d < R && d > 0.1) { const push = (1 - d / R) ** 2 * 26 * f; x += dx / d * push; y += dy / d * push; }
          }
          P[(s.i * K + k) * 2] = x; P[(s.i * K + k) * 2 + 1] = y;
        }
      }

      // white spike ring
      if (irisAmt > 0.02) {
        const cx = w * 0.5, cy = h * 0.52, R = size * 0.3;
        ctx.lineCap = "round";
        ctx.strokeStyle = `rgba(255,255,255,${0.45 * irisAmt})`; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(cx, cy, R * 1.24, 0, 6.283); ctx.stroke();
        ctx.strokeStyle = `rgba(255,255,255,${0.9 * irisAmt})`; ctx.lineWidth = Math.max(1.6, size / 380);
        ctx.beginPath();
        for (let i = 0; i < 48; i++) {
          const a = (i / 48) * 6.283 - rot * 0.6, inner = R * (1.04 + (1 - irisAmt) * 0.3), outer = R * (1.24 + (i % 2) * 0.07) + (1 - irisAmt) * R * 0.3;
          ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner); ctx.lineTo(cx + Math.cos(a) * outer, cy + Math.sin(a) * outer);
        }
        ctx.stroke();
      }

      // strands: coloured segment by segment, smoky bronze at the root to warm amber at the tip
      ctx.lineCap = "round"; ctx.lineJoin = "round";
      const ws = Math.max(0.9, size / 480) * (1.35 - 0.45 * irisAmt);
      const looseA = 1 - irisAmt;
      for (let k = 1; k < K; k++) {
        const f = k / (K - 1);
        const e = Math.pow(f, 2.6), r = Math.round(lerp(42, 240, e)), g = Math.round(lerp(26, 172, e)), bl = Math.round(lerp(12, 64, e));
        const al = lerp(0.5, 0.92, f);
        for (let b = 0; b < 3; b++) {
          ctx.beginPath();
          for (const s of S) {
            if (s.bucket !== b) continue;
            const o = s.i * K * 2;
            const px = P[o + (k - 1) * 2], py = P[o + (k - 1) * 2 + 1], qx = P[o + k * 2], qy = P[o + k * 2 + 1];
            ctx.moveTo(px, py); ctx.lineTo(qx, qy);
          }
          ctx.strokeStyle = `rgba(${r},${g},${bl},${al * (0.75 + b * 0.12)})`;
          ctx.lineWidth = (0.7 + b * 0.75) * ws; ctx.stroke();
        }
      }
      // glossy highlight running along the thicker fibres
      ctx.beginPath();
      for (const s of S) {
        if (s.bucket !== 2) continue;
        const o = s.i * K * 2;
        ctx.moveTo(P[o + 2 * 2] + 0.6, P[o + 2 * 2 + 1] - 0.6);
        for (let k = 3; k < K - 1; k++) ctx.lineTo(P[o + k * 2] + 0.6, P[o + k * 2 + 1] - 0.6);
      }
      ctx.strokeStyle = `rgba(255,236,200,${0.1 + 0.08 * looseA})`; ctx.lineWidth = 0.6 * ws; ctx.stroke();

      // bead tips: a solid glass bead plus a glow
      const bead = Math.max(1.9, size / 300) * (1.25 - 0.45 * irisAmt);
      const beadMix = smooth(p / 0.4);
      ctx.fillStyle = "rgba(255,226,150,.95)";
      ctx.beginPath();
      for (const s of S) {
        const a2 = s.tip ? 1 : 1 - beadMix; if (a2 < 0.05) continue;
        const o = (s.i * K + K - 1) * 2, rr = bead * (0.75 + s.v * 0.6) * a2;
        ctx.moveTo(P[o] + rr, P[o + 1]); ctx.arc(P[o], P[o + 1], rr, 0, 6.283);
      }
      ctx.fill();
      ctx.globalCompositeOperation = "lighter";
      const gs = Math.max(6, size / 50) * (1.5 - 0.7 * irisAmt);
      for (const s of S) {
        const a2 = s.tip ? 1 : 1 - beadMix; if (a2 < 0.05) continue;
        const o = (s.i * K + K - 1) * 2, pulse = live ? 0.85 + 0.25 * Math.sin(t * 2.2 + s.ph) : 1;
        const g = gs * pulse * (0.6 + s.v * 0.6) * a2;
        ctx.drawImage(SPRITE, P[o] - g / 2, P[o + 1] - g / 2, g, g);
      }
      // drifting sparks while the bundle is loose
      const dustA = 1 - irisAmt;
      if (dustA > 0.05) for (const d of dust) {
        const y = ((d.y - live * t * d.sp * 0.03) % 1 + 1) % 1, x = d.x + Math.sin(t * 0.5 + d.ph) * 0.01;
        const g = 7 * d.s * dustA;
        ctx.globalAlpha = dustA * (0.4 + 0.6 * Math.abs(Math.sin(t + d.ph)));
        ctx.drawImage(SPRITE, x * w - g / 2, y * h - g / 2, g, g);
      }
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";

      // pupil
      if (irisAmt > 0.02) {
        const cx = w * 0.5, cy = h * 0.52, r = size * 0.3 * 0.34 * irisAmt;
        const hg = ctx.createRadialGradient(cx - r * 0.25, cy - r * 0.3, r * 0.1, cx, cy, r);
        hg.addColorStop(0, "#ececed"); hg.addColorStop(0.7, "#d0d0d2"); hg.addColorStop(1, "#a8a8ab");
        ctx.globalAlpha = irisAmt; ctx.fillStyle = hg; ctx.beginPath(); ctx.arc(cx, cy, r, 0, 6.283); ctx.fill();
        ctx.strokeStyle = "rgba(255,255,255,.75)"; ctx.lineWidth = 1.5; ctx.stroke(); ctx.globalAlpha = 1;
      }
    }

    function loop(now) {
      raf = 0; if (!running) return;
      prog += (target - prog) * 0.12;
      frame(now);
      raf = requestAnimationFrame(loop);
    }
    function wake() {
      const on = visible && !document.hidden;
      if (reduce) { prog = target; frame(performance.now()); return; }
      if (on && !running) { running = true; raf = requestAnimationFrame(loop); }
      if (!on && running) { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; }
    }
    const fieldResize = new ResizeObserver(resize); fieldResize.observe(canvas);
    const fieldSeen = new IntersectionObserver(es => { visible = es[0].isIntersecting; wake(); }); fieldSeen.observe(canvas);
    document.addEventListener("visibilitychange", wake);
    const host = opts.pointerTarget || canvas;
    host.addEventListener("pointermove", e => { const r = canvas.getBoundingClientRect(); pointer.x = e.clientX - r.left; pointer.y = e.clientY - r.top; pointer.on = true; });
    host.addEventListener("pointerleave", () => { pointer.on = false; });

    return { setProgress(v) { target = Math.max(0, Math.min(1, v)); if (reduce) { prog = target; frame(performance.now()); } wake(); } };
  }
  root.FiberField = FiberField;
})(window);
