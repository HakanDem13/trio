// Project memory: inspect, add, edit, pin and delete the notes Codex receives at plan time.
import { api, h, I, t, store, toast, fmtDate, q, confirmDialog } from "../core.js";

let root = null, data = null, filter = "";

export async function mount(el) { root = el; await load(); }
export function unmount() { root = null; }

async function load() {
  if (!root) return;
  if (!store.project) { root.replaceChildren(noProject()); return; }
  data = await api("/api/memory" + q({ repo: store.project }));
  render();
}

function noProject() {
  return h("div", { class: "view-inner" }, h("div", { class: "empty" }, I("memory", "lg"), h("h2", {}, t("mem.noProjectTitle")), h("p", {}, t("mem.noProjectBody"))));
}

function render() {
  if (!root || !data) return;
  if (!data.ok) { root.replaceChildren(h("div", { class: "view-inner" }, h("div", { class: "callout bad" }, I("alert", "sm"), data.error))); return; }
  const kinds = data.kinds;
  const kindSel = h("select", { class: "select", style: "width:auto", "aria-label": t("mem.kind") }, kinds.map((k) => h("option", { value: k }, t(`memk.${k}`))));
  const text = h("textarea", { class: "textarea", rows: 2, placeholder: t("mem.addPh"), "aria-label": t("mem.text") });
  const pinned = h("input", { type: "checkbox", id: "mem-pin" });
  const add = async () => {
    const r = await api("/api/memory" + q({ repo: store.project }), { method: "POST", body: { kind: kindSel.value, text: text.value, pinned: pinned.checked } });
    if (!r.ok) { toast(r.error === "secret" ? t("mem.secret") : r.error === "empty" ? t("mem.empty") : r.error, "bad"); return; }
    toast(t("mem.added")); load();
  };
  const entries = data.entries.filter((e) => !filter || e.kind === filter).sort((a, b) => (b.pinned - a.pinned) || (b.updated - a.updated));
  const inner = h("div", { class: "view-inner" },
    h("div", { class: "row", style: "align-items:flex-start" },
      h("div", { class: "grow" }, h("h1", {}, t("mem.title")), h("p", { class: "lede" }, t("mem.lede"))),
      h("button", { class: "btn sm", onclick: async () => { const r = await api("/api/memory/export" + q({ repo: store.project }), { method: "POST" }); r.ok ? toast(t("res.exported", { path: r.path })) : toast(r.error, "bad"); } },
        I("export", "sm"), t("mem.export"))),
    h("div", { class: "kpis", style: "margin-bottom:14px" },
      kpi(data.stats.count, t("mem.kCount")), kpi(data.stats.pinned, t("mem.kPinned")), kpi(data.stats.words_in_prompt, t("mem.kWords"))),
    h("div", { class: "panel" },
      h("div", { class: "panel-head" }, h("h2", {}, t("mem.addTitle"))),
      h("div", { class: "panel-body stack" }, text,
        h("div", { class: "row" }, kindSel, h("label", { class: "switch", for: "mem-pin" }, pinned, h("span", { class: "track" }), h("span", {}, t("mem.pin"))),
          h("span", { class: "grow faint" }, t("mem.privacy")), h("button", { class: "btn primary sm", onclick: add }, I("plus", "sm"), t("mem.add"))))),
    h("div", { class: "row wrap", style: "margin:16px 0 8px" },
      h("button", { class: "btn sm" + (filter ? " ghost" : ""), onclick: () => { filter = ""; render(); } }, t("mem.all")),
      kinds.filter((k) => data.entries.some((e) => e.kind === k)).map((k) =>
        h("button", { class: "btn sm" + (filter === k ? "" : " ghost"), onclick: () => { filter = k; render(); } }, t(`memk.${k}`)))),
    h("div", { class: "panel" }, entries.length ? entries.map(item) :
      h("div", { class: "empty" }, I("memory", "lg"), h("h2", {}, t("mem.emptyTitle")), h("p", {}, t("mem.emptyBody")))),
    data.preview ? h("details", { class: "more", style: "margin-top:14px" }, h("summary", {}, I("chevron", "sm"), t("mem.preview")),
      h("pre", { class: "mono panel", style: "padding:12px;white-space:pre-wrap;margin-top:8px" }, data.preview)) : null);
  root.replaceChildren(inner);
}

function item(e) {
  const row = h("div", { class: "mem-item" },
    h("span", { class: "kind" }, t(`memk.${e.kind}`)),
    h("div", {}, h("div", { class: "txt" }, e.text),
      h("div", { class: "faint", style: "font-size:var(--fs-11);margin-top:2px" }, `${e.source === "run" ? t("mem.fromRun") : t("mem.fromUser")} · ${fmtDate(e.updated)}`)),
    h("div", { class: "acts" },
      h("button", { class: "btn ghost sm icon", "aria-label": e.pinned ? t("mem.unpin") : t("mem.pin"), "aria-pressed": String(!!e.pinned), title: e.pinned ? t("mem.unpin") : t("mem.pin"),
        style: e.pinned ? "color:var(--text)" : "", onclick: () => patch(e.id, { pinned: !e.pinned }) }, I("pin", "sm")),
      h("button", { class: "btn ghost sm icon", "aria-label": t("mem.edit"), title: t("mem.edit"), onclick: () => edit(row, e) }, I("edit", "sm")),
      h("button", { class: "btn ghost sm icon", "aria-label": t("mem.delete"), title: t("mem.delete"), onclick: async () => {
        if (await confirmDialog(t("mem.confirmDelete"), t("mem.delete"))) patchDelete(e.id); } }, I("trash", "sm"))));
  return row;
}

function edit(row, e) {
  const ta = h("textarea", { class: "textarea", rows: 3 }); ta.value = e.text;
  const box = row.children[1];
  box.replaceChildren(ta, h("div", { class: "row", style: "margin-top:6px" },
    h("button", { class: "btn primary sm", onclick: () => patch(e.id, { text: ta.value }) }, t("common.save")),
    h("button", { class: "btn sm", onclick: render }, t("common.cancel"))));
  ta.focus();
}

async function patch(id, body) {
  const r = await api(`/api/memory/${id}` + q({ repo: store.project }), { method: "PATCH", body });
  if (!r.ok) toast(r.error === "secret" ? t("mem.secret") : r.error, "bad");
  load();
}
async function patchDelete(id) {
  const r = await api(`/api/memory/${id}` + q({ repo: store.project }), { method: "DELETE" });
  if (!r.ok) toast(r.error, "bad"); else toast(t("mem.deleted"));
  load();
}
function kpi(v, l) { return h("div", { class: "kpi" }, h("div", { class: "v num" }, String(v)), h("div", { class: "l" }, l)); }
