// Settings: persisted server-side in ~/.config/trio/settings.json.
import { api, h, I, t, store, toggle, segmented, saveSettings, applyTheme, applyDensity, kbd, VERSION } from "../core.js";
import { setLanguage, go } from "../app.js";

let root = null, section = "general", meta = null;
const SECTIONS = ["general", "appearance", "execution", "resources", "memory", "shortcuts", "advanced"];

export async function mount(el) { root = el; meta = await api("/api/settings"); render(); }
export function unmount() { root = null; }

function render() {
  if (!root) return;
  const s = store.settings;
  const body = {
    general: () => [
      row(t("set.language"), t("set.languageHelp"), segmented([{ value: "tr", label: "Türkçe" }, { value: "en", label: "English" }], s.language,
        async (v) => { await saveSettings({ language: v }); await setLanguage(v); })),
      row(t("set.notifications"), t("set.notificationsHelp"), toggle({ checked: s.notifications.enabled, onchange: (v) => saveSettings({ notifications: { enabled: v } }) })),
      row(t("set.accounts"), t("set.accountsHelp"), h("button", { class: "btn sm", onclick: () => go("agents") }, I("agents", "sm"), t("set.openAgents"))),
    ],
    appearance: () => [
      row(t("set.theme"), t("set.themeHelp"), segmented([
        { value: "system", label: t("set.themeSystem"), icon: "monitor" }, { value: "light", label: t("set.themeLight"), icon: "sun" }, { value: "dark", label: t("set.themeDark"), icon: "moon" }],
        s.appearance.theme, async (v) => { applyTheme(v); await saveSettings({ appearance: { theme: v } }); render(); })),
      row(t("set.density"), t("set.densityHelp"), segmented([{ value: "comfortable", label: t("set.densityComfortable") }, { value: "compact", label: t("set.densityCompact") }],
        s.appearance.density, async (v) => { applyDensity(v); await saveSettings({ appearance: { density: v } }); render(); })),
    ],
    execution: () => [
      row(t("set.defaultMode"), t("set.defaultModeHelp"), h("select", { class: "select", style: "width:auto", onchange: (e) => saveSettings({ execution: { default_mode: e.target.value } }) },
        ["solo", "eco", "balanced", "pro"].map((m) => h("option", { value: m, selected: s.execution.default_mode === m }, t(`mode.${m}`))))),
      row(t("set.approval"), t("set.approvalHelp"), toggle({ checked: s.execution.require_approval, onchange: (v) => saveSettings({ execution: { require_approval: v } }) })),
      row(t("set.network"), t("set.networkHelp"), toggle({ checked: s.execution.network, onchange: (v) => saveSettings({ execution: { network: v } }) })),
      row(t("set.profile"), t("set.profileHelp"), h("select", { class: "select", style: "width:auto", onchange: (e) => saveSettings({ execution: { default_profile: e.target.value } }) },
        Object.keys(store.profiles || { default: 1 }).map((p) => h("option", { value: p, selected: s.execution.default_profile === p }, p)))),
      row(t("set.lead"), t("set.leadHelp"), h("span", { class: "chip agent-codex" }, "Codex")),
    ],
    resources: () => [
      row(t("set.budget"), t("set.budgetHelp"), h("input", { class: "input num", type: "number", min: 0, step: 1000, style: "width:140px", value: s.budgets.warn_tokens_per_run,
        onchange: (e) => saveSettings({ budgets: { warn_tokens_per_run: Math.max(0, parseInt(e.target.value || "0", 10)) } }) })),
      h("div", { class: "setting" }, h("div", { class: "callout", style: "grid-column:1/-1" }, I("info", "sm"), t("set.quotaNote"))),
    ],
    memory: () => [
      row(t("set.memInject"), t("set.memInjectHelp"), toggle({ checked: s.memory.inject, onchange: (v) => saveSettings({ memory: { inject: v } }) })),
      row(t("set.memCapture"), t("set.memCaptureHelp"), toggle({ checked: s.memory.auto_capture, onchange: (v) => saveSettings({ memory: { auto_capture: v } }) })),
      row(t("set.memOpen"), t("set.memOpenHelp"), h("button", { class: "btn sm", onclick: () => go("memory") }, I("memory", "sm"), t("nav.memory"))),
    ],
    shortcuts: () => [h("div", { class: "panel-body" }, h("div", { class: "shortcut-list" },
      [["⌘", "K", t("sc.palette")], ["⌘", "N", t("sc.newTask")], ["⌘", "↵", t("sc.startApprove")], ["⌘", ".", t("sc.cancel")], ["⌘", "O", t("sc.open")],
       ["⌘", "B", t("sc.sidebar")], ["⌘", "⌥", "B", t("sc.rail")], ["⌘", "1–6", t("sc.views")], ["Esc", t("sc.close")]].map((r) =>
        [h("span", {}, r[r.length - 1]), kbd(...r.slice(0, -1))]).flat()))],
    advanced: () => [
      row(t("set.settingsFile"), t("set.settingsFileHelp"), h("code", { class: "mono", style: "user-select:all" }, meta?.path || "")),
      row(t("set.stateDir"), t("set.stateDirHelp"), h("code", { class: "mono", style: "user-select:all" }, store.projectInfo?.metrics_dir || "~/.local/state/peers-mcp")),
      row(t("set.version"), "", h("code", { class: "mono" }, `Trio ${VERSION}`)),
    ],
  };
  root.replaceChildren(h("div", { class: "view-inner" },
    h("h1", {}, t("set.title")), h("p", { class: "lede" }, t("set.lede")),
    h("div", { class: "settings" },
      h("nav", { "aria-label": t("set.title") }, SECTIONS.map((k) => h("button", { "aria-current": String(section === k), onclick: () => { section = k; render(); } }, t(`set.s.${k}`)))),
      h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, t(`set.s.${section}`))), ...body[section]()))));
}

function row(title, help, control) {
  return h("div", { class: "setting" }, h("div", {}, h("div", { class: "t" }, title), help ? h("div", { class: "d" }, help) : null), control);
}
