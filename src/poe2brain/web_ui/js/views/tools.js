import { api, query } from "../api.js";
import { state, run, toast } from "../state.js";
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
  table,
  tabs,
  on,
  drawer,
  track,
} from "../components.js";
const nav = [
  ["regex", "正則工坊"],
  ["affixes", "詞綴列表"],
  ["bases", "基底推薦"],
  ["gems", "技能寶石"],
  ["translate", "裝備翻譯"],
  ["release", "編年史 1.0"],
];
const modes = {
  換界石: ["階級", "群怪大小", "物品稀有度", "換界石掉落", "復活次數"],
  碑牌: ["使用次數"],
  裝備: ["物品等級", "品質", "插槽", "移動速度"],
  自訂測試: [],
};
let tab = "regex",
  slug = "Bows",
  groups,
  releaseData,
  gems;
let regex = {
  mode: "換界石",
  slug: "Waystones_top_tier",
  lang: 1,
  logic: "或",
  exclude: false,
  terms: [],
  field: "階級",
  min: "",
  max: "",
  pattern: "",
  sample: "",
};
const matches = (row, q) =>
  row.join(" ").toLowerCase().includes(q.toLowerCase().trim());
const area = (placeholder) => {
  const a = el("textarea");
  a.placeholder = placeholder;
  return a;
};
const copy = async (v) => {
  await navigator.clipboard.writeText(v);
  toast("已複製到剪貼簿。");
};
function source(url) {
  if (!url?.startsWith("https://poe2db.tw/")) return null;
  const a = el("a", "goldtext", "編年史來源 ↗");
  a.href = url;
  a.target = "_blank";
  a.rel = "noreferrer noopener";
  return a;
}
export async function tools(root) {
  const panel = el("div", "stack");
  root.replaceChildren(
    head("資料與正則"),
    tabs(nav, tab, (k) => {
      tab = k;
      tools(root).catch((e) => toast(e.message));
    }),
    panel,
  );
  groups ??= await query("tools/catalogue", { tab: "groups" });
  if (!panel.isConnected) return;
  if (tab === "regex") return regexView(panel);
  if (tab === "release") return releaseView(panel);
  if (tab === "translate") {
    const raw = area("貼上簡體或繁體裝備文字"),
      out = area("PoB 裝備文字"),
      note = small("");
    out.readOnly = true;
    let seq = 0;
    on(raw, "input", async () => {
      const n = ++seq,
        [v, unknown] = await api("tools/translate", { text: raw.value });
      if (n === seq) {
        out.value = v;
        note.textContent = unknown.length
          ? "請核對未辨識的原文行　" + unknown.join("、")
          : "";
      }
    });
    panel.append(
      grid(
        "grid2",
        card("裝備原文", raw),
        card(
          "英文裝備文字",
          stack(
            out,
            note,
            btn("複製翻譯", () => copy(out.value)),
          ),
        ),
      ),
    );
    return;
  }
  const q = input("search", "", "搜尋詞綴、基底或寶石"),
    out = el("div", "stack");
  const tabNow = tab;
  panel.append(
    row(
      tab !== "gems"
        ? select(groups, slug, (v) => {
            slug = v;
            return tools(root);
          })
        : null,
      q,
    ),
    out,
  );
  let records;
  if (tab === "gems") {
    gems ??= await query("tools/catalogue", { tab });
    records = gems;
  } else records = await query("tools/catalogue", { tab, group: slug });
  function draw() {
    if (!out.isConnected) return;
    if (tabNow === "gems") {
      const found = records.filter((r) => matches(r, q.value));
      out.replaceChildren(
        small(found.length + " 顆寶石"),
        table(
          ["寶石名稱", "類別", "英文名稱"],
          found.map((r) => [
            btn(r[1] || r[0], () =>
              drawer(
                r[1] || r[0],
                text(r[3], "badge"),
                text(r[0]),
                small("簡體　" + r[2]),
                source("https://poe2db.tw/tw/" + encodeURIComponent(r[4])),
              ),
            ),
            r[3],
            r[0],
          ]),
        ),
      );
      return;
    }
    if (tabNow === "bases") {
      const found = records.filter((r) => matches(r, q.value));
      out.replaceChildren(
        table(
          ["基底", "英文名稱", "基底屬性"],
          found.map((r) => [
            btn(r[2] || r[1], async () =>
              drawer(
                r[2] || r[1],
                text(r[4]),
                table(
                  ["推薦詞綴", "階級", "物等", "位置"],
                  await query("tools/catalogue", {
                    tab: "recommend",
                    group: slug,
                    base: r[0],
                  }),
                ),
              ),
            ),
            r[1],
            r[4],
          ]),
        ),
      );
      return;
    }
    const found = records.filter((f) =>
      matches([f.name, f.pool, f.side, ...f.tiers.flat()], q.value),
    );
    out.replaceChildren(
      small(found.length + " 組詞綴"),
      ...found.map((f) =>
        el(
          "details",
          "",
          el("summary", "", f.name + "　·　" + f.side + "　" + f.pool),
          table(
            ["階級", "需求物等", "權重", "詞綴"],
            f.tiers.map(([t, l, w, s]) => [f.pool ? "T" + t : t, l, w, s]),
          ),
        ),
      ),
    );
  }
  on(q, "input", draw);
  draw();
}
async function releaseView(panel) {
  releaseData ??= await query("tools/catalogue", { tab: "release" });
  if (!panel.isConnected) return;
  const d = releaseData,
    q = input("search", "", "搜尋名稱、別名與效果"),
    list = el("div", "sectionlist"),
    detail = el("div", "stack");
  const graph = () => {
    const cv = el("canvas", "treeplot");
    drawer("天賦樹位置圖", cv);
    requestAnimationFrame(() => {
      const w = cv.clientWidth,
        h = cv.clientHeight,
        g = d.passive_graph,
        nodes = g.nodes,
        xs = nodes.map((n) => n[0]),
        ys = nodes.map((n) => n[1]);
      const lowX = Math.min(...xs),
        highX = Math.max(...xs),
        lowY = Math.min(...ys),
        highY = Math.max(...ys),
        z = Math.min((w - 16) / (highX - lowX), (h - 16) / (highY - lowY));
      const dp = devicePixelRatio || 1;
      cv.width = w * dp;
      cv.height = h * dp;
      const ctx = cv.getContext("2d");
      ctx.scale(dp, dp);
      const pts = nodes.map((n) => [
        w / 2 + (n[0] - (highX + lowX) / 2) * z,
        h / 2 + (n[1] - (highY + lowY) / 2) * z,
      ]);
      const style = getComputedStyle(cv);
      ctx.strokeStyle = style.getPropertyValue("--bd-strong");
      ctx.beginPath();
      for (const [a, b] of g.edges) {
        ctx.moveTo(...pts[a]);
        ctx.lineTo(...pts[b]);
      }
      ctx.stroke();
      ctx.fillStyle = style.getPropertyValue("--gold");
      for (const [x, y] of pts) ctx.fillRect(x - 1, y - 1, 2, 2);
    });
  };
  const show = (r) =>
    detail.replaceChildren(
      ...(r
        ? [
            text(r.group + " · " + r.section, "goldtext"),
            el("h2", "", r.name),
            ...r.lines.map((l) => el("p", "", l)),
            source(r.source),
          ]
        : [empty("沒有符合的資料。")]
      ).filter(Boolean),
    );
  const filter = () => {
    const found = d.records.filter((r) =>
      matches(
        [r.name, r.slug, r.section, ...(r.aliases || []), ...r.lines],
        q.value,
      ),
    );
    list.replaceChildren(
      ...found.map((r) => btn(r.name, () => show(r), "listbtn")),
    );
    show(found[0]);
  };
  panel.replaceChildren(
    row(
      q,
      btn("天賦樹位置圖", graph),
      small("編年史 " + d.patch + " · " + d.retrieved.slice(0, 10)),
    ),
    grid("skill-layout", card("條目", list), el("section", "card", detail)),
  );
  on(q, "input", filter);
  filter();
}
async function regexView(panel) {
  const r = regex,
    box = el("div", "stack"),
    output = area("產生的倉庫搜尋式"),
    feedback = small(""),
    meter = el("div"),
    chips = el("div", "chips scroll"),
    search = input("search", "", "篩選詞綴");
  const manual = r.mode === "自訂測試",
    sample = area("貼上裝備文字測試");
  sample.value = r.sample;
  output.value = r.pattern;
  let seq = 0;
  const persist = async (book) => {
    await api("prefs", { regexNotebook: book });
    state.data.prefs.regexNotebook = book;
  };
  const notebook = () => state.data.prefs.regexNotebook || {};
  const presets = () => {
    const book = notebook(),
      name = input("text", "", "設定檔名稱");
    drawer(
      "正則設定檔",
      name,
      btn("儲存目前設定", async () => {
        const key = name.value.trim();
        if (!key) throw new Error("請輸入設定檔名稱。");
        const next = {
          ...book,
          profiles: { ...book.profiles, [key]: structuredClone(r) },
        };
        await persist(next);
        presets();
      }),
      ...Object.entries(book.profiles || {}).map(([k, v]) =>
        btn(k, () => {
          regex = structuredClone(v);
          document.querySelector("#drawer").close();
          return regexView(panel);
        }),
      ),
    );
  };
  function length() {
    const n = [...output.value].length;
    feedback.textContent = n + " / 50 字元" + (n > 50 ? "　超過倉庫長度" : "");
    meter.replaceChildren(
      track(
        2 * n,
        n > 50 ? "var(--danger)" : n > 40 ? "var(--warn)" : "var(--ok)",
      ),
    );
  }
  async function generate() {
    const id = ++seq;
    if (!manual) {
      const expression = await api("tools/regex", r);
      if (id !== seq || !box.isConnected) return;
      r.pattern = output.value = expression;
    }
    length();
  }
  const change = async (mode, group, lang) => {
    Object.assign(r, {
      mode,
      slug: group,
      lang,
      terms: [],
      field: modes[mode][0] || "",
      min: "",
      max: "",
    });
    await regexView(panel);
  };
  const types =
    r.mode === "換界石"
      ? groups.filter(([k]) => k.startsWith("Waystones"))
      : r.mode === "碑牌"
        ? groups.filter(([k]) => k.includes("Tablet"))
        : groups;
  const field = select(modes[r.mode], r.field, (v) => {
    r.field = v;
    return generate();
  });
  const min = input("number", r.min, "下限"),
    max = input("number", r.max, "上限");
  for (const [control, key] of [
    [min, "min"],
    [max, "max"],
  ])
    on(control, "input", () => {
      r[key] = control.value;
      return generate();
    });
  on(output, "input", () => {
    r.pattern = output.value;
    length();
  });
  on(sample, "input", () => (r.sample = sample.value));
  panel.replaceChildren(box);
  box.append(
    row(
      select(Object.keys(modes), r.mode, (v) =>
        change(
          v,
          v === "換界石"
            ? "Waystones_top_tier"
            : v === "碑牌"
              ? groups.find(([k]) => k.includes("Tablet"))[0]
              : "Bows",
          r.lang,
        ),
      ),
      !manual ? select(types, r.slug, (v) => change(r.mode, v, r.lang)) : null,
      select(
        [
          [1, "繁體"],
          [2, "簡體"],
          [0, "English"],
        ],
        r.lang,
        (v) => change(r.mode, r.slug, +v),
      ),
      btn("設定檔", presets),
      btn("備忘錄", () => {
        const a = area("儲存本機備忘錄");
        a.value = notebook().memo || "";
        drawer(
          "備忘錄",
          a,
          btn("儲存", async () => {
            await persist({ ...notebook(), memo: a.value });
            toast("已儲存備忘錄。");
          }),
        );
      }),
    ),
  );
  if (!manual) {
    const families = await query("tools/catalogue", {
      tab: "chips",
      group: r.slug,
      lang: r.lang,
    });
    if (!box.isConnected) return;
    // The stash regex uses only the first clause of each compound affix.
    const choices = families.map((f) => ({
      name: f.name.split(" / ", 1)[0],
      term: f.tiers[0][3],
    }));
    const render = () => {
      chips.replaceChildren(
        ...choices
          .filter(({ name }) => matches([name], search.value))
          .map(({ name, term }) => {
            const active = r.terms.includes(term);
            const b = btn(
              name,
              () => {
                r.terms = active
                  ? r.terms.filter((v) => v !== term)
                  : [...r.terms, term];
                render();
                return generate();
              },
              active ? "selected" : "",
            );
            b.setAttribute("aria-pressed", active);
            return b;
          }),
      );
    };
    on(search, "input", render);
    box.append(
      card(
        "詞綴條件",
        stack(
          row(
            select(["或", "和"], r.logic, (v) => {
              r.logic = v;
              return generate();
            }),
            select(
              [
                ["0", "高亮符合項目"],
                ["1", "排除符合項目"],
              ],
              +r.exclude,
              (v) => {
                r.exclude = v === "1";
                return generate();
              },
            ),
            field,
            min,
            max,
          ),
          search,
          chips,
        ),
      ),
    );
    render();
  }
  box.append(
    card(
      "倉庫搜尋式",
      stack(
        output,
        meter,
        row(
          feedback,
          btn("複製搜尋式", () => copy(output.value)),
        ),
      ),
    ),
    card(
      "裝備測試",
      stack(
        sample,
        row(
          btn("測試搜尋式", async () => {
            const [pass] = await run("tools/test", {
              pattern: output.value,
              sample: sample.value,
            });
            toast(pass ? "符合搜尋式" : "未符合搜尋式");
          }),
          btn("神聖模擬", async () =>
            drawer(
              "神聖模擬",
              el("pre", "", await api("tools/regex", { divine: sample.value })),
            ),
          ),
        ),
      ),
    ),
  );
  await generate();
}
