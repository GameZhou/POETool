import { api, query } from "../api.js";
import { state, run, toast } from "../state.js";
import { chooseTemplate } from "./craft_templates.js";
import { craftAffixes } from "./craft_affixes.js";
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
  select,
  lines,
  drawer,
  searchable,
  tabs,
  on,
  track,
} from "../components.js";
let bases,
  base = "",
  ilvl = 82,
  rarity = "auto",
  group = "target",
  options = [],
  caps = [3, 3],
  objective = "dps";
let renderSlot = craftAffixes({ options: [], types: [] }, "", ilvl);
let sets,
  template,
  fractured,
  desecrated,
  result,
  session,
  reason = "",
  rev = 0;
function reset() {
  template = null;
  sets = { initial: Array(6).fill(null), target: Array(6).fill(null) };
  fractured = desecrated = null;
  result = session = null;
  reason = "";
}
reset();
async function loadPool(slot = "") {
  const id = ++rev,
    p = await query("craft/pool", { base, ilvl, slot });
  if (id !== rev) return;
  usePool(p);
  if (p.initial) {
    sets.initial = p.initial;
    rarity = p.rarity;
    fractured = p.fractured;
    desecrated = p.desecrated;
    reason = p.reason;
  }
}
function usePool(pool) {
  options = pool.options;
  caps = pool.caps;
  renderSlot = craftAffixes(pool, base, ilvl);
}
export function follow(plan) {
  const raw = el("textarea"),
    out = el("div", "stack");
  let attempts = 0;
  raw.placeholder = "貼上遊戲內 Ctrl+C 複製的裝備文字";
  const check = async (record) => {
    if (!raw.value.trim()) throw new Error("請先貼上裝備文字。");
    const n = attempts + Number(record);
    out.replaceChildren(
      lines(
        await run("craft/follow", {
          session: plan,
          text: raw.value,
          attempts: n,
        }),
      ),
    );
    attempts = n;
  };
  drawer(
    "逐步跟做",
    small((plan.labels || []).join(" / ")),
    raw,
    row(
      btn("核對目前裝備", () => check(false), "gold"),
      btn("已操作一次並核對", () => check(true)),
    ),
    out,
  );
}
export async function craft(root) {
  root.replaceChildren(head("裝備製作工坊"), empty("正在讀取本機製作詞池…"));
  bases ??= await api("craft/pool");
  if (state.craftItem) {
    const item = state.craftItem;
    state.craftItem = null;
    const b = bases.find((x) => x[2] === item.baseName);
    if (b) {
      base = b[0];
      ilvl = item.itemLevel || 82;
      reset();
      await loadPool(item.slot);
    } else toast("目前詞池未收錄這個基底。");
  }
  if (!root.isConnected) return;
  function draw(focusSlot = -1) {
    const current = bases.find((x) => x[0] === base),
      level = input("number", ilvl, "物品等級");
    level.min = 1;
    level.max = 100;
    on(level, "change", async () => {
      const n = Number(level.value);
      if (!Number.isInteger(n) || n < 1 || n > 100) {
        level.value = ilvl;
        throw new Error("請輸入 1–100 的物品等級。");
      }
      ilvl = n;
      template = null;
      result = session = null;
      if (base) {
        await loadPool();
        const valid = new Set(options.map((x) => x[0]));
        for (const k of ["initial", "target"])
          sets[k] = sets[k].map((x) => (valid.has(x) ? x : null));
        if (!sets.initial.includes(fractured)) fractured = null;
        if (!sets.initial.includes(desecrated)) desecrated = null;
      }
      draw();
    });
    const chooseBase = () =>
      searchable("選擇物品基底", bases, async (id) => {
        base = id;
        reset();
        rarity = "auto";
        await loadPool();
        draw();
      });
    const templates = () =>
      chooseTemplate(ilvl, (chosen, id, pool) => {
        if (!root.isConnected) return;
        if (
          !chosen.target.every(
            (key) => !key || pool.options.some(([k]) => k === key),
          )
        )
          throw new Error("詞池已更新，請重新選擇模板。");
        ++rev;
        if (base !== id) {
          reset();
          rarity = "auto";
        }
        base = id;
        usePool(pool);
        sets.target = [...chosen.target];
        group = "target";
        result = session = null;
        const variant = chosen.bases.find(([key]) => key === id)?.[1];
        template = variant
          ? { ...chosen, name: chosen.name + " · " + variant }
          : chosen;
        draw();
      });
    const slots = Array.from({ length: 3 }, (_, i) => [i, i + 3])
      .flat()
      .map((i) => {
        const enabled = Boolean(base) && i % 3 < caps[i < 3 ? 0 : 1];
        return renderSlot(
          i,
          sets[group],
          enabled,
          (next, tierChange = false) => {
            const previous = sets[group][i];
            if (next === previous) return;
            if (group === "initial" && previous) {
              if (previous === fractured) fractured = tierChange ? next : null;
              if (previous === desecrated)
                desecrated = tierChange ? next : null;
            }
            sets[group][i] = next;
            if (group === "target") template = null;
            result = session = null;
            draw(tierChange ? i : -1);
          },
          focusSlot === i,
        );
      });
    const payload = () => ({
      base,
      ilvl,
      rarity,
      initial: [...sets.initial],
      target: [...sets.target],
      fractured,
      desecrated,
      objective,
    });
    const calculate = async (mode) => {
      if (!base) throw new Error("請先選擇物品基底。");
      if (mode === "initial_upgrade" && !state.character)
        throw new Error("請先匯入角色。");
      const p = payload(),
        key = JSON.stringify(p);
      const r = await run("craft/calculate", { ...p, mode });
      if (key !== JSON.stringify(payload())) return;
      result = r;
      session = r.follow
        ? { ...r.follow, labels: r.targets }
        : mode === "plan" && r.targets.length && r.routes.length
          ? { ...p, labels: r.targets, materials_only: true }
          : null;
      draw();
    };
    const marks = [
      ["", "無"],
      ...sets.initial.flatMap((k, i) =>
        k ? [[k, (i < 3 ? "前綴 " : "後綴 ") + ((i % 3) + 1)]] : [],
      ),
    ];
    const blueprint = card(
      "裝備藍圖",
      stack(
        row(
          btn("選擇裝備模板", templates, "gold"),
          btn(template?.baseName || current?.[1] || "選擇物品基底", chooseBase),
          el("label", "", "物等", level),
        ),
        el(
          "div",
          "itemtitle",
          el("h2", "", template?.baseName || current?.[1] || "尚未選擇基底"),
          template
            ? Object.assign(small("模板　" + template.name), {
                title: [template.baseName, ...template.details].join("\n"),
              })
            : small(current?.[2] || ""),
        ),
        template?.skipped.length
          ? el(
              "div",
              "note",
              "未帶入的目標詞綴",
              ...template.skipped.map((s) => el("div", "", s)),
            )
          : null,
        row(
          el(
            "label",
            "",
            "稀有度",
            select(
              [
                ["auto", "自動判斷"],
                ["normal", "普通"],
                ["magic", "魔法"],
                ["rare", "稀有"],
              ],
              rarity,
              (v) => {
                rarity = v;
                result = session = null;
                draw();
              },
            ),
          ),
        ),
        reason ? text(reason + "，以新底材規劃。", "bad") : null,
        tabs(
          [
            ["initial", "初始詞綴"],
            ["target", "目標詞綴"],
          ],
          group,
          (v) => {
            group = v;
            draw();
          },
        ),
        grid("slotrow", ...slots),
        group === "initial"
          ? row(
              el(
                "label",
                "",
                "破裂",
                select(marks, fractured || "", (v) => {
                  fractured = v;
                  result = session = null;
                  draw();
                }),
              ),
              state.data.rules.includes("預覽")
                ? el(
                    "label",
                    "",
                    "褻瀆",
                    select(marks, desecrated || "", (v) => {
                      desecrated = v;
                      result = session = null;
                      draw();
                    }),
                  )
                : null,
            )
          : null,
        row(
          btn("計算製作路線", () => calculate("plan"), "gold"),
          btn("詞綴命中率", () => calculate("odds")),
        ),
        row(
          select(
            [
              ["dps", "最高每秒傷害"],
              ["ehp", "最高有效生命"],
            ],
            objective,
            (v) => {
              objective = v;
              result = session = null;
              draw();
            },
          ),
          btn("模擬角色換裝", () => calculate("initial_upgrade")),
        ),
      ),
    );
    const steps = result
      ? stack(
          ...(result.routes?.[0]?.steps || []).map((s, i) =>
            stack(
              small(
                "步驟 " +
                  (i + 1) +
                  " · " +
                  (s.chance == null
                    ? "機率未提供"
                    : "過線率 " + fmt(s.chance * 100, 2) + "%"),
              ),
              track(s.chance * 100),
            ),
          ),
          Object.keys(result.units || {}).length
            ? grid(
                "thirds",
                ...Object.entries(result.units).map(([name, n]) =>
                  el(
                    "div",
                    "tile",
                    small(name),
                    el("p", "num", "平均 × " + fmt(n, 2)),
                  ),
                ),
              )
            : null,
          Object.keys(result.units || {}).length
            ? small(
                result.estimate
                  ? "本機報價 · " +
                      result.estimate.league +
                      " · " +
                      result.estimate.date +
                      "　≈ " +
                      fmt(result.estimate.ex, 2) +
                      " 崇高石" +
                      (result.estimate.div == null
                        ? ""
                        : " / " + fmt(result.estimate.div, 2) + " 神聖石")
                  : "本機報價不足以折算這份材料清單。",
              )
            : null,
          session ? btn("開始逐步跟做", () => follow(session), "gold") : null,
          lines(result.lines),
          result.source
            ? Object.assign(el("a", "goldtext", "查看編年史詞綴資料 ↗"), {
                href:
                  "https://poe2db.tw/tw/" + encodeURIComponent(result.source),
                target: "_blank",
                rel: "noopener noreferrer",
              })
            : null,
        )
      : empty("選擇基底與目標詞綴，計算所需材料和製作步驟。");
    root.replaceChildren(
      head("裝備製作工坊"),
      grid("craftlayout", blueprint, card("製作路線", steps)),
      row(
        btn("更新製作資料", async () => {
          const res = await run("craft/sync", {});
          bases = null;
          await craft(root);
          toast("已更新 " + res.mod_groups + " 組詞綴。");
        }),
      ),
    );
  }
  draw();
}
