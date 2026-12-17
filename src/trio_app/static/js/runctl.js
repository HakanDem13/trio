// Live run controller: one source of truth for the current run, fed by the server's event stream.
import { api, events, set, store, toast, t, TERMINAL } from "./core.js";

let es = null;

function blankRun(id, cfg = {}) {
  return { id, state: "queued", mode: cfg.mode, plan: null, consult: null, report: null, checkpoint: null,
    preexisting: [], consulted: null, autoApproved: false, started: Date.now() / 1000, finished: null,
    codexUsage: {}, tokens: { codex: 0, claude: 0, gemini: 0 }, working: new Set(), error: null,
    notes: [], changed_files: [], has_diff: false, phase: null };
}

export async function startRun(body) {
  const r = await api("/api/runs", { method: "POST", body });
  if (!r.ok) { toast(r.error || t("err.generic"), "bad"); return null; }
  attach(r.id, body);
  return r.id;
}

export function attach(id, cfg = {}) {
  if (es) es.close();
  const run = blankRun(id, cfg);
  set({ run, runEvents: [] });
  es = events(id, (ev) => onEvent(run, ev));
  es.onerror = () => { if (TERMINAL.includes(run.state)) es && es.close(); };
}

function codexTotal(usage) {
  let total = 0;
  for (const u of Object.values(usage)) total += (u.input_tokens || 0) + (u.output_tokens || 0) + (u.reasoning_output_tokens || 0);
  return total;
}

function onEvent(run, ev) {
  store.runEvents.push(ev);
  if (run.started > ev.ts || store.runEvents.length === 1) run.started = ev.ts;
  switch (ev.kind) {
    case "state": {
      const prev = run.state;
      run.state = ev.state;
      run.working = new Set();
      if (ev.state === "planning" || ev.state === "implementing") run.working.add("codex");
      if (ev.state === "consulting") (ev.agents || []).forEach((a) => run.working.add(a));
      if (ev.state === "awaiting_approval") run.preexisting = ev.preexisting_changes || [];
      if (ev.state === "implementing" && prev !== "awaiting_approval") run.autoApproved = true;
      if (ev.state === "failed") run.error = ev.error;
      if (TERMINAL.includes(ev.state)) run.finished = ev.ts;
      break;
    }
    case "plan": run.plan = ev.plan; run.consulted = !!ev.plan.consult; run.mode = ev.mode || run.mode; break;
    case "consult":
      run.consult = ev.consult;
      for (const [a, r] of Object.entries(ev.consult.agents || {})) run.tokens[a] = (r.usage || {}).total || 0;
      break;
    case "codex_usage": run.codexUsage[ev.phase] = ev.usage; run.tokens.codex = codexTotal(run.codexUsage); break;
    case "checkpoint": run.checkpoint = ev.checkpoint; break;
    case "report": run.report = ev.report; run.changed_files = ev.changed_files || []; run.has_diff = !!ev.has_diff; break;
    case "note": run.notes.push(ev.text); break;
    case "end":
      es && es.close(); es = null;
      refreshProject();
      break;
  }
  set({ run: { ...run, working: new Set(run.working) }, runEvents: store.runEvents, lastEvent: ev });
}

export async function refreshProject() {
  if (!store.project) return;
  const info = await api(`/api/project?repo=${encodeURIComponent(store.project)}`);
  if (info.ok) set({ projectInfo: info });
}

export async function approve(note = "") {
  if (!store.run) return;
  const r = await api(`/api/runs/${store.run.id}/approve`, { method: "POST", body: { note } });
  if (!r.ok) toast(t("err.approve"), "bad");
}
export async function reject(note = "") {
  if (!store.run) return;
  const r = await api(`/api/runs/${store.run.id}/reject`, { method: "POST", body: { note } });
  if (!r.ok) toast(t("err.reject"), "bad");
}
export async function cancel() {
  if (!store.run || TERMINAL.includes(store.run.state)) return;
  await api(`/api/runs/${store.run.id}/cancel`, { method: "POST" });
}
export function isRunning() { return store.run && !TERMINAL.includes(store.run.state); }

// Snapshot used by renderers (shape compatible with the server's run snapshot).
export function snapshotOf(run) {
  return { started: run.started, finished: run.finished, phase_seconds: null, codex_usage: run.codexUsage,
    consult: run.consult, changed_files: run.changed_files, checkpoint: run.checkpoint, has_diff: run.has_diff, state: run.state };
}
