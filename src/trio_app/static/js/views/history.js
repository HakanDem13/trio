// History: every run of the current project (or all projects), with a detail drawer and export.
import { api, h, I, t, store, toast, fmtDur, fmtTokens, fmtDate, q, AGENT_NAME } from "../core.js";
import { scoreFromSnapshot, renderScore, planCard, consultCard, resultCard, diffView } from "../run-render.js";

let root = null, filter = { text: "", mode: "", scope: "project" }, runs = [];

export async function mount(el) { root = el; await load(); }
export function unmount() { root = null; document.querySelector(".drawer")?.remove(); }

async function load() {
  const r = await api("/api/history" + q({ repo: filter.scope === "project" ? store.project : null }));
  runs = r.runs || [];
  render();
}

function render() {
  if (!root) return;
  const inner = h("div", { class: "view-inner" },
    h("h1", {}, t("hist.title")),
    h("p", { class: "lede" }, t("hist.lede")),
    h("div", { class: "row wrap", style: "margin-bottom:12px" },
      h("div", { class: "search", style: "margin:0;width:260px;background:var(--surface);border:1px solid var(--line)" }, I("search", "sm"),
        h("input", { placeholder: t("hist.search"), value: filter.text, "aria-label": t("hist.search"), oninput: (e) => { filter.text = e.target.value; renderTable(); } })),
      h("select", { class: "select", style: "width:auto", "aria-label": t("hist.modeFilter"), onchange: (e) => { filter.mode = e.target.value; renderTable(); } },
        h("option", { value: "" }, t("hist.allModes")), ["solo", "eco", "balanced", "pro"].map((m) => h("option", { value: m, selected: filter.mode === m }, t(`mode.${m}`)))),
      h("div", { class: "seg" }, ["project", "all"].map((s) => h("button", { "aria-pressed": String(filter.scope === s), disabled: s === "project" && !store.project,
        onclick: () => { filter.scope = s; load(); } }, t(`scope.${s}`))))),
    h("div", { class: "panel", id: "hist-table" }));
  root.replaceChildren(inner);
  renderTable();
}

function renderTable() {
  const box = root?.querySelector("#hist-table");
  if (!box) return;
  const rows = runs.filter((r) => (!filter.mode || r.mode === filter.mode) &&
    (!filter.text || (r.task || "").toLowerCase().includes(filter.text.toLowerCase()) || (r.label || "").toLowerCase().includes(filter.text.toLowerCase())));
  if (!rows.length) {
    box.replaceChildren(h("div", { class: "empty" }, I("history", "lg"), h("h2", {}, t("hist.emptyTitle")), h("p", {}, runs.length ? t("hist.noMatch") : t("hist.emptyBody"))));
    return;
  }
  box.replaceChildren(h("table", { class: "table" },
    h("thead", {}, h("tr", {}, h("th", {}, t("hist.when")), h("th", {}, t("hist.task")), filter.scope === "all" ? h("th", {}, t("hist.project")) : null,
      h("th", {}, t("hist.mode")), h("th", {}, t("hist.agents")), h("th", { class: "r" }, t("hist.time")), h("th", { class: "r" }, t("hist.tokens")), h("th", {}, t("hist.state")))),
    h("tbody", {}, rows.map((r) => {
      const peerTok = Object.values(r.peers || {}).reduce((a, p) => a + (p.tokens || 0), 0);
      return h("tr", { class: "click", tabindex: "0", onclick: () => openDetail(r), onkeydown: (e) => e.key === "Enter" && openDetail(r) },
        h("td", { class: "faint num" }, fmtDate(r.ts)),
        h("td", { style: "max-width:360px" }, h("div", { class: "ellipsis" }, r.task), r.label ? h("span", { class: "chip", style: "margin-top:2px" }, r.label) : null),
        filter.scope === "all" ? h("td", { class: "faint ellipsis", style: "max-width:160px" }, (r.project || "").split("/").pop()) : null,
        h("td", {}, t(`mode.${r.mode}`)),
        h("td", {}, h("span", { class: "row" }, h("span", { class: "src-dot", style: "background:var(--codex)" }),
          (r.consult_agents || Object.keys(r.peers || {})).map((a) => h("span", { class: "src-dot", style: `background:var(--${a})`, title: AGENT_NAME[a] })))),
        h("td", { class: "r num" }, fmtDur(r.work_seconds)),
        h("td", { class: "r num" }, fmtTokens((r.codex_tokens || 0) + peerTok)),
        h("td", {}, h("span", { class: `state-badge ${r.state}` }, h("i"), t(`state.${r.state}`), r.tests_passed === false ? h("span", { class: "chip bad", style: "margin-left:4px" }, t("res.testsFailed")) : null)));
    }))));
}

async function openDetail(r) {
  const repo = r.project || store.project;
  const d = await api(`/api/history/${r.run_id}` + q({ repo }));
  if (!d.ok) { toast(d.error || t("err.generic"), "bad"); return; }
  const s = d.run;
  document.querySelector(".drawer")?.remove();
  const close = () => drawer.remove();
  const body = h("div", { class: "drawer-body stack" },
    h("p", { style: "margin:0;font-size:var(--fs-14)" }, s.config.task),
    h("div", { class: "panel" }, renderScore(scoreFromSnapshot(s))),
    s.plan ? planCard(s.plan, s.config.mode) : null,
    s.consult ? h("div", { class: "grid2" }, Object.entries(s.consult.agents || {}).map(([a, x]) => consultCard(a, x))) : null,
    s.report ? resultCard(s.report, s, { diffText: s.diff, onExport: async () => {
      const e = await api(`/api/history/${s.id}/export` + q({ repo }), { method: "POST" });
      e.ok ? toast(t("res.exported", { path: e.path })) : toast(e.error, "bad"); } }) : null,
    s.error ? h("div", { class: "callout bad" }, I("alert", "sm"), s.error) : null,
    (s.notes || []).length ? h("div", { class: "callout" }, I("info", "sm"), h("div", {}, s.notes.map((n) => h("div", {}, n)))) : null);
  const drawer = h("aside", { class: "drawer", role: "dialog", "aria-label": t("hist.detail") },
    h("div", { class: "drawer-head" }, h("span", { class: `state-badge ${s.state}` }, h("i"), t(`state.${s.state}`)),
      h("b", { class: "grow ellipsis" }, `${t(`mode.${s.config.mode === "trio" ? "balanced" : s.config.mode}`)} · ${fmtDate(s.started)}`),
      h("button", { class: "btn ghost icon", "aria-label": t("common.close"), onclick: close }, I("x"))),
    body);
  drawer.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  document.body.append(drawer);
  drawer.querySelector("button")?.focus();
}
