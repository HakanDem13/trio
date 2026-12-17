// Minimal dependency-free SVG charts. Colours come from CSS variables so both themes work.
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, text) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
}
function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

// groups: [{label, sub, values:[{key, value}]}], series: [{key, label, color}]
export function groupedBars({ groups, series, format = String, height = 220, ariaLabel }) {
  const W = 640, H = height, L = 48, B = 34, T = 10, R = 8;
  const max = niceMax(Math.max(0, ...groups.flatMap((g) => g.values.map((v) => v.value || 0))));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": ariaLabel || "" });
  for (let i = 0; i <= 4; i++) {
    const y = T + (H - T - B) * (1 - i / 4);
    svg.append(s("line", { x1: L, x2: W - R, y1: y, y2: y, class: "gridl" }));
    svg.append(s("text", { x: L - 6, y: y + 4, "text-anchor": "end" }, format(max * i / 4)));
  }
  const gw = (W - L - R) / Math.max(groups.length, 1);
  const bw = Math.min(28, (gw - 16) / series.length);
  groups.forEach((g, gi) => {
    const x0 = L + gi * gw + (gw - bw * series.length) / 2;
    series.forEach((se, si) => {
      const v = (g.values.find((x) => x.key === se.key) || {}).value || 0;
      const hgt = (H - T - B) * (v / max);
      const r = s("rect", { x: x0 + si * bw + 1, y: H - B - hgt, width: bw - 2, height: Math.max(hgt, v ? 1 : 0), rx: 2, fill: se.color });
      r.append(s("title", {}, `${g.label} · ${se.label}: ${format(v)}`));
      svg.append(r);
    });
    svg.append(s("text", { x: L + gi * gw + gw / 2, y: H - B + 15, "text-anchor": "middle" }, g.label));
    if (g.sub) svg.append(s("text", { x: L + gi * gw + gw / 2, y: H - B + 28, "text-anchor": "middle" }, g.sub));
  });
  svg.append(s("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, class: "axis" }));
  return svg;
}

// rows: [{label, values:{key: n}}], series as above. Stacked vertical bars over time.
export function stackedBars({ rows, series, format = String, height = 200, width = 640, ariaLabel }) {
  const W = width, H = height, L = 48, B = 26, T = 10, R = 8;
  const totals = rows.map((r) => series.reduce((a, se) => a + (r.values[se.key] || 0), 0));
  const max = niceMax(Math.max(0, ...totals));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": ariaLabel || "" });
  for (let i = 0; i <= 4; i++) {
    const y = T + (H - T - B) * (1 - i / 4);
    svg.append(s("line", { x1: L, x2: W - R, y1: y, y2: y, class: "gridl" }));
    svg.append(s("text", { x: L - 6, y: y + 4, "text-anchor": "end" }, format(max * i / 4)));
  }
  const bw = Math.min(34, (W - L - R) / Math.max(rows.length, 1) - 6);
  const step = (W - L - R) / Math.max(rows.length, 1);
  rows.forEach((r, i) => {
    let y = H - B;
    const x = L + i * step + (step - bw) / 2;
    for (const se of series) {
      const v = r.values[se.key] || 0;
      const hgt = (H - T - B) * (v / max);
      if (hgt > 0) {
        const rect = s("rect", { x, y: y - hgt, width: bw, height: hgt, fill: se.color });
        rect.append(s("title", {}, `${r.label} · ${se.label}: ${format(v)}`));
        svg.append(rect); y -= hgt;
      }
    }
    if (rows.length <= 14 || i % Math.ceil(rows.length / 10) === 0)
      svg.append(s("text", { x: x + bw / 2, y: H - B + 15, "text-anchor": "middle" }, r.label));
  });
  svg.append(s("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, class: "axis" }));
  return svg;
}

// items: [{label, value, color}] horizontal bars with value labels.
export function hBars({ items, format = String, ariaLabel }) {
  const W = 640, rowH = 26, L = 130, R = 60, H = Math.max(items.length, 1) * rowH + 8;
  const max = Math.max(1, ...items.map((i) => i.value || 0));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": ariaLabel || "" });
  items.forEach((it, i) => {
    const y = 4 + i * rowH;
    const w = (W - L - R) * ((it.value || 0) / max);
    svg.append(s("text", { x: L - 8, y: y + 15, "text-anchor": "end" }, it.label));
    svg.append(s("rect", { x: L, y: y + 4, width: W - L - R, height: 14, rx: 3, fill: "var(--surface-2)" }));
    svg.append(s("rect", { x: L, y: y + 4, width: Math.max(w, it.value ? 2 : 0), height: 14, rx: 3, fill: it.color || "var(--text-2)" }));
    svg.append(s("text", { x: L + (W - L - R) + 8, y: y + 15 }, format(it.value || 0)));
  });
  return svg;
}
