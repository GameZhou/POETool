import {
  el,
  text,
  small,
  btn,
  row,
  stack,
  grid,
  empty,
  card,
  head,
  fmt,
  input,
  check,
  select,
  lines,
  drawer,
  closeDrawer,
  tabs,
  track,
  on,
} from "../components.js";
import { state, run, go } from "../state.js";
let selected,
  tab = "gear",
  ranking = null,
  rankCharacter,
  rankMode = "boss",
  rankPoints = 0;
const body = [
  "Weapon 1",
  "Helmet",
  "Weapon 2",
  "Gloves",
  "Body Armour",
  "Amulet",
  "Ring 1",
  "Belt",
  "Ring 2",
  null,
  "Boots",
  null,
];
const names = [
  "主手",
  "頭部",
  "副手",
  "手套",
  "胸甲",
  "護身符",
  "戒指 1",
  "腰帶",
  "戒指 2",
  "",
  "鞋子",
  "",
];
function rankCards(data) {
  const regular = data.options.slice(data.prerequisite ? 1 : 0),
    max = Math.max(1, ...regular.map((r) => r.score));
  return stack(
    small("各項單獨模擬 · " + data.options.length + " / 15 項"),
    data.baseline ? small(data.baseline) : null,
    data.prerequisite
      ? text("請先修正精魂，後續選項依修正後的角色計算。", "goldtext")
      : null,
    ...data.options.map((r, i) =>
      el(
        "div",
        "tile stack",
        el("b", "", "" + (i + 1) + ". " + r.title),
        text(r.detail),
        !data.prerequisite || i > 0 ? track((100 * r.score) / max) : null,
        small(
          "天賦點 " +
            r.points +
            "　·　" +
            (Object.entries(r.materials)
              .map(([k, v]) => k + " × " + v)
              .join(" / ") || "無額外材料"),
        ),
      ),
    ),
    !data.options.length ? empty("目前點數下未找到可執行的提升。") : null,
    ...data.notes.map((n) => small(n)),
  );
}
export function gear(root) {
  if (state.gearFocus) {
    tab = state.gearFocus;
    state.gearFocus = null;
  }
  const c = state.character,
    items = c?.gear || [],
    i = items.find((g) => g.slot === selected) || items[0];
  if (c !== rankCharacter) {
    rankCharacter = c;
    ranking = null;
  }
  const panel = el("div", "stack");
  root.replaceChildren(
    head("裝備與提升", c?.name),
    tabs(
      [
        ["gear", "全身裝備"],
        ["rank", "提升排序 Top 15"],
      ],
      tab,
      (v) => {
        tab = v;
        gear(root);
      },
    ),
    panel,
  );
  if (!i) {
    panel.append(empty("請先匯入含有裝備的角色。"));
    return;
  }
  if (tab === "rank") {
    const pts = input("number", rankPoints, "可用天賦點");
    pts.min = 0;
    pts.max = 125;
    const result = el("div", "stack");
    if (ranking) result.append(rankCards(ranking));
    on(pts, "input", () => {
      ranking = null;
      result.replaceChildren();
    });
    panel.append(
      card(
        "可選提升方案",
        stack(
          row(
            select(
              [
                ["boss", "打首領"],
                ["mapping", "清圖"],
              ],
              rankMode,
              (v) => {
                rankMode = v;
                ranking = null;
                result.replaceChildren();
              },
            ),
            el("label", "", "可用天賦點", pts),
            btn(
              "計算可選方案",
              async () => {
                rankPoints = +pts.value;
                const mode = rankMode,
                  points = rankPoints,
                  data = await run("priorities/rank", { points, mode });
                if (mode === rankMode && points === +pts.value) {
                  ranking = data;
                  result.replaceChildren(rankCards(data));
                }
              },
              "gold",
            ),
          ),
          result,
        ),
      ),
    );
    return;
  }
  function slot(g, name) {
    if (!g) return el("div", "tile muted", name || "");
    const b = btn(
      stack(
        small(g.slotName + (g.priorities.length ? "　◆" : "")),
        el("b", "", g.titleName || g.base),
      ),
      () => {
        selected = g.slot;
        gear(root);
      },
      "slot " + (i === g ? "selected" : ""),
    );
    b.style.setProperty("--rarity", "var(--r-" + g.rarity.toLowerCase() + ")");
    return b;
  }
  const tooltip = stack(
    el("div", "itemtitle", el("h2", "", i.titleName || i.base), small(i.base)),
    row(
      text("物品等級 " + fmt(i.itemLevel), "badge"),
      small("品質 " + fmt(i.quality) + "%"),
      i.corrupted ? text("已汙染", "bad") : null,
    ),
    ...[
      "implicit",
      "enchant",
      "explicit",
      "rune",
      "buff",
      "requirement",
    ].flatMap((k) =>
      i.affixes
        .filter((m) => m.kind === k)
        .map((m) =>
          el(
            "div",
            "mod",
            text(
              (m.fractured ? "破裂 · " : "") + m.label,
              m.fractured || k === "rune" ? "goldtext" : "",
            ),
          ),
        ),
    ),
    i.sockets.length ? small("符文 · " + i.sockets.join(" / ")) : null,
    i.priorities.length
      ? el(
          "div",
          "tile",
          small("優先詞綴"),
          el("p", "", i.priorities.join(" · ")),
        )
      : null,
  );
  panel.append(
    grid(
      "grid2",
      card(
        "全身裝備",
        stack(
          grid(
            "paperdoll",
            ...body.map((s, idx) =>
              s
                ? slot(
                    items.find((x) => x.slot === s),
                    names[idx],
                  )
                : el("div"),
            ),
          ),
          grid(
            "paperdoll",
            ...items.filter((g) => !body.includes(g.slot)).map((g) => slot(g)),
          ),
        ),
      ),
      card(i.slotName, tooltip),
    ),
    row(
      btn("計算此部位製作提升", async () =>
        drawer(
          i.slotName + " · 製作提升",
          lines(await run("gear/equipped-plan", { slot: i.slot })),
        ),
      ),
      btn("單件試作", () => {
        const count = input("number", 5, "最多試作次數");
        count.min = 1;
        let keep = true;
        drawer(
          "單件試作",
          small(i.base),
          el("label", "", "最多試作次數", count),
          check("保留符文", true, (v) => (keep = v)),
          btn(
            "計算試作",
            async () => {
              const result = await run("gear/budget-craft", {
                slot: i.slot,
                count: +count.value,
                keep,
              });
              drawer(
                "試作結果",
                lines(result.lines),
                result.follow
                  ? btn("逐步跟做", async () => {
                      const { follow } = await import("./craft.js");
                      follow(result.follow);
                    })
                  : null,
              );
            },
            "gold",
          ),
        );
      }),
      btn("送入製作工坊", () => {
        state.craftItem = i;
        closeDrawer();
        go("craft");
      }),
    ),
  );
}
