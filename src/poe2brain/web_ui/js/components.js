import { toast } from "./state.js";
export const $ = (id) => document.getElementById(id);
export function el(tag, cls, ...children) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  for (const child of children.flat(Infinity))
    if (child !== null && child !== undefined && child !== false)
      n.append(child);
  return n;
}
export function on(node, event, fn) {
  node.addEventListener(event, (ev) =>
    Promise.resolve()
      .then(() => fn(ev))
      .catch((err) => toast(err.message)),
  );
  return node;
}
export const btn = (label, fn, cls = "") =>
  on(el("button", cls, label), "click", fn);
export const text = (s, cls = "") => el("span", cls, s);
export const small = (s) => el("small", "", s);
export const row = (...kids) => el("div", "row", ...kids);
export const stack = (...kids) => el("div", "stack", ...kids);
export const grid = (cls, ...kids) => el("div", cls, ...kids);
export const empty = (s) => el("div", "empty", s);
export const head = (title, sub) =>
  el("div", "heading", el("div", "", el("h1", "", title), sub && small(sub)));
export const card = (title, ...kids) =>
  el("section", "card", el("div", "cardhead", el("h2", "", title)), ...kids);
export const fmt = (n, d = 0) =>
  n == null || n === ""
    ? "—"
    : Number.isFinite(+n)
      ? Number(n).toLocaleString("zh-TW", { maximumFractionDigits: d })
      : String(n);
export const pct = (n) => (n == null ? "—" : fmt(n, 1) + "%");
export function input(type = "text", value = "", ph = "") {
  const n = el("input");
  n.type = type;
  n.value = value;
  n.placeholder = ph;
  n.ariaLabel = ph || type;
  return n;
}
export function select(values, current, fn, label = "選擇") {
  const n = el("select");
  n.ariaLabel = label;
  for (const v of values) {
    const [value, name] = Array.isArray(v) ? v : [v, v];
    n.add(new Option(name, value, false, String(value) === String(current)));
  }
  if (fn) on(n, "change", () => fn(n.value));
  return n;
}
export const check = (title, active, fn) => {
  const c = input("checkbox");
  c.checked = active;
  on(c, "change", () => fn(c.checked));
  return el("label", "", c, title);
};
export function tabs(items, active, choose) {
  return rowTabs(
    items.map(([id, label]) =>
      btn(label, () => choose(id), active === id ? "active" : ""),
    ),
  );
}
const rowTabs = (kids) => el("div", "tabs", kids);
export function table(headings, rows) {
  return el(
    "div",
    "tablewrap",
    el(
      "table",
      "",
      el("thead", "", el("tr", "", ...headings.map((h) => el("th", "", h)))),
      el(
        "tbody",
        "",
        ...rows.map((r) =>
          el("tr", "", ...r.map((c) => el("td", "", c ?? "—"))),
        ),
      ),
    ),
  );
}
export const track = (n, color = "var(--gold)") => {
  const i = el("i");
  i.style.width = Math.max(0, Math.min(100, Number(n) || 0)) + "%";
  i.style.background = color;
  return el("div", "track", i);
};
export const bar = (label, n, max, col, suffix = "") =>
  el(
    "div",
    "bar",
    small(label),
    track((100 * n) / max, col),
    el("b", "", fmt(n) + suffix),
  );
export function lines(rows) {
  return stack(
    ...(rows || [])
      .filter(([k]) => !["craft_link", "trade_link"].includes(k))
      .map(([k, v]) =>
        k === "title" || k === "heading"
          ? el("h3", "", v)
          : el(
              "div",
              "preserve " +
                (k === "recipe_step"
                  ? "step"
                  : k.startsWith("recipe_")
                    ? "note"
                    : ""),
              v,
            ),
      ),
  );
}
export function drawer(title, ...children) {
  $("drawerTitle").textContent = title;
  $("drawerBody").replaceChildren(stack(...children));
  if (!$("drawer").open) $("drawer").showModal();
}
export function closeDrawer() {
  $("drawer").close();
}
export function searchable(title, options, choose) {
  const q = input("search", "", "搜尋名稱、關鍵字");
  const list = el("div", "sectionlist");
  const show = () => {
    const key = q.value.trim().toLowerCase(),
      hits = options.filter((o) =>
        o.slice(1).join(" ").toLowerCase().includes(key),
      );
    list.replaceChildren(
      ...hits.slice(0, 200).map(([id, name]) =>
        btn(
          name,
          () => {
            closeDrawer();
            return choose(id);
          },
          "listbtn",
        ),
      ),
      hits.length > 200
        ? small("符合 " + hits.length + " 筆，輸入更多文字以縮小範圍。")
        : hits.length
          ? text("")
          : empty("沒有符合的項目。"),
    );
  };
  on(q, "input", show);
  show();
  drawer(title, q, list);
  q.focus();
}
const paths = {
  dashboard: "M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z",
  skills: "M13 2 3 14h9l-1 8 10-12h-9z",
  gear: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  compare: "M16 3h5v5 M4 20 21 3 M21 16v5h-5 M15 15l6 6 M4 4l5 5",
  craft: "m3 20 10-10 M8 4l4-2 8 8-4 4-8-8z M2 19l3 3",
  simulation: "M9 3h6 M10 3v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3 M7 15h10",
  tools:
    "M3 5c0-4 18-4 18 0s-18 4-18 0zm0 0v14c0 4 18 4 18 0V5 M3 12c0 4 18 4 18 0",
  life: "M2 12h5l3-8 4 16 3-8h5",
  resist: "m12 2 9 10-9 10-9-10z M3 12h18 M12 2v20",
};
export function icon(key) {
  const ns = "http://www.w3.org/2000/svg",
    s = document.createElementNS(ns, "svg"),
    p = document.createElementNS(ns, "path");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", "icon");
  s.setAttribute("aria-hidden", "true");
  p.setAttribute("d", paths[key] || paths.gear);
  s.append(p);
  return s;
}
export const elements = [
  ["Physical", "物理", "phys"],
  ["Fire", "火焰", "fire"],
  ["Cold", "冰冷", "cold"],
  ["Lightning", "閃電", "light"],
  ["Chaos", "混沌", "chaos"],
];
