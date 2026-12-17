// Rendering of a run (live or from history): the score, plan, consultations, gate, activity, result, diff.
import { h, I, t, fmtDur, fmtTokens, fmtNum, fmtTime, AGENT_NAME, kbd } from "./core.js";

// ----------------------------------------------------------------- score model
// A run is drawn like a musical score: one staff per agent, phrases where it works,
// barlines between phases, and a fermata where Trio waits for you.
export function scoreFromEvents(events, nowSec) {
  const m = { t0: null, t1: null, phrases: [], bars: [] };
  const open = {};
  const start = (lane, key, label, ts) => { open[key] = { lane, start: ts, end: null, label }; m.phrases.push(open[key]); };
  const end = (key, ts, failed) => { if (open[key] && open[key].end == null) { open[key].end = ts; if (failed) open[key].failed = true; } };
  let prev = null;
  for (const ev of events) {
    if (m.t0 == null) m.t0 = ev.ts;
    if (ev.kind === "state") {
      const s = ev.state, ts = ev.ts;
      if (prev === "planning") end("plan", ts);
      if (s === "planning") { start("codex", "plan", t("phase.plan"), ts); m.bars.push({ t: ts, label: t("phase.plan") }); }
      if (s === "consulting") { (ev.agents || ["claude", "gemini"]).forEach((a) => start(a, a, t("phase.consult"), ts)); m.bars.push({ t: ts, label: t("phase.consult") }); }
      if (s === "awaiting_approval") m.bars.push({ t: ts, label: t("phase.approval"), fermata: true });
      if (s === "implementing") { start("codex", "impl", t("phase.implement"), ts); m.bars.push({ t: ts, label: t("phase.implement") }); }
      if (["done", "failed", "cancelled", "rejected"].includes(s)) {
        const failed = s !== "done";
        ["plan", "impl", "claude", "gemini"].forEach((k) => end(k, ts, failed && k !== "claude" && k !== "gemini"));
        if (s === "done") m.bars.push({ t: ts, label: t("phase.report") });
        m.t1 = ts;
      }
      prev = s;
    }
    if (ev.kind === "consult") {
      for (const [a, r] of Object.entries(ev.consult.agents || {})) end(a, r.finished_at || ev.ts, !r.ok);
    }
  }
  if (m.t1 == null) m.t1 = nowSec;
  return m;
}

export function scoreFromSnapshot(s) {
  const ps = s.phase_seconds || {};
  let tcur = s.started || 0;
  const m = { t0: tcur, t1: s.finished || tcur, phrases: [], bars: [] };
  if (ps.plan != null) { m.bars.push({ t: tcur, label: t("phase.plan") }); m.phrases.push({ lane: "codex", start: tcur, end: tcur + ps.plan, label: t("phase.plan") }); tcur += ps.plan; }
  if (ps.consult != null) {
    m.bars.push({ t: tcur, label: t("phase.consult") });
    for (const [a, r] of Object.entries((s.consult || {}).agents || {})) m.phrases.push({ lane: a, start: tcur, end: tcur + (r.duration_seconds || ps.consult), label: t("phase.consult"), failed: !r.ok });
    tcur += ps.consult;
  }
  if (ps.approval_wait != null) { m.bars.push({ t: tcur, label: t("phase.approval"), fermata: true }); tcur += ps.approval_wait; }
  if (ps.implement != null) { m.bars.push({ t: tcur, label: t("phase.implement") }); m.phrases.push({ lane: "codex", start: tcur, end: tcur + ps.implement, label: t("phase.implement"), failed: s.state !== "done" }); tcur += ps.implement; }
  if (s.state === "done") m.bars.push({ t: tcur, label: t("phase.report") });
  m.t1 = Math.max(m.t1, tcur);
  return m;
}

export function renderScore(m, { live = false } = {}) {
  const span = Math.max((m.t1 ?? 0) - (m.t0 ?? 0), 8);
  const x = (ts) => `${Math.min(100, Math.max(0, ((ts - m.t0) / span) * 100))}%`;
  const lanes = ["codex", "claude", "gemini"];
  const grid = h("div", { class: "score-grid", role: "img", "aria-label": t("score.aria") });
  for (const lane of lanes) {
    const staff = h("div", { class: "staff" });
    for (const p of m.phrases.filter((p) => p.lane === lane)) {
      const end = p.end ?? m.t1;
      const w = Math.max(((end - p.start) / span) * 100, 0.6);
      const label = w > 10 ? `${p.label} · ${fmtDur(end - p.start)}` : "";
      staff.append(h("div", { class: `phrase ${lane}${p.end == null && live ? " live" : ""}${p.failed ? " failed" : ""}`,
        style: `left:${x(p.start)};width:${w}%`, title: `${AGENT_NAME[lane]} — ${p.label}: ${fmtDur(end - p.start)}` }, label));
    }
    grid.append(h("div", { class: "who", style: `color:var(--${lane})` }, h("i", { style: `background:var(--${lane})` }), AGENT_NAME[lane]), staff);
  }
  const overlay = h("div", { style: "position:absolute;left:92px;right:0;top:0;bottom:0;pointer-events:none" });
  for (const b of m.bars) overlay.append(h("div", { class: `barline${b.fermata ? " fermata" : ""}`, style: `left:${x(b.t)}` }, h("span", {}, b.label)));
  if (live) overlay.append(h("div", { class: "playhead", style: `left:${x(m.t1)}` }));
  grid.append(overlay);
  return h("div", { class: "score" }, grid,
    h("div", { class: "score-foot" }, h("span", {}, "0"), h("span", {}, fmtDur(span))));
}

// ----------------------------------------------------------------- steps
const ORDER = ["planning", "consulting", "awaiting_approval", "implementing", "done"];
export function steps(state, { consulted, autoApproved } = {}) {
  const idx = state === "done" ? 5 : ORDER.indexOf(state);
  const labels = { planning: t("phase.plan"), consulting: t("phase.consult"), awaiting_approval: t("phase.approval"), implementing: t("phase.implement"), done: t("phase.report") };
  return h("ol", { class: "steps", "aria-label": t("score.steps") }, ORDER.map((s, i) => {
    let cls = i < idx ? "done" : i === idx ? "now" : "";
    if (s === "consulting" && consulted === false && idx > 1) cls += " skip";
    if (s === "awaiting_approval" && autoApproved && idx > 2) cls += " skip";
    return h("li", { class: cls, "aria-current": i === idx ? "step" : null }, h("span", { class: "dot" }), labels[s]);
  }));
}

// ----------------------------------------------------------------- cards
function head(agent, title, meta, end) {
  return h("div", { class: "card-head" },
    h("div", { class: "who" }, h("i", { style: `background:var(--${agent})` }), title),
    meta ? h("span", { class: "meta" }, meta) : null,
    end ? h("div", { class: "end" }, end) : null);
}

export function planCard(plan, mode) {
  if (!plan) return h("div", { class: "card codex" }, head("codex", t("card.plan"), t("card.planning")),
    h("div", { class: "card-body stack" }, h("div", { class: "skeleton", style: "width:60%" }), h("div", { class: "skeleton", style: "width:42%" })));
  const chosen = plan.consult_agents || [];
  const reason = plan.consult
    ? t("card.consultWhy", { who: chosen.map((a) => AGENT_NAME[a]).join(" + ") })
    : t("card.noConsult");
  return h("div", { class: "card codex" },
    head("codex", t("card.plan"), null, [
      plan.complexity ? h("span", { class: "chip" }, t(`complexity.${plan.complexity}`)) : null,
      plan.category ? h("span", { class: "chip" }, t(`category.${plan.category}`)) : null,
      mode ? h("span", { class: "chip" }, t(`mode.${mode}`)) : null,
    ]),
    h("div", { class: "card-body" },
      h("div", { class: "why" }, I(plan.consult ? "agents" : "person", "sm"), h("div", {}, h("b", {}, reason + " "), plan.consult_reason || "")),
      h("ol", {}, (plan.scope || []).map((s) => h("li", {}, s))),
      plan.test_command ? h("div", { class: "faint", style: "margin-top:8px" }, t("card.tests") + " ", h("code", { class: "mono" }, plan.test_command)) : null,
      plan.consult ? h("details", { class: "more", style: "margin-top:8px" },
        h("summary", {}, I("chevron", "sm"), t("card.briefs")),
        chosen.map((a) => h("p", { style: "margin:8px 0 0" }, h("b", { style: `color:var(--${a})` }, AGENT_NAME[a] + ": "), plan[`${a}_brief`] || "")),
        plan.files && plan.files.length ? h("p", { class: "faint", style: "margin:8px 0 0" }, t("card.files") + " ", plan.files.join(", ")) : null) : null));
}

export function consultCard(agent, a, { pending } = {}) {
  if (pending) return h("div", { class: `card ${agent}` }, head(agent, AGENT_NAME[agent], t("card.reviewing")),
    h("div", { class: "card-body stack" }, h("div", { class: "skeleton", style: "width:70%" }), h("div", { class: "skeleton", style: "width:50%" })));
  if (!a) return null;
  const u = a.usage || {};
  const meta = [fmtDur(a.duration_seconds), `${fmtTokens(u.total)} ${t("unit.tokens")}`,
    a.cost_usd_estimate != null ? `~$${a.cost_usd_estimate} ${t("src.estimate")}` : null].filter(Boolean).join(" · ");
  const res = a.result || {};
  return h("div", { class: `card ${agent}` },
    head(agent, AGENT_NAME[agent], meta, [
      h("span", { class: `chip ${a.ok ? "ok" : "bad"}` }, a.ok ? t("card.answered") : t("card.error")),
      a.id ? h("span", { class: "chip mono", title: t("card.sessionId") }, String(a.id).slice(0, 14)) : null,
    ]),
    h("div", { class: "card-body" },
      res.summary ? h("p", { style: "margin:0" }, res.summary) : null,
      (res.recommendations || []).length ? h("ul", { class: "recs" }, res.recommendations.map((r) =>
        h("li", {}, h("span", { class: `prio ${r.priority}` }, t(`prio.${r.priority}`)),
          h("div", {}, h("b", {}, r.title), " ", h("span", { class: "muted" }, r.detail))))) : null,
      (res.risks || []).length ? h("p", { class: "faint", style: "margin:8px 0 0" }, t("card.risks") + " " + res.risks.join("; ")) : null,
      !a.result && a.text ? h("p", {}, a.text) : null,
      a.error ? h("div", { class: "callout bad", style: "margin-top:8px" }, I("alert", "sm"), a.error) : null,
      (a.files_written || []).length ? h("div", { class: "callout bad", style: "margin-top:8px" }, I("shield", "sm"),
        t("card.wroteFiles", { files: a.files_written.join(", ") })) : null));
}

export function gateCard({ preexisting = [], onApprove, onReject }) {
  const note = h("textarea", { class: "textarea", rows: 2, placeholder: t("gate.notePh"), "aria-label": t("gate.note") });
  return h("div", { class: "gatebar" }, h("div", { class: "card gate" },
    h("div", { class: "card-head" }, h("div", { class: "who" }, I("fermata"), t("gate.title")), h("span", { class: "meta" }, t("gate.sub"))),
    h("div", { class: "card-body stack" },
      preexisting.length ? h("div", { class: "callout warn" }, I("shield", "sm"),
        h("div", {}, h("b", {}, t("gate.dirty", { n: preexisting.length }) + " "), t("gate.dirtyHelp"),
          h("div", { class: "mono faint", style: "margin-top:4px" }, preexisting.slice(0, 6).join("  "), preexisting.length > 6 ? " …" : ""))) : null,
      note,
      h("div", { class: "row" },
        h("button", { class: "btn primary", id: "approve-btn", onclick: () => onApprove(note.value) }, I("check", "sm"), t("gate.approve"), kbd("⌘", "↵")),
        h("button", { class: "btn", onclick: () => onReject(note.value) }, I("x", "sm"), t("gate.reject")),
        h("span", { class: "faint grow", style: "text-align:right" }, t("gate.safe"))))));
}

export function activityCard(events) {
  const lines = [];
  for (const ev of events) {
    if (ev.kind === "codex_command") lines.push([ev.ts, ev.exit_code === 0 ? "ok" : ev.exit_code == null ? "" : "bad", "terminal", `$ ${ev.command}${ev.exit_code != null ? `  (${t("act.exit")} ${ev.exit_code})` : ""}`]);
    else if (ev.kind === "codex_files") lines.push([ev.ts, "", "file", t("act.files", { files: ev.paths.join(", ") })]);
    else if (ev.kind === "codex_message") {
      let structured = false; try { structured = typeof JSON.parse(ev.text) === "object"; } catch (_) {}
      lines.push([ev.ts, "", "logo", structured ? t(ev.phase === "plan" ? "act.planReady" : "act.reportReady") : ev.text]);
    } else if (ev.kind === "codex_reasoning") lines.push([ev.ts, "", "info", ev.text]);
    else if (ev.kind === "codex_error" || ev.kind === "warning") lines.push([ev.ts, "bad", "alert", ev.text]);
    else if (ev.kind === "note") lines.push([ev.ts, ev.text.startsWith("budget") ? "bad" : "", "info", t("act.note", { text: ev.text })]);
    else if (ev.kind === "checkpoint") lines.push([ev.ts, "ok", "flag", t("act.checkpoint", { ref: ev.checkpoint.ref })]);
    else if (ev.kind === "memory_used") lines.push([ev.ts, "", "memory", t("act.memoryUsed", { n: ev.words })]);
    else if (ev.kind === "memory_captured") lines.push([ev.ts, "ok", "memory", t("act.memoryCaptured", { n: ev.entries.length })]);
    else if (ev.kind === "consult") lines.push([ev.ts, ev.consult.read_only_ok ? "ok" : "bad", "shield",
      t(ev.consult.read_only_ok ? "act.readOnlyOk" : "act.readOnlyBad") + " " + t(ev.consult.ran_in_parallel ? "act.parallel" : "act.notParallel")]);
  }
  if (!lines.length) return null;
  return h("div", { class: "card" },
    h("div", { class: "card-head" }, h("div", { class: "who" }, I("terminal", "sm"), t("card.activity")), h("span", { class: "meta" }, fmtNum(lines.length))),
    h("div", { class: "card-body activity", "aria-live": "polite" }, lines.map(([ts, cls, ic, text]) =>
      h("div", { class: "line" }, h("time", {}, fmtTime(ts)), h("span", { class: cls }, I(ic, "sm")), h("span", { class: cls }, text)))));
}

export function resourcesTable(s) {
  const cu = {};
  for (const u of Object.values(s.codex_usage || {})) for (const [k, v] of Object.entries(u || {})) cu[k] = (cu[k] || 0) + v;
  const rows = [["codex", cu.input_tokens, cu.cached_input_tokens, (cu.output_tokens || 0) + (cu.reasoning_output_tokens || 0), s.phase_seconds ? (s.phase_seconds.plan || 0) + (s.phase_seconds.implement || 0) : null, null]];
  for (const [a, r] of Object.entries((s.consult || {}).agents || {})) {
    const u = r.usage || {};
    rows.push([a, u.input, u.cache_read, (u.output || 0) + (u.thinking || 0), r.duration_seconds, r.cost_usd_estimate]);
  }
  return h("table", { class: "res-table" },
    h("tr", {}, h("th", {}, t("res.agent")), h("th", { class: "r" }, t("res.input")), h("th", { class: "r" }, t("res.cached")),
      h("th", { class: "r" }, t("res.output")), h("th", { class: "r" }, t("res.time")), h("th", { class: "r" }, t("res.cost"))),
    rows.map(([a, i, c, o, sec, cost]) => h("tr", {},
      h("td", {}, h("span", { class: "row" }, h("span", { class: "src-dot", style: `background:var(--${a})` }), AGENT_NAME[a])),
      h("td", { class: "r num" }, fmtTokens(i)), h("td", { class: "r num" }, fmtTokens(c)), h("td", { class: "r num" }, fmtTokens(o)),
      h("td", { class: "r num" }, fmtDur(sec)), h("td", { class: "r num" }, cost != null ? `~$${cost}` : "–"))),
    h("tr", {}, h("td", { colspan: 6, class: "faint", style: "border-top:0" },
      h("span", { class: "chip src" }, t("src.local")), " ", t("res.note"))));
}

export function resultCard(report, s, { onDiff, onExport, diffText } = {}) {
  const tests = report.tests_passed === true ? h("span", { class: "chip ok" }, I("check", "sm"), t("res.testsPassed"))
    : report.tests_passed === false ? h("span", { class: "chip bad" }, I("x", "sm"), t("res.testsFailed"))
    : h("span", { class: "chip" }, t("res.testsNotRun"));
  const changed = (s.changed_files && s.changed_files.length ? s.changed_files : report.files_changed) || [];
  const cp = s.checkpoint;
  const diffBox = h("div", { style: "margin-top:10px" });
  if (diffText) diffBox.append(diffView(diffText));
  const verdict = (report.adopted || []).length || (report.rejected || []).length
    ? h("div", { class: "verdict" },
        h("div", {}, h("h4", {}, t("res.adopted")), h("ul", {}, (report.adopted || []).map((a) =>
          h("li", {}, h("span", { class: "src-dot", style: `background:var(--${a.source})` }), h("span", {}, h("b", {}, a.title), " ", h("span", { class: "muted" }, a.how)))))),
        h("div", {}, h("h4", {}, t("res.rejected")), h("ul", {}, (report.rejected || []).map((a) =>
          h("li", {}, h("span", { class: "src-dot", style: `background:var(--${a.source})` }), h("span", {}, h("b", {}, a.title), " ", h("span", { class: "muted" }, a.why)))))))
    : null;
  return h("div", { class: "card codex" },
    head("codex", t("res.title"), fmtDur((s.finished || 0) - (s.started || 0)), [tests]),
    h("div", { class: "card-body" },
      h("p", { style: "margin:0 0 8px" }, report.summary),
      verdict,
      h("div", { class: "row wrap", style: "margin-top:10px" },
        h("span", { class: "faint" }, t("res.changed")),
        changed.length ? changed.map((f) => h("span", { class: "chip mono" }, f)) : h("span", { class: "faint" }, t("common.none"))),
      report.tests_command ? h("div", { class: "faint", style: "margin-top:6px" }, t("card.tests") + " ", h("code", { class: "mono" }, report.tests_command)) : null,
      cp ? h("div", { class: "callout", style: "margin-top:10px" }, I("flag", "sm"), h("div", {},
        h("div", {}, t("res.checkpoint"), " ", h("code", { class: "mono" }, cp.ref)),
        h("div", { class: "faint" }, t("res.restoreHelp")),
        h("code", { class: "mono", style: "user-select:all" }, `git restore --source=${cp.sha.slice(0, 12)} -- ${changed.slice(0, 4).join(" ")}${changed.length > 4 ? " …" : ""}`))) : null,
      h("details", { class: "more", style: "margin-top:10px" }, h("summary", {}, I("chevron", "sm"), t("res.resources")), resourcesTable(s)),
      h("div", { class: "row", style: "margin-top:10px" },
        onDiff && s.has_diff !== false ? h("button", { class: "btn sm", onclick: async (e) => {
          e.currentTarget.disabled = true; const text = await onDiff(); diffBox.replaceChildren(diffView(text)); } }, I("diff", "sm"), t("res.showDiff")) : null,
        onExport ? h("button", { class: "btn sm", onclick: onExport }, I("export", "sm"), t("res.export")) : null),
      diffBox));
}

export function diffView(text) {
  if (!text) return h("div", { class: "faint" }, t("res.noDiff"));
  const box = h("div", { class: "diff", tabindex: "0", "aria-label": t("res.diff") });
  let pre = null;
  for (const line of text.split("\n")) {
    if (line.startsWith("diff --git")) {
      const m = line.match(/ b\/(.+)$/);
      box.append(h("div", { class: "file" }, m ? m[1] : line));
      pre = h("pre"); box.append(pre); continue;
    }
    if (!pre) { pre = h("pre"); box.append(pre); }
    if (/^(index |--- |\+\+\+ |new file mode|deleted file mode|similarity)/.test(line)) continue;
    const cls = line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
    pre.append(h("span", { class: `ln ${cls}` }, line || " "));
  }
  return box;
}
