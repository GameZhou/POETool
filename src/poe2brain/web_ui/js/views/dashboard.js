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
  pct,
  bar,
  track,
  icon,
  elements,
} from "../components.js";
import { state, go } from "../state.js";
function kpi(title, glyph, value, note) {
  return el(
    "article",
    "kpi",
    el("div", "cardhead", title, icon(glyph)),
    value,
    small(note),
  );
}
export function dashboard(root) {
  const c = state.character,
    sc = c?.scenarios || {},
    boss = sc.boss || sc.configured || {},
    s = boss.stats || {},
    d = boss.damage || s;
  const primary = c?.groups.find((g) => g.primary),
    prev = c?.previous.combined_dps ?? c?.previous.CombinedDPS;
  const resist = el(
    "div",
    "resists",
    elements.slice(1).map(([k, zh]) => {
      const v = s[k + "Resist"],
        target = s[k + "ResistMax"] ?? 75;
      const n = text(
        zh[0] + " " + pct(v),
        v != null && v < target ? "bad" : "",
      );
      n.title = zh + "抗性 · 上限 " + pct(target);
      return n;
    }),
  );
  const pool = el(
    "strong",
    "",
    text(fmt(s.Life), "life"),
    text(" / ", "muted"),
    text(fmt(s.EnergyShield), "shield"),
  );
  const delta =
    prev > 0 && d.CombinedDPS != null
      ? "　" + ((d.CombinedDPS / prev - 1) * 100).toFixed(1) + "%（上次）"
      : "";
  const max = Math.max(
    1,
    ...elements
      .map(([k]) => Number(s[k + "MaximumHitTaken"]) || 0)
      .filter(Number.isFinite),
  );
  const hits = elements.map(([k, zh, col]) =>
    s.ChaosInoculation && k === "Chaos"
      ? row(text(zh), text("免疫", "good"))
      : bar(zh, s[k + "MaximumHitTaken"], max, "var(--" + col + ")"),
  );
  const scenarios = grid(
    "pair",
    ...["mapping", "boss"].map((k, i) => {
      const a = sc[k]?.damage || sc[k]?.stats || {},
        uptime = i ? 0.5 : 0.7;
      return el(
        "div",
        "tile stack",
        small(i ? "首領情境" : "清圖情境"),
        el("b", "num", fmt(a.CombinedDPS) + " DPS"),
        small(
          Math.round(uptime * 100) +
            "% 輸出時間 ≈ " +
            fmt(a.CombinedDPS == null ? null : a.CombinedDPS * uptime),
        ),
      );
    }),
  );
  const spirit =
    s.SpiritReserved ??
    (s.Spirit != null && s.SpiritUnreserved != null
      ? s.Spirit - s.SpiritUnreserved
      : null);
  const sustain =
    s.ManaPerSecondCost > 0
      ? Math.min(1, s.ManaRegenRecovery / s.ManaPerSecondCost)
      : null;
  root.replaceChildren(
    head(
      "角色總覽",
      c
        ? [c.name, "等級 " + (c.level ?? "—"), c.role, primary?.name]
            .filter(Boolean)
            .join("　·　")
        : "匯入角色即可檢視 PoB2 分析。",
    ),
    ...(!c
      ? [
          el(
            "div",
            "actions",
            btn(
              "匯入第一個角色",
              () => document.querySelector("#import").click(),
              "gold",
            ),
          ),
        ]
      : []),
    grid(
      "kpis",
      kpi(
        "綜合每秒傷害",
        "skills",
        el("strong", "goldtext", fmt(d.CombinedDPS)),
        (primary?.name || "主技能") + " · 暴擊 " + pct(d.CritChance) + delta,
      ),
      kpi(
        "有效生命",
        "gear",
        el("strong", "", fmt(s.TotalEHP)),
        "閃避 " + pct(s.EvadeChance) + " · 格擋 " + pct(s.EffectiveBlockChance),
      ),
      kpi(
        "生命 / 能量護盾",
        "life",
        pool,
        el(
          "div",
          "stack",
          el(
            "div",
            "pooltrack",
            track((100 * s.Life) / (s.Life + s.EnergyShield), "var(--life)"),
          ),
          "總池 " + fmt(s.Life == null ? null : s.Life + (s.EnergyShield || 0)),
        ),
      ),
      kpi("四抗達標", "resist", resist, "依各元素的抗性上限檢查"),
    ),
    grid(
      "split",
      card(
        "單次承傷上限",
        small("滿資源 · " + (sc.boss ? "首領情境" : "存檔設定")),
        stack(...hits),
      ),
      stack(
        card("實戰雙情境", scenarios),
        card(
          "資源與循環",
          grid(
            "resourcegrid",
            stack(
              row("精魂保留", text(fmt(spirit) + " / " + fmt(s.Spirit), "num")),
              track(
                (100 * spirit) / s.Spirit,
                s.SpiritUnreserved < 0 ? "var(--danger)" : "var(--spirit)",
              ),
              small(
                text(
                  s.SpiritUnreserved < 0
                    ? "精魂不足 " +
                        fmt(-s.SpiritUnreserved) +
                        " · 請檢查技能保留"
                    : "可用精魂 " + fmt(s.SpiritUnreserved),
                  s.SpiritUnreserved < 0 ? "bad" : "",
                ),
              ),
            ),
            stack(
              row(
                "魔力續航",
                text(pct(sustain == null ? null : sustain * 100), "num"),
              ),
              track(sustain * 100, "var(--mana)"),
              small(
                "每秒回復 " +
                  fmt(s.ManaRegenRecovery, 1) +
                  " / 消耗 " +
                  fmt(s.ManaPerSecondCost, 1),
              ),
            ),
            stack(
              row(
                "能量護盾充能",
                text(fmt(s.EnergyShieldRecharge, 1) + " / 秒", "num"),
              ),
              small("充能延遲 " + fmt(s.EnergyShieldRechargeDelay, 2) + " 秒"),
            ),
          ),
        ),
      ),
    ),
    card(
      "下一步提升",
      c?.actions.length
        ? grid(
            "thirds",
            ...c.actions.map(([type, name, detail]) =>
              btn(
                stack(small(type), el("b", "", name), text(detail)),
                () => {
                  state.gearFocus = type === "天賦" ? "rank" : "gear";
                  go(type === "輔助寶石" ? "skills" : "gear");
                },
                "actioncard",
              ),
            ),
          )
        : empty("分析完成後，這裡會列出有收益的調整。"),
    ),
  );
}
