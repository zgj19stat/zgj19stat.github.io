import "./lib/d3.min.js";
import { el, button, prose } from "./ui.js";
import { matches } from "./data.js";
import { typeset } from "./typeset.js";
import { dateLabel } from "./i18n.js";

export function field(view, model, state, strings, store, onWork, onPaper) {
  const d3 = window.d3;
  const { lens, points } = model;
  const { anchors, themes, geometry } = lens;
  const inner = geometry.lens_radius,
    edge = geometry.field_radius;
  const circle = Math.PI * 2;
  const canvas = el("canvas");
  canvas.setAttribute("aria-label", strings.map);
  const ctx = canvas.getContext("2d"),
    labels = el("div", "hl-labels");
  const tip = el("div", "hl-tip");
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  view.append(canvas, labels, tip);
  const color = new Map(themes.map((t) => [t.id, t.color]));
  const contours = themes.map((t) => {
    const perimeter = anchors
      .filter((a) => a.themes.includes(t.id))
      .flatMap((a) =>
        d3
          .range(16)
          .map((j) => [
            a.x + 24 * Math.cos((j * circle) / 16),
            a.y + 24 * Math.sin((j * circle) / 16),
          ]),
      );
    return d3.polygonHull(perimeter);
  });
  const stars = d3
    .range(330)
    .map((i) => [
      ((i * 0.61803398875) % 1) * 1800 - 900,
      ((i * i * 0.41421356237) % 1) * 1800 - 900,
      ((i % 5) + 1) / 16,
    ]);
  let width = 0,
    height = 0,
    fit = 1,
    transform = d3.zoomIdentity,
    tree,
    raf,
    hover = null,
    tipSerial = 0;
  let pulseStart = performance.now(),
    boxesDirty = true;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const zoom = d3
    .zoom()
    .scaleExtent([0.4, 8])
    .on("zoom", (event) => {
      transform = event.transform;
      boxesDirty = true;
      clearTip();
      schedule();
    });
  d3.select(canvas).call(zoom);
  function reset() {
    d3.select(canvas).call(zoom.transform, d3.zoomIdentity);
  }
  function screen(p) {
    return transform.apply([width / 2 + p.x * fit, height / 2 + p.y * fit]);
  }
  function clearTip() {
    hover = null;
    tip.hidden = true;
    tipSerial++;
  }
  function tooltip(title, meta, x, y) {
    tip.replaceChildren(prose("strong", "", title), prose("div", "", meta));
    tip.hidden = false;
    typeset(tip);
    tip.style.left = Math.max(8, Math.min(width - tip.offsetWidth - 8, x + 14)) + "px";
    tip.style.top = Math.max(8, Math.min(height - tip.offsetHeight - 8, y + 12)) + "px";
  }
  function workTip(a, i) {
    clearTip();
    hover = a;
    const [x, y] = screen(a);
    tooltip(
      a.title,
      [
        strings.statuses[a.status],
        a.themes.map((id) => themes.find((t) => t.id === id).name).join(" · "),
        strings.beam(
          points.filter(
            (p) => p.anchor === i && matches(p, state.selected, state.month, state.maxRing),
          ).length,
        ),
      ].join(" · "),
      x,
      y,
    );
  }
  const buttons = anchors.map((a, i) => {
    const b = button("", () => onWork(a.key), "hl-anchor");
    b.dataset.anchor = a.key;
    b.setAttribute("aria-label", a.title);
    b.append(el("span", "hl-anchor-label", a.short));
    b.onpointerenter = b.onfocus = () => workTip(a, i);
    b.onpointerleave = b.onblur = clearTip;
    labels.append(b);
    return b;
  });
  function layoutLabels() {
    const pos = anchors.map(screen);
    const boxes = pos.map(([x, y]) => [x - 6, y - 6, 12, 12]);
    const overlaps = ([x, y, w, h]) =>
      boxes.some(
        ([l, t, c, d]) => x < l + c + 2 && x + w + 2 > l && y < t + d + 1 && y + h + 1 > t,
      );
    const order = anchors
      .map((_, i) => i)
      .sort(
        (i, j) => Number(anchors[j].key === state.work) - Number(anchors[i].key === state.work),
      );
    for (const i of order) {
      const a = anchors[i],
        b = buttons[i],
        label = b.firstChild,
        [x, y] = pos[i];
      b.style.left = x + "px";
      b.style.top = y + "px";
      const dim =
        (state.work && state.work !== a.key) ||
        !state.selected.every((bit) => a.themes.includes(themes[bit].id));
      b.classList.toggle("dim", !!dim);
      b.setAttribute("aria-pressed", String(state.work === a.key));
      const w = label.offsetWidth,
        h = label.offsetHeight;
      let best = null;
      for (const gap of [8, 17, 28, 40]) {
        const choices = [
          [gap, -h / 2],
          [-w - gap, -h / 2],
          [-w / 2, -h - gap],
          [-w / 2, gap],
          [gap, -h - gap],
          [-w - gap, gap],
          [gap, gap],
          [-w - gap, -h - gap],
        ];
        best = choices.find(
          ([dx, dy]) =>
            x + dx > 2 &&
            y + dy > 2 &&
            x + dx + w < width - 2 &&
            y + dy + h < height - 2 &&
            !overlaps([x + dx, y + dy, w, h]),
        );
        if (best) break;
      }
      label.style.visibility = best ? "visible" : "hidden";
      if (best) {
        label.style.left = best[0] + 7 + "px";
        label.style.top = best[1] + 7 + "px";
        boxes.push([x + best[0], y + best[1], w, h]);
      }
    }
  }
  function arc(x, y, r) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, circle);
  }
  function tint(hex, alpha) {
    const c = d3.color(hex);
    c.opacity = alpha;
    return c.toString();
  }
  function drawResearchLayers(scale) {
    if (!state.people && !state.directions) return;
    const visible = points.filter(
      (p) =>
        matches(p, state.selected, state.month, state.maxRing) &&
        (!state.work || anchors[p.anchor].key === state.work),
    );
    if (state.people) {
      const papers = new Set(visible.map((p) => p.id));
      const people = state.people.people.filter((p) => p.papers.some((id) => papers.has(id)));
      const positions = new Map(people.map((p) => [p.id, p]));
      ctx.strokeStyle = "#c6d8edd0";
      ctx.globalAlpha = 0.24;
      ctx.lineWidth = 1 / scale;
      ctx.beginPath();
      for (const [a, b] of state.people.edges || []) {
        const first = positions.get(a),
          second = positions.get(b);
        if (!first || !second) continue;
        ctx.moveTo(first.x, first.y);
        ctx.lineTo(second.x, second.y);
      }
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = "#f2d09c";
      for (const person of people) {
        arc(person.x, person.y, 3.2 / scale);
        ctx.fill();
      }
    }
    if (state.directions) {
      const identifiers = new Set(visible.map((p) => lens.directions[p.dir]?.id));
      const labels = [];
      const labelSize = 11 / scale;
      ctx.font = `600 ${labelSize}px system-ui`;
      for (const d of [...state.directions.directions].sort((a, b) => b.count - a.count)) {
        if (!identifiers.has(d.id)) continue;
        const name = document.documentElement.lang.startsWith("zh") ? d.name_zh : d.name;
        const w = ctx.measureText(name).width;
        const [left, top] = screen({ x: d.x - w / 2, y: d.y - labelSize });
        const box = { left, top, right: left + w * scale, bottom: top + 14 };
        if (box.left < 0 || box.right >= width || box.top < 0 || box.bottom >= height) continue;
        if (Math.hypot(d.x, d.y) < inner + 12 / scale) continue;
        if (
          labels.some(
            (r) =>
              box.left < r.right + 4 &&
              box.right + 4 > r.left &&
              box.top < r.bottom + 3 &&
              box.bottom + 3 > r.top,
          )
        )
          continue;
        labels.push(box);
        ctx.fillStyle = "#111a2a";
        ctx.fillRect(d.x - w / 2 - 3 / scale, d.y - labelSize, w + 6 / scale, 15 / scale);
        ctx.fillStyle = color.get(d.theme);
        ctx.fillText(name, d.x - w / 2, d.y);
      }
    }
  }
  function draw(now) {
    raf = null;
    if (!width || !view.clientWidth) return;
    const scale = fit * transform.k,
      [cx, cy] = screen({ x: 0, y: 0 }),
      dpr = canvas.width / width;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.translate(cx, cy);
    ctx.scale(scale, scale);
    for (const [x, y, a] of stars) {
      ctx.fillStyle = tint("#c9daed", a);
      ctx.fillRect(x, y, 1 / scale, 1 / scale);
    }
    const cut = lens.ring_cuts.map((c) => inner + 16 + (edge - inner - 16) * c);
    ctx.font = "10px system-ui";
    for (const [i, r] of [...cut, edge].entries()) {
      ctx.strokeStyle = i === 2 ? "#47566b" : "#34445a";
      ctx.lineWidth = 0.7 / scale;
      ctx.setLineDash(i === 2 ? [] : [3 / scale, 6 / scale]);
      arc(0, 0, r);
      ctx.stroke();
    }
    ctx.setLineDash([]);
    for (const a of anchors) {
      const active =
        a.key === state.work ||
        (state.selected.length && state.selected.every((bit) => a.themes.includes(themes[bit].id)));
      const g = ctx.createRadialGradient(0, 0, inner, 0, 0, edge);
      g.addColorStop(0, tint(color.get(a.themes[0]), active ? 0.33 : 0.095));
      g.addColorStop(1, tint(color.get(a.themes[0]), 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, edge, a.phi - 0.115, a.phi + 0.115);
      ctx.closePath();
      ctx.fill();
    }
    const phase = (now - pulseStart) / 1600;
    const fade = reduced.matches ? 1 : Math.min(1, Math.max(0, (now - transitionStart) / 380));
    for (const p of points) {
      if (p.time > state.month || p.ring > state.maxRing) continue;
      const match = matches(p, state.selected, state.month, state.maxRing);
      if (!match && state.selected.length === 2) continue;
      const bright = match && (!state.work || anchors[p.anchor].key === state.work);
      ctx.globalAlpha = bright ? Math.max(0.35, 1 - (state.month - p.month) * 0.025) : 0.075;
      if (p.time > priorTime) ctx.globalAlpha *= fade;
      const rad = ([3.2, 2.4, 1.75][p.ring] * Math.pow(transform.k, 0.25)) / scale;
      const primary = themes[p.first].color;
      arc(p.x, p.y, rad);
      ctx.lineWidth = 1.05 / scale;
      if (p.flags & 1) {
        ctx.fillStyle = primary;
        ctx.fill();
      } else {
        ctx.strokeStyle = primary;
        ctx.stroke();
      }
      if (p.second >= 0 && p.ring < 2) {
        arc(p.x, p.y, rad + 1.7 / scale);
        ctx.strokeStyle = themes[p.second].color;
        ctx.stroke();
      }
      if (!reduced.matches && bright && p.flags & 2 && phase >= 0 && phase < 1) {
        ctx.strokeStyle = tint(primary, (1 - phase) * 0.45);
        arc(p.x, p.y, rad + (1 + 5 * phase) / scale);
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
    drawResearchLayers(scale);
    const glass = ctx.createRadialGradient(-inner * 0.25, -inner * 0.38, 0, 0, 0, inner);
    glass.addColorStop(0, "#253a50");
    glass.addColorStop(1, "#152333");
    arc(0, 0, inner);
    ctx.fillStyle = glass;
    ctx.fill();
    ctx.lineWidth = 1.2 / scale;
    ctx.strokeStyle = "#879fbc";
    ctx.stroke();
    arc(0, 0, inner + 4 / scale);
    ctx.lineWidth = 4 / scale;
    ctx.strokeStyle = "#28384b";
    ctx.stroke();
    const curve = d3.line().context(ctx).curve(d3.curveBasisClosed);
    contours.forEach((h, i) => {
      if (!h) return;
      const on = !state.selected.length || state.selected.includes(i);
      ctx.beginPath();
      curve(h);
      ctx.fillStyle = tint(themes[i].color, on ? 0.18 : 0.035);
      ctx.fill();
      ctx.lineWidth = 1 / scale;
      ctx.strokeStyle = tint(themes[i].color, on ? 0.68 : 0.14);
      ctx.stroke();
    });
    ctx.font = 10 / scale + "px system-ui";
    ctx.textAlign = "center";
    ctx.fillStyle = "#a6b6c9";
    [inner + 16, ...cut].forEach((r, i) =>
      ctx.fillText(strings.rings[i], 0, -(r + ([...cut, edge][i] - r) * 0.5)),
    );
    if (boxesDirty) {
      layoutLabels();
      boxesDirty = false;
    }
    if (!reduced.matches && (phase < 1 || fade < 1)) schedule();
  }
  function schedule() {
    if (!raf) raf = requestAnimationFrame(draw);
  }
  let lastTime = state.month,
    priorTime = state.month,
    transitionStart = -Infinity;
  function refresh() {
    if (lastTime !== state.month) {
      priorTime = lastTime;
      lastTime = state.month;
      transitionStart = performance.now();
    }
    tree = d3.quadtree(
      points.filter((p) => matches(p, state.selected, state.month, state.maxRing)),
      (p) => p.x,
      (p) => p.y,
    );
    clearTip();
    boxesDirty = true;
    schedule();
  }
  function pointAt(event) {
    const [sx, sy] = d3.pointer(event, canvas),
      [x, y] = transform.invert([sx, sy]);
    return tree?.find((x - width / 2) / fit, (y - height / 2) / fit, 7 / (fit * transform.k));
  }
  canvas.addEventListener("pointermove", async (event) => {
    if (event.buttons) {
      clearTip();
      return;
    }
    const p = pointAt(event);
    canvas.style.cursor = p ? "pointer" : "grab";
    if (p === hover) return;
    clearTip();
    if (!p) return;
    hover = p;
    const serial = tipSerial;
    try {
      const d = await store.paper(p.id);
      if (serial !== tipSerial) return;
      const closest = d.closest[0];
      const info = [
        anchors[p.anchor].short + " · " + strings.cosine + " " + closest.cosine.toFixed(2),
        strings.rings[p.ring],
        dateLabel(d.date, strings),
        strings.relation[d.judgement?.relation] || strings.pending,
      ];
      if (p.flags & 2) info.push(strings.new);
      tooltip(d.title, info.join(" · "), ...screen(p));
    } catch {
      if (serial === tipSerial) clearTip();
    }
  });
  canvas.addEventListener("pointerleave", clearTip);
  canvas.addEventListener("click", (e) => {
    const p = pointAt(e);
    if (p && !e.defaultPrevented) {
      clearTip();
      onPaper(p.id);
    }
  });
  new ResizeObserver(() => {
    width = view.clientWidth;
    height = view.clientHeight;
    if (!width || !height) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    fit = Math.min(width, height) / (edge * 2 + 68);
    reset();
  }).observe(view);
  refresh();
  return { refresh, reset };
}
