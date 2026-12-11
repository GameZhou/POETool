import { api } from "../api.js";
import { state } from "../state.js";
import {
  el,
  head,
  card,
  small,
  text,
  btn,
  row,
  select,
  on,
  empty,
  input,
} from "../components.js";

function itemPanel(item, other, after) {
  if (item?.destroyed)
    return el(
      "div",
      "stack",
      empty("這件裝備已在模擬中被摧毀。"),
      item.returned?.length ? text("取回 " + item.returned.join(" · ")) : null,
      item.note && small(item.note),
    );
  if (!item)
    return empty(
      after
        ? "使用通貨後，在這裡查看結果。"
        : "從 BD 選取裝備，或貼上遊戲內複製的裝備。",
    );
  const art = el("img", "sim-slot");
  art.alt = "";
  if (item.icon) art.src = item.icon;
  const details = [
    ["物品等級", "level"],
    ["品質", "quality", "%"],
    ["鑲嵌插槽", "sockets"],
    ["寶石等級", "gemLevel"],
    ["輔助插槽", "gemSockets"],
  ]
    .filter(
      ([, key]) =>
        item[key] != null && (key !== "sockets" || item.rarity !== "gem"),
    )
    .map(([label, key, suffix]) =>
      el(
        "span",
        after && other?.[key] !== item[key] ? "sim-changed" : "",
        label + " " + (item[key] ?? "—") + (suffix || ""),
      ),
    );
  const comparison = (other?.mods || []).map(
    ([kind, line]) => kind + "\n" + line,
  );
  const mods = item.mods.map(([kind, line]) => {
    const index = comparison.indexOf(kind + "\n" + line);
    if (index >= 0) comparison.splice(index, 1);
    return el(
      "div",
      "sim-mod " + (index < 0 ? (after ? "sim-changed" : "sim-removed") : ""),
      small(kind),
      text(line),
    );
  });
  return el(
    "div",
    "sim-item " + item.rarity,
    el(
      "div",
      "sim-nameplate",
      item.icon && art,
      el(
        "div",
        "",
        small(item.rarityLabel),
        el("h3", "", item.title || item.base),
        item.title && small(item.base),
      ),
    ),
    el("div", "sim-props", details),
    item.catalyst && small(item.catalyst),
    item.runes.length ? small(item.runes.join(" · ")) : null,
    item.flags.length ? el("div", "sim-flags", item.flags.join(" · ")) : null,
    ...mods,
    item.returned?.length ? small("取回 " + item.returned.join(" · ")) : null,
    item.note && small(item.note),
  );
}

export async function simulation(view) {
  let sim = await api("simulation");
  let busy = false;
  const gear = state.character?.gear || [];
  const gearChoice = select(
    [
      ["", "選擇 BD 裝備"],
      ...gear.map((g, i) => [
        String(i),
        [g.slotName, g.titleName, g.base].filter(Boolean).join(" · "),
      ]),
    ],
    "",
    null,
    "BD 裝備",
  );
  const raw = el("textarea", "sim-paste");
  raw.placeholder = "貼上遊戲內 Ctrl+C 或 Ctrl+Alt+C 複製的裝備";
  raw.ariaLabel = "裝備文字";
  const importGear = btn("匯入所選裝備", () =>
    change("import", { gear: gear[Number(gearChoice.value)] }),
  );
  const importText = btn("匯入裝備文字", () =>
    change("import", { raw: raw.value }),
  );
  const reset = btn("從原件重做", () => change("reset", {}));
  const base = btn("以同基底練習", () => change("base", {}));
  base.title = "在右側建立同物品等級的普通基底，並重新計算用量。";
  const left = el("div"),
    right = el("div"),
    spent = el("div"),
    reveal = el("div");
  const status = el("div", "muted");
  status.setAttribute("role", "status");
  const buttons = new Map(),
    sections = new Map();
  const currencies = el("div", "sim-currencies");
  const search = input("search", "", "搜尋通貨名稱");
  const usable = input("checkbox");
  usable.ariaLabel = "只看可用";
  function draw() {
    gearChoice.disabled = busy || !gear.length;
    importGear.disabled = busy || gearChoice.value === "";
    importText.disabled = busy || !raw.value.trim();
    reset.disabled =
      busy ||
      !sim.original ||
      !(sim.total || sim.armed || sim.fromBase || sim.emotions.length);
    base.disabled = busy || !sim.canStartBase;
    left.replaceChildren(itemPanel(sim.original, sim.current, false));
    right.replaceChildren(
      ...(sim.fromBase ? [small("從同等級普通基底起手")] : []),
      ...(sim.preview ? [small("預見結果 · 再點同一通貨即可套用")] : []),
      itemPanel(sim.preview || sim.current, sim.original, true),
      ...(sim.previewChoices.length
        ? [small(sim.previewChoices.join(" · "))]
        : []),
      base,
    );
    const armed = sim.currencies.find((c) => c.id === sim.armed);
    status.textContent = armed
      ? "已啟用 " + armed.name + "，再次點擊可取消。"
      : "";
    if (sim.locked)
      status.textContent += " 已使用希內蔻拉之鎖，可點通貨預見結果。";
    reveal.replaceChildren();
    if (sim.emotions.length)
      reveal.append(
        row(
          text(
            "灌注 " + sim.emotions.length + "/3 · " + sim.emotions.join("、"),
          ),
          btn("取消灌注", () => change("cancel_emotions", {})),
        ),
      );
    if (sim.pending.length)
      reveal.append(
        el("h3", "", sim.choiceLabel),
        row(
          ...sim.pending.map((m) =>
            btn(m.label, () => change("reveal", { id: m.id })),
          ),
        ),
      );
    const total = el("strong", "", "合計 " + sim.total + " 個");
    spent.replaceChildren(
      row(total, reset),
      el(
        "div",
        "chips sim-tally",
        ...sim.spent.map((s) => text(s.name + " × " + s.count, "tag")),
      ),
    );
    filter();
  }
  function filter() {
    const q = search.value.trim().toLowerCase(),
      visible = new Set();
    for (const c of sim.currencies) {
      const b = buttons.get(c.id);
      b.disabled = busy || !!c.reason;
      b.hidden =
        (usable.checked && !!c.reason) ||
        !(c.name + " " + c.english).toLowerCase().includes(q);
      if (!b.hidden) visible.add(c.group);
      b.classList.toggle("active", c.id === sim.armed);
      b.title = [c.name, c.description, c.reason].filter(Boolean).join("\n");
      b.setAttribute("aria-label", c.name + (c.reason ? "，" + c.reason : ""));
    }
    for (const [group, section] of sections)
      section.hidden = !visible.has(group);
    noMatch.hidden = visible.size > 0;
  }
  async function change(action, payload) {
    if (busy) return;
    busy = true;
    draw();
    try {
      sim = await api("simulation/" + action, {
        ...payload,
        revision: sim.revision,
      });
    } catch (error) {
      sim = await api("simulation");
      throw error;
    } finally {
      busy = false;
      draw();
    }
  }
  for (const group of sim.groups) {
    const list = el("div", "sim-buttons");
    for (const c of sim.currencies.filter((c) => c.group === group)) {
      const b = btn(c.name, () => change("use", { id: c.id }));
      b.dataset.currency = c.id;
      buttons.set(c.id, b);
      list.append(b);
    }
    const section = el("section", "sim-group", el("h3", "", group), list);
    sections.set(group, section);
    currencies.append(section);
  }
  const noMatch = empty("沒有符合條件的通貨。");
  currencies.append(noMatch);
  on(search, "input", filter);
  on(usable, "change", filter);
  on(gearChoice, "change", () => {
    importGear.disabled = busy || gearChoice.value === "";
  });
  on(raw, "input", () => {
    importText.disabled = busy || !raw.value.trim();
  });
  view.append(
    head("模擬做裝"),
    card(
      "匯入裝備",
      el(
        "div",
        "sim-sources",
        el(
          "div",
          "stack",
          el("h3", "", "BD 裝備"),
          gear.length ? gearChoice : small("尚未載入 BD，可從頂欄匯入角色。"),
          importGear,
        ),
        el("div", "stack", el("h3", "", "裝備文字"), raw, importText),
      ),
    ),
    el("div", "sim-compare", card("匯入原件", left), card("模擬結果", right)),
    card(
      "使用通貨",
      row(search, el("label", "", usable, "只看可用")),
      status,
      reveal,
      currencies,
    ),
    card("通貨用量", spent),
  );
  draw();
}
