// Workspace: compose a task, watch the orchestration live, approve, read the result.
import { api, h, I, t, kbd, toggle, segmented, store, subscribe, toast, fill, fmtDur, TERMINAL, q } from "../core.js";
import { startRun, approve, reject, cancel, isRunning } from "../runctl.js";
import { scoreFromEvents, renderScore, steps, planCard, consultCard, gateCard, activityCard, resultCard } from "../run-render.js";
import { pickFolder } from "../app.js";

const MODE_META = {
  solo: { icon: "person" }, eco: { icon: "leaf" }, balanced: { icon: "scale" }, pro: { icon: "diamond" },
};
const PLANNED = [["council", "council"], ["overnight", "night"], ["local", "chip"]];

let draft = { task: "", mode: null, files: [], label: "", approval: null, network: null, profile: null };
let root = null, unsub = null, tick = null;
let boxes = {};
let gateShownFor = null;

export function mount(el) {
  root = el;
  render();
  unsub = subscribe((s, patch) => {
    if ("run" in patch || "runEvents" in patch) updateRun(patch.lastEvent);
    if ("projectInfo" in patch || "settings" in patch || "providers" in patch || "project" in patch) render();
  });
  tick = setInterval(() => { if (isRunning()) drawScore(); }, 1000);
}
export function unmount() { unsub && unsub(); clearInterval(tick); root = null; boxes = {}; gateShownFor = null; }

function defaults() {
  const ex = (store.settings || {}).execution || {};
  return {
    mode: draft.mode || ex.default_mode || "balanced",
    approval: draft.approval ?? ex.require_approval ?? true,
    network: draft.network ?? ex.network ?? false,
    profile: draft.profile || ex.default_profile || "default",
  };
}

function render() {
  if (!root) return;
  const inner = h("div", { class: "view-inner" });
  if (!store.project) inner.append(noProject());
  else {
    inner.append(composer());
    boxes = {
      steps: h("div", { class: "row", style: "justify-content:space-between;margin-top:22px" }),
      score: h("div", { class: "panel", style: "margin-top:10px" }),
      feed: h("div", { class: "feed" }),
      plan: h("div"), consult: h("div", { class: "grid2" }), activity: h("div"), result: h("div"), gate: h("div"),
    };
    boxes.feed.append(boxes.plan, boxes.consult, boxes.activity, boxes.result);
    const runArea = h("section", { id: "run-area", "aria-label": t("ws.runArea") }, boxes.steps, boxes.score, boxes.feed, boxes.gate);
    inner.append(runArea);
    gateShownFor = null;
    updateRun();
  }
  root.replaceChildren(inner);
}

function noProject() {
  const prov = Object.values(store.providers || {});
  return h("div", { class: "empty", style: "padding-top:9vh" },
    h("div", { class: "glyph", html: '<svg width="56" height="56" viewBox="0 0 24 24"><path d="M10.4 8.6 7 15.4M13.6 8.6l3.4 6.8M8 17.5h8" stroke="var(--line-strong)" stroke-width="1.2" stroke-linecap="round" fill="none"/><circle cx="12" cy="6" r="3.4" fill="var(--codex)"/><circle cx="5.5" cy="17.5" r="2.6" fill="var(--claude)"/><circle cx="18.5" cy="17.5" r="2.6" fill="var(--gemini)"/></svg>' }),
    h("h2", {}, t("ws.emptyTitle")),
    h("p", {}, t("ws.emptyBody")),
    h("div", { class: "row", style: "margin-top:6px" },
      h("button", { class: "btn primary", onclick: pickFolder }, I("folder", "sm"), t("ws.pickProject"), kbd("⌘", "O"))),
    prov.length ? h("div", { class: "row wrap", style: "margin-top:14px;justify-content:center" }, prov.map((p) =>
      h("span", { class: `chip ${p.signed_in ? "ok" : "bad"}` }, h("span", { class: "src-dot", style: `background:var(--${p.key})` }),
        `${p.title}: ${p.signed_in ? t("acct.signedIn") : p.installed ? t("acct.signedOut") : t("acct.notInstalled")}`))) : null);
}

function composer() {
  const d = defaults();
  const ta = h("textarea", { id: "task-input", rows: 3, placeholder: t("ws.taskPh"), "aria-label": t("ws.task") });
  ta.value = draft.task;
  const grow = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 280) + "px"; };
  ta.addEventListener("input", () => { draft.task = ta.value; grow(); updateStart(); });
  setTimeout(grow, 0);

  const files = h("div", { class: "files" }, draft.files.map((f, i) =>
    h("span", { class: "chip mono" }, I("file", "sm"), f,
      h("button", { class: "btn ghost sm icon", "aria-label": t("ws.removeFile", { f }), onclick: () => { draft.files.splice(i, 1); render(); } }, I("x", "sm")))));

  const modes = Object.keys(MODE_META).map((m) => ({ value: m, label: t(`mode.${m}`), icon: MODE_META[m].icon, title: t(`mode.${m}.d`) }));
  const modeSeg = segmented(modes, d.mode, (m) => { draft.mode = m; render(); }, t("ws.mode"));

  const moreBtn = h("button", { class: "btn ghost sm", "aria-haspopup": "menu", onclick: (e) => plannedMenu(e.currentTarget) }, t("ws.moreModes"), I("chevronDown", "sm"));
  const profiles = Object.keys(store.profiles || { default: 1 });
  const profileSel = h("select", { class: "select", style: "width:auto;min-height:28px;height:28px;padding-top:2px;padding-bottom:2px", "aria-label": t("ws.profile"),
    onchange: (e) => { draft.profile = e.target.value; } },
    profiles.map((p) => h("option", { value: p, selected: p === d.profile }, p === "default" ? t("ws.profileDefault") : p)));

  const start = h("button", { class: "btn primary", id: "start-btn", onclick: submit }, I("play", "sm"), t("ws.start"), kbd("⌘", "↵"));
  const label = h("input", { class: "input", style: "width:150px;min-height:26px;height:26px", placeholder: t("ws.labelPh"), "aria-label": t("ws.label"),
    value: draft.label, oninput: (e) => { draft.label = e.target.value; } });

  const box = h("div", { class: "composer" },
    ta, draft.files.length ? files : null,
    h("div", { class: "mode-hint", id: "mode-hint" }, t(`mode.${d.mode}.d`)),
    h("div", { class: "bar" },
      modeSeg, moreBtn,
      h("button", { class: "btn ghost sm", onclick: addFiles, title: t("ws.addFilesTitle") }, I("file", "sm"), t("ws.addFiles")),
      h("div", { class: "grow" }),
      start),
    h("div", { class: "opts" },
      toggle({ checked: d.approval, label: t("ws.requireApproval"), onchange: (v) => { draft.approval = v; } }),
      toggle({ checked: d.network, label: t("ws.network"), onchange: (v) => { draft.network = v; } }),
      h("span", { class: "row" }, profileSel),
      h("span", { class: "row" }, label),
      h("span", { class: "grow" }),
      h("span", { class: "faint", id: "start-hint" })));
  setTimeout(updateStart, 0);
  return box;
}

function plannedMenu(anchor) {
  document.querySelectorAll(".menu").forEach((m) => m.remove());
  const r = anchor.getBoundingClientRect();
  const menu = h("div", { class: "menu", role: "menu", style: `left:${r.left}px;top:${r.bottom + 6}px;position:fixed` },
    PLANNED.map(([m, ic]) => h("button", { role: "menuitem", disabled: true },
      I(ic), h("span", {}, h("span", { class: "t" }, t(`mode.${m}`), " ", h("span", { class: "tag-planned" }, t("common.planned"))), h("span", { class: "d" }, t(`mode.${m}.d`))))));
  document.body.append(menu);
  const close = (e) => { if (!menu.contains(e.target)) { menu.remove(); document.removeEventListener("mousedown", close); } };
  setTimeout(() => document.addEventListener("mousedown", close), 0);
  menu.addEventListener("keydown", (e) => { if (e.key === "Escape") menu.remove(); });
}

async function addFiles() {
  const r = await api("/api/pick-files" + q({ repo: store.project }), { method: "POST" });
  if (!r.ok) { if (r.error !== "iptal edildi") toast(r.error, "bad"); return; }
  for (const p of r.paths) if (!draft.files.includes(p)) draft.files.push(p);
  render();
}

function blockers() {
  const out = [];
  if (!store.providers.codex?.signed_in) out.push(t("ws.needCodex"));
  if (!draft.task.trim()) out.push(t("ws.needTask"));
  if (isRunning()) out.push(t("ws.busy"));
  return out;
}
function updateStart() {
  const b = blockers();
  const btn = document.getElementById("start-btn");
  if (btn) btn.disabled = b.length > 0;
  const hint = document.getElementById("start-hint");
  if (hint) hint.textContent = b.join(" ");
}

export async function submit() {
  if (blockers().length) return;
  const d = defaults();
  const s = store.settings || {};
  const agents = ["claude", "gemini"].filter((a) => s.agents?.[a]?.enabled !== false);
  const id = await startRun({ repo: store.project, task: draft.task.trim(), mode: d.mode, profile: d.profile,
    auto_approve: !d.approval, network: d.network, label: draft.label.trim(), agents, focus_files: draft.files });
  if (id) { updateStart(); document.getElementById("run-area")?.scrollIntoView({ block: "start", behavior: "smooth" }); }
}

// ------------------------------------------------------------------ live run
function drawScore() {
  if (!boxes.score || !store.run) return;
  const m = scoreFromEvents(store.runEvents, Date.now() / 1000);
  boxes.score.replaceChildren(renderScore(m, { live: isRunning() }));
}

function updateRun(ev) {
  const run = store.run;
  if (!boxes.steps) return;
  updateStart();
  if (!run || (store.project && run && store.runEvents.length === 0 && run.state === "queued")) {
    boxes.score.classList.toggle("hidden", !run);
  }
  if (!run) { fill(boxes.steps, ); boxes.score.classList.add("hidden"); return; }
  boxes.score.classList.remove("hidden");
  fill(boxes.steps, 
    steps(run.state, { consulted: run.consulted, autoApproved: run.autoApproved }),
    h("div", { class: "row" },
      run.state && TERMINAL.includes(run.state) ? h("span", { class: `chip ${run.state === "done" ? "ok" : run.state === "failed" ? "bad" : "warn"}` }, t(`state.${run.state}`))
        : h("span", { class: "chip" }, fmtDur(Date.now() / 1000 - run.started)),
      isRunning() ? h("button", { class: "btn sm danger", onclick: cancel, title: t("ws.cancelTitle") }, I("stop", "sm"), t("ws.cancel"), kbd("⌘", ".")) : null));
  drawScore();

  const kind = ev?.kind;
  if (!ev || kind === "plan" || kind === "state") boxes.plan.replaceChildren(run.plan || run.state === "planning" ? planCard(run.plan, run.mode) : "");
  if (!ev || kind === "consult" || kind === "state") {
    const chosen = (run.plan && run.plan.consult_agents) || [];
    if (run.state === "consulting") boxes.consult.replaceChildren(...chosen.map((a) => consultCard(a, null, { pending: true })));
    else if (run.consult) boxes.consult.replaceChildren(...Object.entries(run.consult.agents || {}).map(([a, r]) => consultCard(a, r)).filter(Boolean));
    else boxes.consult.replaceChildren();
  }
  if (!ev || kind?.startsWith("codex_") || ["note", "checkpoint", "memory_used", "memory_captured", "consult", "warning"].includes(kind)) {
    boxes.activity.replaceChildren(activityCard(store.runEvents) || "");
  }
  if (run.state === "awaiting_approval") {
    if (gateShownFor !== run.id) {
      gateShownFor = run.id;
      boxes.gate.replaceChildren(gateCard({ preexisting: run.preexisting, onApprove: approve, onReject: reject }));
      setTimeout(() => document.getElementById("approve-btn")?.focus(), 50);
    }
  } else if (gateShownFor) { gateShownFor = null; boxes.gate.replaceChildren(); }

  if (kind === "report" || (!ev && run.report)) renderResult(run);
  if (run.state === "failed" && (kind === "state" || !ev)) boxes.result.replaceChildren(h("div", { class: "callout bad" }, I("alert", "sm"), h("div", {}, h("b", {}, t("state.failed") + ": "), run.error || "")));
  if ((run.state === "rejected" || run.state === "cancelled") && (kind === "state" || !ev))
    boxes.result.replaceChildren(h("div", { class: "callout warn" }, I("info", "sm"), t(`ws.${run.state}Help`)));
}

async function renderResult(run) {
  const snap = await api(`/api/runs/${run.id}`);
  const s = snap.id ? snap : { ...run };
  boxes.result.replaceChildren(resultCard(run.report, s, {
    onDiff: async () => (await api(`/api/runs/${run.id}/diff`)).diff || "",
    onExport: async () => {
      const r = await api(`/api/history/${run.id}/export` + q({ repo: store.project }), { method: "POST" });
      r.ok ? toast(t("res.exported", { path: r.path })) : toast(r.error, "bad");
    },
  }));
}
