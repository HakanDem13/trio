// Trio shell: layout, navigation, agent rail, status bar, command palette, shortcuts, boot.
import { api, h, I, t, kbd, store, set, subscribe, loadLanguage, applyTheme, applyDensity, saveSettings,
  toast, fill, fmtDur, fmtTokens, VERSION, AGENT_NAME, TERMINAL, q } from "./core.js";
import { logoMark } from "./icons.js";
import { attach, approve, cancel, isRunning, refreshProject } from "./runctl.js";
import * as workspace from "./views/workspace.js";
import * as history from "./views/history.js";
import * as analytics from "./views/analytics.js";
import * as memoryView from "./views/memory.js";
import * as agents from "./views/agents.js";
import * as settingsView from "./views/settings.js";

const VIEWS = {
  workspace: { mod: workspace, icon: "workspace", key: "1" },
  history: { mod: history, icon: "history", key: "2" },
  analytics: { mod: analytics, icon: "analytics", key: "3" },
  memory: { mod: memoryView, icon: "memory", key: "4" },
  agents: { mod: agents, icon: "agents", key: "5" },
  settings: { mod: settingsView, icon: "settings", key: "6" },
};

let current = null, projectFilter = "";
const $ = (id) => document.getElementById(id);
const isMac = navigator.platform.toUpperCase().includes("MAC");

// ------------------------------------------------------------------ shell
function shell() {
  const root = h("div", { class: "shell", id: "shell" },
    h("aside", { class: "side", "aria-label": t("nav.aria") },
      h("div", { class: "brand" }, h("span", { html: logoMark(22) }), h("span", { class: "word" }, "trio"), h("span", { class: "ver" }, VERSION)),
      h("div", { class: "scroll" },
        h("button", { class: "newtask", onclick: newTask, title: t("nav.newTask") }, I("plus", "sm"), h("span", {}, t("nav.newTask")), kbd("⌘", "N")),
        h("nav", { class: "nav", id: "nav" }),
        h("section", { class: "projects" },
          h("h3", {}, h("span", {}, t("nav.projects")), h("button", { class: "btn ghost sm icon", "aria-label": t("nav.openProject"), title: t("nav.openProject"), onclick: pickFolder }, I("plus", "sm"))),
          h("div", { class: "search" }, I("search", "sm"), h("input", { id: "proj-search", placeholder: t("nav.searchProjects"), "aria-label": t("nav.searchProjects"),
            oninput: (e) => { projectFilter = e.target.value.toLocaleLowerCase(); renderProjects(); } })),
          h("div", { id: "projects" }))),
      h("div", { class: "side-foot row" },
        h("button", { class: "btn ghost sm icon", "aria-label": t("sc.sidebar"), title: `${t("sc.sidebar")} (⌘B)`, onclick: () => toggleSide() }, I("sidebar", "sm")),
        h("span", { class: "grow" }),
        h("button", { class: "btn ghost sm icon label", id: "theme-btn", "aria-label": t("set.theme"), title: t("set.theme"), onclick: cycleTheme }, I("sun", "sm")))),
    h("main", { class: "main" },
      h("header", { class: "header", id: "header" }),
      h("div", { class: "view", id: "view", tabindex: "-1" })),
    h("aside", { class: "rail", id: "rail", "aria-label": t("rail.aria") },
      h("div", { class: "rail-head" }, h("h2", {}, t("rail.title")), h("span", { class: "grow" }),
        h("button", { class: "btn ghost sm icon", "aria-label": t("sc.rail"), title: `${t("sc.rail")} (⌘⌥B)`, onclick: () => toggleRail() }, I("panelRight", "sm"))),
      h("div", { class: "scroll", id: "rail-body" })),
    h("footer", { class: "status", id: "status", role: "status" }));
  document.body.replaceChildren(root);
  applyLayout();
}

function applyLayout() {
  const sh = $("shell");
  if (!sh) return;
  sh.classList.toggle("no-side", !store.ui.sidebar);
  sh.classList.toggle("no-rail", !store.ui.rail);
  sh.classList.toggle("rail-forced", store.ui.railForced === true);
}
function toggleSide() { store.ui.sidebar = !store.ui.sidebar; persistUi(); applyLayout(); }
function toggleRail() {
  const narrow = window.innerWidth <= 1180;
  if (narrow) { store.ui.railForced = !store.ui.railForced; store.ui.rail = store.ui.railForced; }
  else store.ui.rail = !store.ui.rail;
  persistUi(); applyLayout();
}
function persistUi() { try { localStorage.setItem("trio.ui", JSON.stringify({ sidebar: store.ui.sidebar, rail: store.ui.rail })); } catch (_) {} }

function renderNav() {
  const nav = $("nav");
  if (!nav) return;
  fill(nav, ...Object.entries(VIEWS).map(([k, v]) => h("button", { "aria-current": store.view === k ? "page" : null, onclick: () => go(k), title: t(`nav.${k}`) },
    I(v.icon, "sm"), h("span", { class: "label" }, t(`nav.${k}`)), kbd("⌘", v.key))));
}

function renderProjects() {
  const box = $("projects");
  if (!box) return;
  const items = (store.projects || []).filter((p) => !projectFilter || p.path.toLocaleLowerCase().includes(projectFilter));
  if (!items.length) { box.replaceChildren(h("div", { class: "faint", style: "padding:4px 8px;font-size:var(--fs-12)" }, store.projects.length ? t("nav.noMatch") : t("nav.noProjects"))); return; }
  fill(box, ...items.map((p) => h("div", { class: "proj", role: "button", tabindex: "0", "aria-current": String(p.path === store.project), title: p.path,
    onclick: () => openProject(p.path), onkeydown: (e) => e.key === "Enter" && openProject(p.path) },
    I("folder", "sm"), h("span", { class: "name ellipsis grow" }, p.name),
    h("button", { class: `pin${p.pinned ? " on" : ""}`, "aria-label": p.pinned ? t("nav.unpin") : t("nav.pin"), title: p.pinned ? t("nav.unpin") : t("nav.pin"),
      onclick: async (e) => { e.stopPropagation(); await api("/api/projects/pin", { method: "POST", body: { repo: p.path, pinned: !p.pinned } }); await loadProjects(); } }, I("pin", "sm")))));
}

function renderHeader() {
  const hd = $("header");
  if (!hd) return;
  const info = store.projectInfo;
  fill(hd, 
    store.project ? h("div", { class: "row grow", style: "min-width:0" },
      h("span", { class: "title ellipsis" }, info?.name || store.project.split("/").pop()),
      h("span", { class: "path ellipsis", title: store.project }, store.project.replace(/^\/Users\/[^/]+/, "~")),
      info?.branch ? h("span", { class: "chip" }, I("branch", "sm"), info.branch) : info && !info.is_git ? h("span", { class: "chip warn" }, t("hdr.noGit")) : null,
      info?.agents_md ? h("span", { class: "chip", title: t("hdr.agentsMdHelp") }, I("file", "sm"), "AGENTS.md") : null,
      info?.memory?.count ? h("span", { class: "chip", title: t("hdr.memoryHelp") }, I("memory", "sm"), t("hdr.memory", { n: info.memory.count })) : null)
      : h("span", { class: "title grow" }, t(`nav.${store.view}`)),
    h("button", { class: "btn sm", onclick: openPalette, "aria-label": t("sc.palette") }, I("command", "sm"), h("span", { class: "label" }, t("hdr.commands")), kbd("⌘", "K")),
    !store.ui.rail ? h("button", { class: "btn ghost sm icon", "aria-label": t("sc.rail"), onclick: toggleRail }, I("panelRight", "sm")) : null);
}

// ------------------------------------------------------------------ rail
function codexSeconds() {
  let sec = 0, open = null;
  for (const ev of store.runEvents || []) {
    if (ev.kind !== "state") continue;
    if (open != null) { sec += ev.ts - open; open = null; }
    if (ev.state === "planning" || ev.state === "implementing") open = ev.ts;
  }
  if (open != null) sec += Date.now() / 1000 - open;
  return sec;
}

function renderRail() {
  const body = $("rail-body");
  if (!body) return;
  const run = store.run, s = store.settings || {};
  const prof = (store.profiles || {})[(s.execution || {}).default_profile || "default"] || {};
  const roles = { codex: t("agents.roleLead"), claude: prof.claude_role, gemini: prof.gemini_role };
  const cards = ["codex", "claude", "gemini"].map((k) => {
    const p = (store.providers || {})[k] || {};
    const enabled = k === "codex" || s.agents?.[k]?.enabled !== false;
    const working = run && run.working && run.working.has(k);
    let state;
    if (!p.installed) state = t("acct.notInstalled");
    else if (!p.signed_in) state = t("acct.signedOut");
    else if (!enabled) state = t("agents.disabled");
    else if (working) state = k === "codex" ? (run.state === "planning" ? t("rail.planning") : t("rail.implementing")) : t("rail.reviewing");
    else if (run && run.state === "awaiting_approval") state = t("rail.waitingYou");
    else if (run && run.plan && !TERMINAL.includes(run.state) && k !== "codex" && !(run.plan.consult_agents || []).includes(k)) state = t("rail.notNeeded");
    else state = t("rail.idle");
    const consult = run?.consult?.agents?.[k];
    const tok = run ? run.tokens[k] : null;
    const sec = k === "codex" ? (run ? codexSeconds() : null) : consult?.duration_seconds;
    return h("div", { class: `agent ${k}${working ? " working" : ""}${!enabled || !p.signed_in ? " off" : ""}` },
      h("div", { class: "top" }, h("span", { class: `mark ${k}` }, AGENT_NAME[k][0]), h("span", { class: "name grow" }, AGENT_NAME[k]),
        k === "codex" ? h("span", { class: "chip agent-codex", style: "height:18px" }, t("agents.leadBadge")) :
          h("label", { class: "switch", title: enabled ? t("agents.enabled") : t("agents.disabled") },
            h("input", { type: "checkbox", role: "switch", checked: enabled, "aria-label": `${AGENT_NAME[k]} ${t("agents.enabled")}`,
              onchange: (e) => saveSettings({ agents: { [k]: { enabled: e.target.checked } } }) }), h("span", { class: "track" }))),
      h("div", { class: "role ellipsis", title: roles[k] || "" }, roles[k] || ""),
      h("div", { class: "state" }, h("span", { class: "pulse" }), h("span", { class: "grow" }, state),
        p.signed_in ? I("check", "sm") : I("alert", "sm")),
      run ? h("dl", { class: "metrics" },
        h("dt", {}, t("rail.tokens")), h("dd", { class: "num" }, fmtTokens(tok)),
        h("dt", {}, t("rail.time")), h("dd", { class: "num" }, fmtDur(sec))) : null);
  });
  fill(body, ...cards,
    h("div", { class: "agent planned" }, h("div", { class: "top" }, h("span", { class: "mark local" }, "L"), h("span", { class: "name grow" }, t("agents.local")), h("span", { class: "tag-planned" }, t("common.planned")))),
    h("p", { class: "faint", style: "font-size:var(--fs-11);margin:4px 2px" }, I("info", "sm"), " ", t("rail.note")));
}

// ------------------------------------------------------------------ status bar
function renderStatus() {
  const st = $("status");
  if (!st) return;
  const run = store.run, info = store.projectInfo;
  const total = run ? Object.values(run.tokens).reduce((a, b) => a + (b || 0), 0) : null;
  const statusText = !run ? t("status.ready") : t(`state.${run.state}`);
  fill(st, 
    h("span", { class: "it" }, I("folder", "sm"), store.project ? store.project.split("/").pop() : t("status.noProject")),
    info?.branch ? h("span", { class: "it" }, I("branch", "sm"), info.branch) : null,
    h("span", { class: "it", title: t("status.agents") }, h("span", { class: "dots" }, ["codex", "claude", "gemini"].map((a) =>
      h("i", { class: `${a}${run && run.working.has(a) ? " on" : ""}`, title: AGENT_NAME[a] })))),
    run ? h("span", { class: "it num" }, I("clock", "sm"), fmtDur((run.finished || Date.now() / 1000) - run.started)) : null,
    run ? h("span", { class: "it num", title: t("src.local") }, I("token", "sm"), `${fmtTokens(total)} ${t("unit.tokens")}`) : null,
    h("span", { class: "right" }, h("span", { class: "it" }, statusText), h("span", { class: "it" }, `Trio ${VERSION}`)));
}

// ------------------------------------------------------------------ navigation
export function go(view) {
  if (!VIEWS[view]) return;
  if (current && current.unmount) current.unmount();
  set({ view });
  current = VIEWS[view].mod;
  const el = $("view");
  el.scrollTop = 0;
  current.mount(el);
  renderNav(); renderHeader();
  try { localStorage.setItem("trio.view", view); } catch (_) {}
}

export async function openProject(path) {
  set({ project: path, projectInfo: null });
  try { localStorage.setItem("trio.project", path); } catch (_) {}
  await refreshProject();
  renderProjects(); renderHeader(); renderStatus();
  const active = store.projectInfo?.active_run;
  if (active && (!store.run || store.run.id !== active)) attach(active);
  else if (!active && store.run && store.run.id && TERMINAL.includes(store.run.state)) set({ run: null, runEvents: [] });
  if (current && store.view !== "workspace" && current.mount) go(store.view);
}

export async function pickFolder() {
  const r = await api("/api/pick-folder", { method: "POST" });
  if (r.ok) { await api("/api/projects/pin", { method: "POST", body: { repo: r.path, pinned: false } }); await loadProjects(r.path); await openProject(r.path); go("workspace"); }
  else if (r.error && r.error !== "iptal edildi") {
    const path = window.prompt(t("nav.pathPrompt"));
    if (path) { const info = await api("/api/project" + q({ repo: path })); if (info.ok) { await openProject(info.repo); go("workspace"); } else toast(info.error, "bad"); }
  }
}

function newTask() {
  go("workspace");
  setTimeout(() => $("task-input")?.focus(), 30);
}

async function loadProjects(ensure) {
  const r = await api("/api/projects");
  let projects = r.projects || [];
  if (ensure && !projects.some((p) => p.path === ensure)) projects = [{ path: ensure, name: ensure.split("/").pop(), pinned: false }, ...projects];
  set({ projects });
  renderProjects();
}

export async function refreshProviders() {
  const r = await api("/api/status");
  set({ providers: Object.fromEntries((r.providers || []).map((p) => [p.key, p])) });
}

export async function setLanguage(lang) {
  await loadLanguage(lang);
  shell(); renderNav(); renderProjects(); renderHeader(); renderRail(); renderStatus(); updateThemeBtn();
  current = null; go(store.view);
}

function cycleTheme() {
  const order = ["system", "light", "dark"];
  const pref = order[(order.indexOf(store.settings.appearance.theme) + 1) % 3];
  applyTheme(pref); saveSettings({ appearance: { theme: pref } }); updateThemeBtn();
  toast(t("set.themeNow", { theme: t(`set.theme${pref[0].toUpperCase()}${pref.slice(1)}`) }));
}
function updateThemeBtn() {
  const b = $("theme-btn");
  if (!b || !store.settings) return;
  const pref = store.settings.appearance.theme;
  b.replaceChildren(I(pref === "dark" ? "moon" : pref === "light" ? "sun" : "monitor", "sm"));
}

// ------------------------------------------------------------------ command palette
function commands() {
  const c = [
    { g: t("pal.actions"), label: t("nav.newTask"), icon: "plus", keys: ["⌘", "N"], run: newTask },
    { g: t("pal.actions"), label: t("nav.openProject"), icon: "folder", keys: ["⌘", "O"], run: pickFolder },
  ];
  if (store.run && store.run.state === "awaiting_approval") {
    c.unshift({ g: t("pal.run"), label: t("gate.approve"), icon: "check", keys: ["⌘", "↵"], run: () => approve("") });
    c.unshift({ g: t("pal.run"), label: t("gate.reject"), icon: "x", run: () => import("./runctl.js").then((m) => m.reject("")) });
  }
  if (isRunning()) c.unshift({ g: t("pal.run"), label: t("ws.cancel"), icon: "stop", keys: ["⌘", "."], run: cancel });
  for (const [k, v] of Object.entries(VIEWS)) c.push({ g: t("pal.go"), label: t(`nav.${k}`), icon: v.icon, keys: ["⌘", v.key], run: () => go(k) });
  for (const m of ["solo", "eco", "balanced", "pro"]) c.push({ g: t("pal.mode"), label: t("pal.setMode", { mode: t(`mode.${m}`) }), icon: { solo: "person", eco: "leaf", balanced: "scale", pro: "diamond" }[m],
    run: () => saveSettings({ execution: { default_mode: m } }).then(() => { toast(t("pal.modeSet", { mode: t(`mode.${m}`) })); if (store.view === "workspace") go("workspace"); }) });
  for (const th of ["system", "light", "dark"]) c.push({ g: t("pal.appearance"), label: t("pal.theme", { theme: t(`set.theme${th[0].toUpperCase()}${th.slice(1)}`) }), icon: th === "dark" ? "moon" : th === "light" ? "sun" : "monitor",
    run: () => { applyTheme(th); saveSettings({ appearance: { theme: th } }); updateThemeBtn(); } });
  c.push({ g: t("pal.appearance"), label: t("sc.sidebar"), icon: "sidebar", keys: ["⌘", "B"], run: toggleSide });
  c.push({ g: t("pal.appearance"), label: t("sc.rail"), icon: "panelRight", keys: ["⌘", "⌥", "B"], run: toggleRail });
  c.push({ g: t("pal.appearance"), label: store.settings?.language === "tr" ? "Switch to English" : "Türkçeye geç", icon: "globe",
    run: async () => { const l = store.settings.language === "tr" ? "en" : "tr"; await saveSettings({ language: l }); await setLanguage(l); } });
  for (const p of store.projects || []) c.push({ g: t("pal.projects"), label: p.name, sub: p.path.replace(/^\/Users\/[^/]+/, "~"), icon: "folder", run: () => openProject(p.path).then(() => go("workspace")) });
  c.push({ g: t("pal.actions"), label: t("acct.refresh"), icon: "refresh", run: () => refreshProviders().then(() => toast(t("acct.refreshed"))) });
  return c;
}

export function openPalette() {
  if (document.querySelector(".overlay.pal")) return;
  const prevFocus = document.activeElement;
  const all = commands();
  let sel = 0, shown = all;
  const input = h("input", { placeholder: t("pal.ph"), "aria-label": t("pal.ph"), role: "combobox", "aria-expanded": "true", "aria-controls": "pal-list", autocomplete: "off" });
  const list = h("div", { class: "list", id: "pal-list", role: "listbox" });
  const close = () => { ov.remove(); prevFocus?.focus?.(); };
  const draw = () => {
    const ql = input.value.toLocaleLowerCase().trim();
    shown = !ql ? all : all.filter((c) => (c.label + " " + (c.sub || "") + " " + c.g).toLocaleLowerCase().includes(ql));
    sel = Math.min(sel, Math.max(shown.length - 1, 0));
    list.replaceChildren();
    if (!shown.length) { list.append(h("div", { class: "none" }, t("pal.none"))); return; }
    let lastG = null;
    shown.forEach((c, i) => {
      if (c.g !== lastG) { list.append(h("div", { class: "group" }, c.g)); lastG = c.g; }
      list.append(h("div", { class: "opt", role: "option", id: `pal-${i}`, "aria-selected": String(i === sel), onmousemove: () => { if (sel !== i) { sel = i; draw(); } },
        onclick: () => { close(); c.run(); } }, I(c.icon || "chevron", "sm"), h("span", { class: "grow ellipsis" }, c.label, c.sub ? h("span", { class: "faint" }, "  " + c.sub) : null), c.keys ? kbd(...c.keys) : null));
    });
    input.setAttribute("aria-activedescendant", `pal-${sel}`);
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  };
  input.addEventListener("input", () => { sel = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, shown.length - 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    else if (e.key === "Enter" && shown[sel]) { e.preventDefault(); const c = shown[sel]; close(); c.run(); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  });
  const ov = h("div", { class: "overlay pal", onmousedown: (e) => e.target === ov && close() },
    h("div", { class: "palette", role: "dialog", "aria-modal": "true", "aria-label": t("sc.palette") }, input, list));
  document.body.append(ov);
  draw(); input.focus();
}

// ------------------------------------------------------------------ shortcuts
function onKey(e) {
  const mod = isMac ? e.metaKey : e.ctrlKey;
  if (e.key === "Escape") { document.querySelector(".drawer")?.remove(); document.querySelectorAll(".menu").forEach((m) => m.remove()); return; }
  if (!mod) return;
  const k = e.key.toLowerCase();
  if (k === "k") { e.preventDefault(); openPalette(); }
  else if (k === "n") { e.preventDefault(); newTask(); }
  else if (k === "o") { e.preventDefault(); pickFolder(); }
  else if (k === "b" && e.altKey) { e.preventDefault(); toggleRail(); }
  else if (k === "b" || e.code === "KeyB") { e.preventDefault(); e.altKey ? toggleRail() : toggleSide(); }
  else if (k === ".") { if (isRunning()) { e.preventDefault(); cancel(); } }
  else if (k === "enter") {
    e.preventDefault();
    if (store.run && store.run.state === "awaiting_approval") { const note = document.querySelector(".gate textarea")?.value || ""; approve(note); }
    else if (store.view === "workspace") workspace.submit();
  }
  else if (/^[1-6]$/.test(e.key)) { const v = Object.entries(VIEWS).find(([, x]) => x.key === e.key); if (v) { e.preventDefault(); go(v[0]); } }
}

// ------------------------------------------------------------------ boot
async function boot() {
  const pref = document.documentElement.dataset.themePref || "system";
  applyTheme(pref);
  const s = await api("/api/settings");
  const settings = s.settings;
  applyTheme(settings.appearance.theme); applyDensity(settings.appearance.density);
  await loadLanguage(settings.language);
  let ui = {};
  try { ui = JSON.parse(localStorage.getItem("trio.ui") || "{}"); } catch (_) {}
  set({ settings, ui: { sidebar: ui.sidebar !== false, rail: ui.rail !== false } });
  shell(); updateThemeBtn();
  const [profiles] = await Promise.all([api("/api/profiles"), refreshProviders(), loadProjects()]);
  set({ profiles: profiles.profiles || {} });
  let last = null;
  try { last = localStorage.getItem("trio.project"); } catch (_) {}
  const startProject = (store.projects.find((p) => p.path === last) || store.projects[0] || {}).path;
  if (startProject) await openProject(startProject);
  let view = "workspace";
  try { view = localStorage.getItem("trio.view") || "workspace"; } catch (_) {}
  go(VIEWS[view] ? view : "workspace");
  renderRail(); renderStatus();
  subscribe((st, patch) => {
    if ("run" in patch || "providers" in patch || "settings" in patch || "profiles" in patch) renderRail();
    if ("run" in patch || "projectInfo" in patch || "project" in patch) renderStatus();
    if ("projectInfo" in patch) renderHeader();
    if ("projects" in patch) renderProjects();
    if (("providers" in patch || "settings" in patch) && store.view === "agents") agents.rerender();
  });
  setInterval(() => { if (isRunning()) { renderStatus(); renderRail(); } }, 1000);
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", applyLayout);
}

boot().catch((e) => {
  console.error(e);
  document.body.replaceChildren(h("div", { class: "empty", style: "height:100vh" }, h("h2", {}, "Trio"), h("p", {}, String(e))));
});
