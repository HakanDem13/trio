// Agents: accounts, roles, enable/disable, lead agent, provider-reported quota.
import { api, h, I, t, store, toast, toggle, saveSettings, AGENT_NAME } from "../core.js";
import { refreshProviders } from "../app.js";

let root = null, quotas = {};

export function mount(el) { root = el; render(); }
export function unmount() { root = null; }
export function rerender() { if (root) render(); }

function render() {
  if (!root) return;
  const s = store.settings || {};
  const prof = (store.profiles || {})[(s.execution || {}).default_profile || "default"] || {};
  const roles = { codex: t("agents.roleLead"), claude: prof.claude_role, gemini: prof.gemini_role };
  const inner = h("div", { class: "view-inner" },
    h("div", { class: "row", style: "align-items:flex-start" },
      h("div", { class: "grow" }, h("h1", {}, t("agents.title")), h("p", { class: "lede" }, t("agents.lede"))),
      h("button", { class: "btn sm", onclick: async () => { await refreshProviders(); render(); } }, I("refresh", "sm"), t("acct.refresh"))),
    h("div", { class: "panel", style: "margin-bottom:16px" }, h("div", { class: "setting" },
      h("div", {}, h("div", { class: "t" }, t("agents.lead")), h("div", { class: "d" }, t("agents.leadHelp"))),
      h("div", { class: "seg" }, ["codex", "claude", "gemini"].map((a) => h("button", { "aria-pressed": String(a === "codex"), disabled: a !== "codex",
        title: a === "codex" ? "" : t("common.planned") }, AGENT_NAME[a], a !== "codex" ? h("span", { class: "tag-planned" }, t("common.planned")) : null))))),
    h("div", { class: "grid2" }, ["codex", "claude", "gemini"].map((k) => card(k, roles[k], s)), localCard()));
  root.replaceChildren(inner);
}

function card(key, role, s) {
  const p = (store.providers || {})[key] || {};
  const enabled = key === "codex" ? true : s.agents?.[key]?.enabled !== false;
  const qv = quotas[key];
  const status = !p.installed ? ["bad", t("acct.notInstalled")] : p.signed_in ? (p.auth_method === "api_key" ? ["warn", t("acct.apiKey")] : ["ok", t("acct.signedIn")]) : ["bad", t("acct.signedOut")];
  return h("div", { class: `panel` },
    h("div", { class: "panel-head" },
      h("span", { class: `src-dot`, style: `background:var(--${key});width:10px;height:10px` }),
      h("h2", {}, p.title || AGENT_NAME[key]),
      h("span", { class: `chip ${status[0]}` }, status[1]),
      h("div", { class: "grow" }),
      key === "codex" ? h("span", { class: "chip agent-codex" }, t("agents.leadBadge"))
        : toggle({ checked: enabled, label: t(enabled ? "agents.enabled" : "agents.disabled"), onchange: async (v) => {
            await saveSettings({ agents: { [key]: { enabled: v } } }); render(); } })),
    h("div", { class: "panel-body stack" },
      h("div", {}, h("div", { class: "faint", style: "font-size:var(--fs-12)" }, t("agents.role")), h("div", {}, role || "–")),
      h("dl", { style: "display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin:0;font-size:var(--fs-12)" },
        h("dt", { class: "faint" }, t("agents.plan")), h("dd", { style: "margin:0" }, p.plan || "–"),
        h("dt", { class: "faint" }, t("agents.version")), h("dd", { style: "margin:0", class: "mono" }, p.version || "–"),
        h("dt", { class: "faint" }, t("agents.auth")), h("dd", { style: "margin:0" }, p.detail || "–"),
        h("dt", { class: "faint" }, t("agents.binary")), h("dd", { style: "margin:0", class: "mono ellipsis" }, p.binary || p.install_hint || "–")),
      h("div", { class: "callout", style: "align-items:flex-start" }, I("token", "sm"), h("div", { class: "grow" },
        h("div", { class: "row" }, h("b", {}, t("agents.quota")),
          qv ? h("span", { class: "chip src" }, t(qv.source === "provider" ? "src.provider" : "src.unavailable")) : null),
        qv ? (qv.text ? h("pre", { class: "mono", style: "white-space:pre-wrap;margin:6px 0 0" }, qv.text) : h("div", { class: "faint" }, qv.detail || qv.error))
          : h("div", { class: "faint" }, t("agents.quotaHelp")),
        h("button", { class: "btn sm", style: "margin-top:8px", disabled: !p.installed, onclick: async () => {
          quotas[key] = await api(`/api/quota/${key}`); render(); } }, I("refresh", "sm"), t("agents.quotaFetch")))),
      h("div", { class: "row" },
        h("button", { class: "btn sm", disabled: !p.installed, onclick: async () => {
          const r = await api(`/api/login/${key}`, { method: "POST" });
          r.ok ? toast(t("acct.loginOpened")) : toast(r.error, "bad");
          setTimeout(async () => { await refreshProviders(); render(); }, 5000); } }, I("key", "sm"), p.signed_in ? t("acct.relogin") : t("acct.login")),
        !p.installed ? h("code", { class: "mono faint", style: "user-select:all" }, p.install_hint) : null)));
}

function localCard() {
  return h("div", { class: "panel", style: "border-style:dashed;background:transparent" },
    h("div", { class: "panel-head" }, h("span", { class: "src-dot", style: "background:var(--local);width:10px;height:10px" }),
      h("h2", {}, t("agents.local")), h("span", { class: "tag-planned" }, t("common.planned"))),
    h("div", { class: "panel-body" }, h("p", { class: "muted", style: "margin:0" }, t("agents.localBody"))));
}
