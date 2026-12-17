// Analytics: locally measured performance, by mode, agent, day, complexity and category.
import { api, h, I, t, store, fmtDur, fmtTokens, fmtNum, pct, q, AGENT_NAME } from "../core.js";
import { groupedBars, stackedBars, hBars } from "../charts.js";

let root = null, opts = { scope: "project", days: 30, label: "" };

export async function mount(el) { root = el; if (!store.project) opts.scope = "all"; await load(); }
export function unmount() { root = null; }

async function load() {
  if (!root) return;
  root.replaceChildren(h("div", { class: "view-inner" }, h("div", { class: "skeleton", style: "width:40%;height:18px" })));
  const a = await api("/api/analytics" + q({ scope: opts.scope, repo: opts.scope === "project" ? store.project : null,
    days: opts.days || null, label: opts.label || null }));
  render(a);
}

const MODE_COLOR = { solo: "var(--local)", eco: "var(--ok)", balanced: "var(--codex)", pro: "var(--gemini)" };

function render(a) {
  if (!root) return;
  const inner = h("div", { class: "view-inner" },
    h("div", { class: "row", style: "align-items:flex-start" },
      h("div", { class: "grow" }, h("h1", {}, t("an.title")), h("p", { class: "lede" }, t("an.lede"))),
      h("span", { class: "chip src", title: t("src.localHelp") }, I("shield", "sm"), t("src.local"))),
    h("div", { class: "row wrap", style: "margin-bottom:14px" },
      h("div", { class: "seg" }, ["project", "all"].map((s) => h("button", { "aria-pressed": String(opts.scope === s), disabled: s === "project" && !store.project,
        onclick: () => { opts.scope = s; load(); } }, t(`scope.${s}`)))),
      h("div", { class: "seg" }, [[7, "7d"], [30, "30d"], [90, "90d"], [0, "all"]].map(([d, k]) => h("button", { "aria-pressed": String(opts.days === d),
        onclick: () => { opts.days = d; load(); } }, t(`range.${k}`)))),
      h("input", { class: "input", style: "width:180px", placeholder: t("an.labelFilter"), value: opts.label, "aria-label": t("an.labelFilter"),
        onchange: (e) => { opts.label = e.target.value.trim(); load(); } })));

  if (!a.ok) { inner.append(h("div", { class: "callout bad" }, I("alert", "sm"), a.error || t("err.generic"))); root.replaceChildren(inner); return; }
  if (!a.sample) {
    inner.append(h("div", { class: "panel" }, h("div", { class: "empty" }, I("analytics", "lg"), h("h2", {}, t("an.emptyTitle")), h("p", {}, t("an.emptyBody")))));
    root.replaceChildren(inner); return;
  }
  const totalTokens = a.daily.reduce((s, d) => s + d.codex + (d.claude || 0) + (d.gemini || 0), 0);
  inner.append(h("div", { class: "kpis" },
    kpi(fmtNum(a.sample), t("an.kRuns")),
    kpi(fmtNum(a.done), t("an.kDone")),
    kpi(pct(a.tests_pass_rate), t("an.kTests", { n: a.tests_n })),
    kpi(fmtTokens(totalTokens), t("an.kTokens")),
    kpi(Object.entries(a.states).filter(([k]) => k !== "done").map(([k, v]) => `${v} ${t(`state.${k}`).toLowerCase()}`).join(", ") || "0", t("an.kOther"))));

  // mode comparison
  const modes = Object.entries(a.by_mode);
  if (modes.length) {
    const small = modes.some(([, m]) => m.runs < 5);
    inner.append(h("h2", { class: "section-title" }, t("an.byMode")),
      h("div", { class: "grid2" },
        chartPanel(t("an.workTime"), groupedBars({ ariaLabel: t("an.workTime"), format: (v) => fmtDur(v),
          series: [{ key: "t", label: t("an.workTime"), color: "var(--text-2)" }],
          groups: modes.map(([m, s]) => ({ label: t(`mode.${m}`), sub: `n=${s.runs}`, values: [{ key: "t", value: s.avg_work_seconds }] })) })),
        chartPanel(t("an.tokensPerRun"), groupedBars({ ariaLabel: t("an.tokensPerRun"), format: fmtTokens,
          series: [{ key: "c", label: "Codex", color: "var(--codex)" }, { key: "p", label: "Claude + Gemini", color: "var(--claude)" }],
          groups: modes.map(([m, s]) => ({ label: t(`mode.${m}`), sub: `n=${s.runs}`, values: [{ key: "c", value: s.avg_codex_tokens }, { key: "p", value: s.avg_peer_tokens }] })) }),
          h("div", { class: "legend" }, h("span", {}, h("i", { style: "background:var(--codex)" }), "Codex"), h("span", {}, h("i", { style: "background:var(--claude)" }), t("an.peers"))))),
      h("div", { class: "panel", style: "margin-top:12px" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", {}, t("hist.mode")), h("th", { class: "r" }, "n"), h("th", { class: "r" }, t("an.workTime")), h("th", { class: "r" }, t("an.totalTokens")),
          h("th", { class: "r" }, t("an.testPass")), h("th", { class: "r" }, t("an.consultRate")), h("th", { class: "r" }, t("an.adopted")))),
        h("tbody", {}, modes.map(([m, s]) => h("tr", {},
          h("td", {}, h("span", { class: "row" }, h("span", { class: "src-dot", style: `background:${MODE_COLOR[m]}` }), t(`mode.${m}`))),
          h("td", { class: "r num" }, s.runs), h("td", { class: "r num" }, fmtDur(s.avg_work_seconds)), h("td", { class: "r num" }, fmtTokens(s.avg_total_tokens)),
          h("td", { class: "r num" }, `${pct(s.tests_pass_rate)}${s.tests_n ? ` (n=${s.tests_n})` : ""}`), h("td", { class: "r num" }, pct(s.consult_rate)), h("td", { class: "r num" }, s.avg_adopted)))))),
      small ? h("p", { class: "n-note" }, I("info", "sm"), " ", t("an.smallSample")) : null);
  }

  // agents
  const ag = Object.entries(a.agents).filter(([, x]) => x.runs);
  inner.append(h("h2", { class: "section-title" }, t("an.byAgent")),
    h("div", { class: "grid2" },
      chartPanel(t("an.agentTokens"), hBars({ ariaLabel: t("an.agentTokens"), format: fmtTokens,
        items: ag.map(([k, x]) => ({ label: AGENT_NAME[k] || k, value: x.tokens, color: `var(--${k})` })) }),
        h("p", { class: "n-note" }, ag.map(([k, x]) => `${AGENT_NAME[k]}: n=${x.runs}, ${t("an.avg")} ${fmtDur(x.avg_seconds)}${x.ok != null ? `, ${t("an.success")} ${x.ok}/${x.runs}` : ""}`).join(" · "))),
      chartPanel(t("an.recs"), hBars({ ariaLabel: t("an.recs"), format: fmtNum,
        items: Object.entries(a.recommendations).flatMap(([k, r]) => [
          { label: `${AGENT_NAME[k]} ${t("an.accepted")}`, value: r.adopted, color: `var(--${k})` },
          { label: `${AGENT_NAME[k]} ${t("an.rejectedRec")}`, value: r.rejected, color: "var(--line-strong)" }]) }))));

  // daily
  if (a.daily.length) inner.append(h("h2", { class: "section-title" }, t("an.daily")),
    chartPanel(t("an.dailyTokens"), stackedBars({ width: 1040, height: 240, ariaLabel: t("an.dailyTokens"), format: fmtTokens,
      series: ["codex", "claude", "gemini"].map((k) => ({ key: k, label: AGENT_NAME[k], color: `var(--${k})` })),
      rows: a.daily.map((d) => ({ label: d.day.slice(5), values: d })) }),
      h("div", { class: "legend" }, ["codex", "claude", "gemini"].map((k) => h("span", {}, h("i", { style: `background:var(--${k})` }), AGENT_NAME[k])))));

  // distributions
  inner.append(h("h2", { class: "section-title" }, t("an.tasks")),
    h("div", { class: "grid2" },
      chartPanel(t("an.complexity"), hBars({ ariaLabel: t("an.complexity"), format: fmtNum,
        items: ["low", "medium", "high"].map((k) => ({ label: t(`complexity.${k}`), value: a.complexity[k] || 0, color: "var(--text-2)" })) })),
      chartPanel(t("an.category"), hBars({ ariaLabel: t("an.category"), format: fmtNum,
        items: Object.entries(a.category).sort((x, y) => y[1] - x[1]).map(([k, v]) => ({ label: t(`category.${k}`), value: v, color: "var(--text-2)" })) }))),
    h("div", { class: "callout", style: "margin-top:16px" }, I("info", "sm"), h("div", {}, h("b", {}, t("an.methodTitle") + " "), t("an.method"))));
  root.replaceChildren(inner);
}

function kpi(v, l) { return h("div", { class: "kpi" }, h("div", { class: "v num" }, v), h("div", { class: "l" }, l)); }
function chartPanel(title, chart, ...extra) {
  return h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, title)), h("div", { class: "panel-body" }, chart, ...extra));
}
