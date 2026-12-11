import { query } from "../api.js";
import {
  btn,
  closeDrawer,
  drawer,
  el,
  empty,
  input,
  row,
  select,
  small,
  stack,
} from "../components.js";

export async function chooseTemplate(level, apply) {
  const dialog = document.getElementById("drawer");
  const loading = small("正在讀取本機模板…");
  drawer("通用裝備模板", loading);
  let templates;
  try {
    templates = await query("craft/templates", { ilvl: level });
  } catch (error) {
    if (loading.isConnected) loading.textContent = error.message;
    return;
  }
  if (!dialog.open || !loading.isConnected) return;

  const search = input("search", "", "搜尋模板或基底（中文／英文）");
  const list = el("div", "template-list sectionlist");
  const preview = el("section", "template-preview stack");
  preview.id = "template-description";
  const count = small("");
  const types = [...new Set(templates.map((t) => t.category))].sort((a, b) =>
    a.localeCompare(b, "zh-Hant"),
  );
  const type = select([["", "所有類型"], ...types], "", filter, "裝備類型");
  let active;
  function show(t, button) {
    if (active === button) return;
    active?.classList.remove("previewed");
    active = button;
    button.classList.add("previewed");
    preview.replaceChildren(
      el("h3", "", t.name),
      small(t.baseName + "　·　" + t.category),
      ...t.details.map((line) => el("div", "", line)),
    );
    if (!t.bases.length)
      preview.append(small("本機詞池未收錄此基底，僅供預覽。"));
    else if (t.skipped.length)
      preview.append(small("套用時僅填入目前可製作的詞綴。"));
  }
  async function pick(t) {
    if (!t.bases.length) return;
    if (t.bases.length > 1) {
      drawer(
        t.name,
        small("選擇基底的固定技能"),
        ...t.bases.map(([id, skill]) =>
          btn(skill, () => finish(t, id), "listbtn"),
        ),
      );
      return;
    }
    await finish(t, t.bases[0][0]);
  }
  let applying = false;
  async function finish(t, id) {
    if (applying) return;
    const body = document.getElementById("drawerBody").firstElementChild;
    applying = true;
    try {
      const pool = await query("craft/pool", { base: id, ilvl: level });
      if (!dialog.open || !body.isConnected) return;
      apply(t, id, pool);
      closeDrawer();
    } finally {
      applying = false;
    }
  }
  function filter() {
    const key = search.value.trim().toLowerCase();
    const hits = templates.filter(
      (t) =>
        (!type.value || t.category === type.value) &&
        (t.name + " " + t.baseName + " " + t.search)
          .toLowerCase()
          .includes(key),
    );
    active = null;
    preview.replaceChildren();
    const buttons = hits.map((t) => {
      const b = btn(
        stack(el("strong", "", t.name), small(t.baseName)),
        () => pick(t),
        "listbtn",
      );
      b.addEventListener("pointerenter", () => show(t, b));
      b.addEventListener("focus", () => show(t, b));
      b.setAttribute("aria-describedby", preview.id);
      if (!t.bases.length) b.setAttribute("aria-disabled", "true");
      return b;
    });
    list.replaceChildren(
      ...(buttons.length ? buttons : [empty("沒有符合的模板。")]),
    );
    list.scrollTop = 0;
    count.textContent = hits.length + " / " + templates.length;
    if (hits.length) show(hits[0], buttons[0]);
  }
  search.addEventListener("input", filter);
  drawer(
    "通用裝備模板",
    row(search, type, count),
    el("div", "template-browser", list, preview),
  );
  filter();
  search.focus();
}
