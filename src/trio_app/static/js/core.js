// Core utilities shared by every view: API client, store, i18n, DOM helpers, formatting, theme.
import { icon } from "./icons.js";

export const TOKEN = document.documentElement.dataset.token;
export const VERSION = document.documentElement.dataset.version;

// ---------------------------------------------------------------- API
export async function api(path, { method = "GET", body } = {}) {
  try {
    const r = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-Trio-Token": TOKEN },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok && !("ok" in j)) j.ok = false;
    if (!r.ok && !j.error) j.error = `HTTP ${r.status}`;
    return j;
  } catch (e) {
    return { ok: false, error: t("err.network") };
  }
}
export const q = (params) => "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "")).toString();
export function events(runId, onEvent) {
  const es = new EventSource(`/api/runs/${runId}/events?token=${encodeURIComponent(TOKEN)}`);
  es.onmessage = (m) => onEvent(JSON.parse(m.data));
  return es;
}

// ---------------------------------------------------------------- store
const listeners = new Set();
export const store = {
  settings: null, providers: {}, projects: [], project: null, projectInfo: null,
  view: "workspace", run: null, runEvents: [], modes: null, profiles: {},
  ui: { sidebar: true, rail: true },
};
export function set(patch) {
  Object.assign(store, patch);
  for (const fn of listeners) fn(store, patch);
}
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

// ---------------------------------------------------------------- i18n
let dict = {}, fallback = {};
export async function loadLanguage(lang) {
  const [a, b] = await Promise.all([
    fetch(`/static/i18n/${lang}.json`).then((r) => r.json()),
    lang === "en" ? Promise.resolve(null) : fetch("/static/i18n/en.json").then((r) => r.json()),
  ]);
  dict = a; fallback = b || a;
  document.documentElement.lang = lang;
}
export function t(key, vars = {}) {
  let s = dict[key] ?? fallback[key] ?? key;
  for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
  return s;
}

// ---------------------------------------------------------------- DOM
export function h(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "style") n.style.cssText = v;
    else if (k === "html") n.innerHTML = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else n.setAttribute(k, v);
  }
  append(n, kids);
  return n;
}
function append(n, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    n.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
}
export function I(name, cls) { const t = document.createElement("template"); t.innerHTML = icon(name, cls); return t.content.firstElementChild; }
export function kbd(...keys) { return h("span", { class: "kbd", "aria-hidden": "true" }, keys.map((k) => h("span", {}, k))); }
export function fill(n, ...kids) { n.replaceChildren(); append(n, kids); return n; }
export function clear(n) { while (n.firstChild) n.firstChild.remove(); return n; }

export function toggle({ checked, onchange, label, disabled, title }) {
  const input = h("input", { type: "checkbox", role: "switch", checked: !!checked, disabled: !!disabled,
    onchange: (e) => onchange && onchange(e.target.checked) });
  return h("label", { class: "switch", title }, input, h("span", { class: "track" }), label ? h("span", {}, label) : null);
}

export function segmented(options, value, onchange, ariaLabel) {
  return h("div", { class: "seg", role: "group", "aria-label": ariaLabel },
    options.map((o) => h("button", { type: "button", "aria-pressed": String(o.value === value), title: o.title,
      onclick: () => onchange(o.value) }, o.icon ? I(o.icon, "sm") : null, o.label)));
}

// ---------------------------------------------------------------- feedback
export function toast(msg, kind = "") {
  let box = document.querySelector(".toasts");
  if (!box) { box = h("div", { class: "toasts", role: "status", "aria-live": "polite" }); document.body.append(box); }
  const el = h("div", { class: `toast ${kind}` }, I(kind === "bad" ? "alert" : "check", "sm"), msg);
  box.append(el);
  setTimeout(() => el.remove(), kind === "bad" ? 6000 : 3200);
}
export function confirmDialog(text, okLabel) {
  return new Promise((resolve) => {
    const close = (v) => { ov.remove(); resolve(v); };
    const ok = h("button", { class: "btn primary", onclick: () => close(true) }, okLabel || t("common.confirm"));
    const ov = h("div", { class: "overlay", onclick: (e) => e.target === ov && close(false) },
      h("div", { class: "palette", role: "dialog", "aria-modal": "true", style: "padding:18px" },
        h("p", { style: "margin:0 0 14px" }, text),
        h("div", { class: "row", style: "justify-content:flex-end" },
          h("button", { class: "btn", onclick: () => close(false) }, t("common.cancel")), ok)));
    ov.addEventListener("keydown", (e) => { if (e.key === "Escape") close(false); });
    document.body.append(ov); ok.focus();
  });
}

// ---------------------------------------------------------------- formatting
export function fmtNum(n) { return n == null ? "–" : Number(n).toLocaleString(document.documentElement.lang === "tr" ? "tr-TR" : "en-US"); }
export function fmtTokens(n) {
  if (n == null) return "–";
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(".0", "") + "M";
  if (n >= 1e4) return Math.round(n / 1e3) + "k";
  return fmtNum(n);
}
export function fmtDur(sec) {
  if (sec == null || isNaN(sec)) return "–";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec} ${t("unit.s")}`;
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m < 60) return `${m} ${t("unit.min")} ${s ? s + " " + t("unit.s") : ""}`.trim();
  return `${Math.floor(m / 60)} ${t("unit.h")} ${m % 60} ${t("unit.min")}`;
}
export function fmtTime(ts) {
  return new Date(ts * 1000).toLocaleTimeString(document.documentElement.lang === "tr" ? "tr-TR" : "en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
}
export function fmtDate(ts) {
  return new Date(ts * 1000).toLocaleString(document.documentElement.lang === "tr" ? "tr-TR" : "en-US", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}
export function pct(v) { return v == null ? "–" : Math.round(v * 100) + "%"; }
export const AGENTS = ["codex", "claude", "gemini"];
export const AGENT_NAME = { codex: "Codex", claude: "Claude", gemini: "Gemini", local: "Local" };
export const TERMINAL = ["done", "failed", "cancelled", "rejected"];

// ---------------------------------------------------------------- theme
const media = window.matchMedia("(prefers-color-scheme: dark)");
export function applyTheme(pref) {
  const resolved = pref === "system" ? (media.matches ? "dark" : "light") : pref;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themePref = pref;
  try { localStorage.setItem("trio.theme", pref); } catch (_) {}
}
media.addEventListener?.("change", () => {
  if (document.documentElement.dataset.themePref === "system") applyTheme("system");
});
export function applyDensity(d) { document.documentElement.dataset.density = d; }

export async function saveSettings(patch) {
  const r = await api("/api/settings", { method: "POST", body: patch });
  if (r.ok) set({ settings: r.settings });
  else toast(r.error || t("err.generic"), "bad");
  return r;
}
