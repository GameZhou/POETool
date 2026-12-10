import { api } from "../api.js";
import { state, run } from "../state.js";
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
  select,
  check,
  table,
  tabs,
  track,
  elements,
} from "../components.js";
import { treePair } from "../components/tree_canvas.js";
import { equipmentMarket } from "./equipment_market.js";
let pair = [],
  result = null,
  tab = "overview",
  only = true,
  query = "dps",
  previousCharacter;
const titles = [
  ["overview", "總覽與生存"],
  ["sources", "傷害與生命來源"],
  ["tree", "天賦樹對比"],
  ["equipment", "裝備與技能"],
  ["conditions", "計算條件"],
];

function swapDelta(after, before) {
  if (!Number.isFinite(after) || !Number.isFinite(before)) return "—";
  const delta = after - before;
  if (Math.abs(delta) < 1e-7) return text("0", "muted num");
  const sign = delta > 0 ? "+" : "−";
  const amount = Math.abs(delta);
  const percent = before > 0 ? Math.abs((delta / before) * 100) : null;
  const relative = percent === null ? "" :
    "（" + sign + (percent < 0.01 ? "<0.01" : fmt(percent, 2)) + "%）";
  return text(sign + fmt(amount, amount < 1 ? 4 : 0) + relative,
    (delta > 0 ? "good" : "bad") + " num");
}

function gearSwapCard(swaps, differencesOnly) {
  const rows = swaps.rows.filter((r) => !differencesOnly || r.changed);
  return card(
    "逐件換裝收益",
    stack(
      small("每列只替換目前構築的一個部位，沿用目前的技能、天賦與計算條件。"),
      row(text("目前" + swaps.skill + " DPS　" + fmt(swaps.dps), "num"),
          text("目前有效生命　" + fmt(swaps.ehp), "num")),
      rows.length ? table(
        ["部位", "目前裝備", "換上參考裝備", "主技能 DPS 變化", "有效生命變化"],
        rows.map((r) => [
          r.slot, r.current, stack(text(r.reference), r.note && small(r.note)),
          swapDelta(r.dps, swaps.dps), swapDelta(r.ehp, swaps.ehp),
        ]),
      ) : empty(differencesOnly ? "沒有需要替換的裝備。" : "兩側都沒有裝備。"),
    ),
  );
}

function gearSwapSummary(swap, baseline) {
  const showMetrics = !swap.note || Number.isFinite(swap.dps) || Number.isFinite(swap.ehp);
  return el(
    "div", "swap-summary",
    small("換裝後"),
    showMetrics && el("span", "swap-metric", small("主技能 DPS"), swapDelta(swap.dps, baseline.dps)),
    showMetrics && el("span", "swap-metric", small("有效生命"), swapDelta(swap.ehp, baseline.ehp)),
    swap.note && small(swap.note),
  );
}

export function compare(root) {
  const d = state.data,
    c = state.character;
  if (previousCharacter !== c) {
    result = null;
    previousCharacter = c;
    pair = [];
  }
  const choices = [
    ...new Set(
      [
        ...(c ? [d.reportSlot] : []),
        ...d.slots,
        ...d.saves,
        d.sample,
        ...pair,
      ].filter(Boolean),
    ),
  ];
  if (!pair.length) {
    const l = c ? d.reportSlot : choices[0] || "";
    pair = [
      l,
      d.slots.find((s) => s === "ref" && s !== l) ||
        choices.find((v) => v !== l) ||
        "",
    ];
  }
  const panel = el("div", "stack");
  const changed = (idx, value) => {
    pair[idx] = value;
    result = null;
    compare(root);
  };
  function picker(idx) {
    return el(
      "div",
      "comparepick stack",
      text(idx ? "● 參考構築" : "● 目前構築", idx ? "right" : "left"),
      select(
        [
          ["", "選擇構築"],
          ...choices.map((v) => [
            v,
            v === d.sample ? "範例 · 亞馬遜" : v.split(/[\\/]/).pop(),
          ]),
        ],
        pair[idx],
        (v) => changed(idx, v),
        idx ? "參考構築" : "目前構築",
      ),
      btn("選擇本機存檔", async () => {
        const p = await api("dialog/pick", { kind: "build" });
        if (p.source) changed(idx, p.source);
      }),
    );
  }
  const runCompare = async () => {
    const input = [...pair];
    if (!input[0] || !input[1] || input[0] === input[1])
      throw new Error("請選擇兩份不同的構築。");
    const res = await run("compare/run", { pair: input });
    if (input.every((v, i) => v === pair[i])) {
      result = res;
      if (root.isConnected) compare(root);
    }
  };
  root.replaceChildren(
    head(
      "構築對比",
      "以參考構築減去目前構築，查看相同部位、詞綴與計算條件的差距。",
    ),
    el(
      "section",
      "card stack",
      row(
        picker(0),
        btn("⇄", () => {
          pair.reverse();
          result = null;
          compare(root);
        }),
        picker(1),
      ),
      el(
        "div",
        "spread",
        small(
          result
            ? "預估洗點金幣　" + fmt(result.gold)
            : "差值方向　參考 − 目前",
        ),
        row(
          btn("匯入對比構築", () => {
            state.importSlot = async (source) => {
              const a = await run("compare/import-slot", { source });
              d.slots.push(a.slot);
              changed(1, a.slot);
            };
            document.querySelector("#import").click();
          }),
          btn("重新對比", runCompare, "gold"),
        ),
      ),
    ),
    tabs(
      titles.map(([k, v]) => [
        k,
        v +
          (k === "conditions" && result
            ? " · " +
              result.conditions.reduce(
                (s, g) => s + g.rows.filter((r) => r.difference).length,
                0,
              )
            : ""),
      ]),
      tab,
      (k) => {
        tab = k;
        compare(root);
      },
    ),
    panel,
  );
  if (!result) {
    panel.append(empty("選好兩側構築後，按「重新對比」取得差異。"));
    return;
  }
  const data = result,
    groups = (arr, diffs = false, swapsBySlot) =>
      arr
        .map((g) => {
          const rr = g.rows.filter((r) => !diffs || r.difference);
          const swap = swapsBySlot?.get(g.slot);
          if (!rr.length && !swap?.changed) return null;
          const section = card(
            g.label,
            rr.length > 0 && table(
              ["項目", "目前", "參考", "差距"],
              rr.map((r) => [
                r.label,
                r.left,
                r.right,
                text(
                  [r.difference, r.relative].filter(Boolean).join("　") || "—",
                  r.difference ? "goldtext" : "muted",
                ),
              ]),
            ),
          );
          if (swapsBySlot && g.slot) {
            const header = section.querySelector(".cardhead");
            header.classList.add("gear-detail-head");
            if (swap) header.append(gearSwapSummary(swap, data.gearSwaps));
            const items = data.marketItems.map((side) => side[g.slot]);
            header.append(btn("市集搜尋", () => equipmentMarket(g.label, items)));
          }
          return section;
        })
        .filter(Boolean);
  if (tab === "tree") {
    treePair(panel, data).catch((e) => panel.replaceChildren(empty(e.message)));
    return;
  }
  if (tab === "sources") {
    const modes = Object.entries(data.provenance).map(([k, v]) => [k, v.title]);
    const prov = data.provenance[query];
    panel.append(
      card(
        "詞綴來源歸因",
        stack(
          row(
            select(modes, query, (v) => {
              query = v;
              compare(root);
            }),
            small("同一屬性、乘區及適用條件分開比較。"),
          ),
          small(
            prov.counts
              .map(
                ([n, total], i) =>
                  (i ? "參考" : "目前") +
                  " " +
                  n +
                  " / " +
                  (total ?? "—") +
                  " 條來源",
              )
              .join("　·　"),
          ),
          prov.rows.length
            ? table(
                ["來源模組", "屬性 / 乘區", "目前", "參考", "差距"],
                prov.rows.map((r) => [
                  r.module,
                  el(
                    "details",
                    "",
                    el("summary", "", r.stat + " · " + r.operation),
                    small(r.flags),
                    ...r.details.map((parts, i) =>
                      el(
                        "p",
                        "",
                        (i ? "參考" : "目前") +
                          "　" +
                          parts
                            .map(([l, v]) => l + " " + fmt(v, 2))
                            .join(" / "),
                      ),
                    ),
                  ),
                  r.left,
                  r.right,
                  r.difference || "—",
                ]),
              )
            : empty("此屬性沒有可列出的修飾詞。"),
        ),
      ),
      ...groups(
        data.calculations.filter(
          (g) => g.label.includes("算式") || g.label.includes("構成"),
        ),
      ),
    );
    return;
  }
  if (tab === "equipment" || tab === "conditions") {
    const swapsBySlot = tab === "equipment"
      ? new Map(data.gearSwaps.rows.map((s) => [s.slotKey, s]))
      : undefined;
    const gr = groups(data[tab], only, swapsBySlot);
    if (tab === "equipment") gr.unshift(gearSwapCard(data.gearSwaps, only));
    const sections = gr.map((card, i) => [
      i,
      card.querySelector("h2").textContent,
    ]);
    panel.append(
      row(
        select([["", "跳至分類"], ...sections], "", (v) => {
          if (v !== "") gr[+v]?.scrollIntoView({ block: "start" });
        }),
        check("只看差異", only, (v) => {
          only = v;
          compare(root);
        }),
      ),
      ...(gr.length ? gr : [empty("兩側在此分類沒有差異。")]),
    );
    return;
  }
  const [a, b] = data.stats;
  const max = Math.max(
    1,
    ...data.stats
      .flatMap((s) => elements.map(([k]) => s[k + "MaximumHitTaken"]))
      .filter(Number.isFinite),
  );
  panel.append(
    grid(
      "kpis",
      ...[
        ["CombinedDPS", "綜合每秒傷害"],
        ["TotalEHP", "有效生命"],
        ["Life", "生命"],
        ["EnergyShield", "能量護盾"],
      ].map(([k, l]) =>
        el(
          "div",
          "kpi",
          small(l),
          el("strong", "num", fmt(a[k])),
          text("參考　" + fmt(b[k]), "right"),
          a[k] != null && b[k] != null
            ? small(
                text(
                  "差距　" + (b[k] > a[k] ? "+" : "") + fmt(b[k] - a[k]),
                  b[k] > a[k] ? "good" : b[k] < a[k] ? "bad" : "muted",
                ),
              )
            : null,
        ),
      ),
    ),
    card(
      "單次承傷上限",
      stack(
        ...elements.map(([k, l]) => {
          const key = k + "MaximumHitTaken";
          return grid(
            "comparebar",
            text(l),
            stack(
              track((100 * a[key]) / max, "var(--cmp-left)"),
              track((100 * b[key]) / max, "var(--cmp-right)"),
            ),
            text(fmt(a[key]) + " / " + fmt(b[key]), "num"),
          );
        }),
      ),
    ),
    card(
      "實戰雙情境",
      table(
        ["情境", "目前 DPS", "參考 DPS", "目前有效生命", "參考有效生命"],
        ["mapping", "boss"].map((k, i) => {
          const [l, r] = data.scenarios.map((s) => s[k] || {});
          return [
            i ? "首領" : "清圖",
            fmt(l.damage?.CombinedDPS),
            fmt(r.damage?.CombinedDPS),
            fmt(l.stats?.TotalEHP),
            fmt(r.stats?.TotalEHP),
          ];
        }),
      ),
    ),
    ...groups(
      data.calculations.filter(
        (g) => !g.label.includes("算式") && !g.label.includes("構成"),
      ),
    ),
  );
}
