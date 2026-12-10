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
  table,
  tabs,
  track,
  select,
  elements,
} from "../components.js";
import { state, run } from "../state.js";
let selected,
  section = "source",
  filter = "",
  category = "";
export function skills(root) {
  const groups = state.character?.groups || [];
  const group = groups.find((g) => g.id === selected) || groups[0];
  if (!group) {
    root.replaceChildren(head("技能與乘區"), empty("請先匯入角色並更新分析。"));
    return;
  }
  const total = groups.reduce((v, g) => v + (g.dps || 0), 0);
  const list = stack(
    ...groups.map((g) =>
      btn(
        stack(
          row(
            text((g.primary ? "★ " : "") + g.name),
            small(g.enabled ? fmt(g.dps) + " DPS" : "停用"),
          ),
          track((100 * g.dps) / total, "var(--gold)"),
        ),
        () => {
          selected = g.id;
          filter = category = "";
          skills(root);
        },
        "listbtn " + (g === group ? "selected" : ""),
      ),
    ),
  );
  const detail = el("div", "stack"),
    panel = el("div", "stack"),
    gemlist = el(
      "div",
      "gems",
      group.gems.map((v, i) => text(v, "gem " + (i ? "support" : ""))),
    );
  root.replaceChildren(
    head("技能與乘區", state.character.name),
    grid(
      "skill-layout",
      card("技能群組", list),
      stack(
        card(
          group.name,
          stack(
            row(el("strong", "big", fmt(group.dps)), small("DPS · 存檔設定")),
            gemlist,
          ),
        ),
        detail,
      ),
    ),
  );
  const draw = (data) => {
    const keys = [
      ["source", "詞綴來源"],
      ["replace", "實際替換"],
    ];
    function show() {
      const rows = data.sources || [];
      const pick = (idx, cur, label, change) =>
        select(
          [
            ["", label],
            ...new Set(
              rows.flatMap((r) => (Array.isArray(r[idx]) ? r[idx] : [r[idx]])),
            ),
          ],
          cur,
          change,
        );
      panel.replaceChildren(
        tabs(keys, section, (k) => {
          section = k;
          show();
        }),
        section === "replace"
          ? stack(
              ...[
                ["替換後", data.upgrades],
                ["停用後", data.removals],
              ].map(([title, rr]) =>
                card(
                  title,
                  rr.length
                    ? table(["調整項目", "原值", "調整後", "差值", "變化"], rr)
                    : empty("沒有可列出的替換結果。"),
                ),
              ),
              small(data.reference || ""),
            )
          : stack(
              row(
                pick(4, filter, "全部乘區", (v) => {
                  filter = v;
                  show();
                }),
                pick(0, category, "全部來源", (v) => {
                  category = v;
                  show();
                }),
              ),
              table(
                ["來源", "名稱", "詞綴", "數值"],
                rows
                  .filter(
                    (r) =>
                      (!filter || r[4].includes(filter)) &&
                      (!category || r[0] === category),
                  )
                  .map((r) => [
                    r[0],
                    el("details", "", el("summary", "", r[1]), r[5]),
                    r[2],
                    r[3],
                  ]),
              ),
            ),
      );
    }
    const hit = elements.map(([key, zh, col]) => [
      zh,
      Object.entries(data.hit_parts || {})
        .filter(([k]) => k.includes(key))
        .reduce((s, [, v]) => s + v, 0),
      col,
    ]);
    const sum = hit.reduce((s, [, v]) => s + v, 0),
      segment = el("div", "segment");
    for (const [zh, v, col] of hit) {
      const i = el("i");
      i.style.width = (100 * v) / sum + "%";
      i.style.background = "var(--" + col + ")";
      i.title = zh + " " + fmt(v);
      segment.append(i);
    }
    detail.replaceChildren(
      card(
        "單次命中傷害構成",
        stack(
          segment,
          row(
            ...hit
              .filter((x) => x[1])
              .map(([k, v]) => small(k + " " + fmt((100 * v) / sum, 1) + "%")),
          ),
          table(["屬性", "數值"], data.metrics),
        ),
      ),
      card(
        "核心傷害乘區",
        stack(
          grid(
            "quarters",
            ...Object.entries(data.zones).map(([name, values]) =>
              el(
                "div",
                "tile stack",
                small(name),
                el("b", "num", values[0] || "—"),
                values.length > 1
                  ? el(
                      "details",
                      "",
                      el("summary", "", "其他分項"),
                      ...values.slice(1).map((v) => el("p", "", v)),
                    )
                  : null,
              ),
            ),
          ),
          el(
            "details",
            "",
            el("summary", "", "完整算式與分項"),
            table(["乘區", "計算值"], [...data.equation, ...data.factors]),
          ),
        ),
      ),
      panel,
    );
    show();
  };
  const cache = state.skillCache;
  if (cache.has(group.id)) draw(cache.get(group.id));
  else {
    const load = async () => {
      detail.replaceChildren(empty("正在讀取技能乘區…"));
      try {
        const d = await run("skill/detail", { group: group.id });
        cache.set(group.id, d);
        draw(d);
      } catch (err) {
        detail.replaceChildren(
          card(
            "技能詳情",
            stack(small(err.message), btn("讀取技能詳情", load)),
          ),
        );
      }
    };
    if (group.enabled && !state.job) load();
    else
      detail.replaceChildren(
        empty(
          group.enabled
            ? "作業進行中，完成後可讀取技能詳情。"
            : "此技能群組已停用。",
        ),
        group.enabled ? btn("讀取技能詳情", load) : text(""),
      );
  }
}
