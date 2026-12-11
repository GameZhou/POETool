import { api } from "./api.js";
import { applyPrefs, events, go, run, state, toast } from "./state.js";
import {
  $,
  el,
  text,
  small,
  btn,
  row,
  stack,
  empty,
  icon,
  drawer,
  closeDrawer,
  searchable,
  on,
} from "./components.js";
import { dashboard } from "./views/dashboard.js";
import { skills } from "./views/skills.js";
import { gear } from "./views/gear.js";
import { compare } from "./views/compare.js";
import { craft } from "./views/craft.js";
import { simulation } from "./views/simulation.js";
import { tools } from "./views/tools.js";
const pages = {
  dashboard: ["角色總覽", dashboard],
  skills: ["技能與乘區", skills],
  gear: ["裝備與提升", gear],
  compare: ["構築對比", compare],
  craft: ["裝備製作工坊", craft],
  simulation: ["模擬做裝", simulation],
  tools: ["資料與正則", tools],
};
function navigate() {
  for (const n of $("nav").querySelectorAll("button")) {
    const active = n.dataset.page === state.page;
    n.classList.toggle("active", active);
    if (active) n.setAttribute("aria-current", "page");
    else n.removeAttribute("aria-current");
  }
  const view = el("div", "view");
  $("main").replaceChildren(view);
  $("main").scrollTop = 0;
  Promise.resolve(pages[state.page][1](view)).catch((e) =>
    view.append(empty(e.message)),
  );
}
function shell() {
  const c = state.character,
    d = state.data,
    g = c?.groups.find((g) => g.primary),
    date = c?.updated ? new Date(c.updated) : null;
  $("patch").textContent = d.rules.includes("預覽") ? "1.0 預覽" : d.patch;
  $("patch").title = d.rules;
  $("character").replaceChildren(
    ...(c
      ? [
          el("i", "dot"),
          text(
            ["Lv." + (c.level ?? "—"), c.role, g?.name]
              .filter(Boolean)
              .join(" · "),
          ),
          small(
            date?.toLocaleTimeString("zh-TW", {
              hour: "2-digit",
              minute: "2-digit",
              hour12: false,
            }) + " 已快取",
          ),
          text("▾", "goldtext"),
        ]
      : ["選擇角色 ▾"]),
  );
  $("character").title = c
    ? [c.name, date?.toLocaleString("zh-TW")].join("　")
    : "匯入或選擇角色";
  $("engine").textContent =
    "詞庫 " + d.patch + " · " + (d.engine ? "離線就緒" : "引擎未就緒");
  $("engine").previousElementSibling.style.background = d.engine
    ? "var(--ok)"
    : "var(--warn)";
  $("theme").textContent = d.prefs.theme === "parchment" ? "☾" : "☼";
  $("update").hidden = !d.update;
  busy();
}
function busy() {
  const b = $("refresh");
  b.textContent = state.job ? "取消作業" : "↻ 更新分析";
  b.disabled = !!state.job && !state.job.id;
  $("drawerCancel").hidden = !state.job?.id;
  const bar = $("jobProgress"),
    stage = $("jobStage"),
    progress = state.job?.progress;
  bar.hidden = stage.hidden = !state.job;
  if (progress) {
    const { completed, total, label } = progress;
    stage.textContent = `第 ${completed + 1}/${total} 步 · ${label}`;
    bar.setAttribute("aria-valuenow", Math.round((100 * completed) / total));
    bar.setAttribute("aria-valuetext", stage.textContent);
    bar.style.setProperty("--completed", completed / total);
  } else {
    stage.textContent = state.job ? "作業中…" : "";
    bar.removeAttribute("aria-valuenow");
    bar.removeAttribute("aria-valuetext");
  }
  bar.title = stage.textContent;
}
async function cancel() {
  if (state.job?.id) await api("jobs/" + state.job.id + "/cancel", {});
}
async function analyse(source) {
  if (!source.trim()) throw new Error("請選擇存檔或輸入分享碼。");
  closeDrawer();
  const snapshot = await run("character/analyse", { source: source.trim() });
  state.character = snapshot;
  state.skillCache = new Map();
  if (
    snapshot.source.toLowerCase().endsWith(".xml") &&
    !state.data.saves.includes(snapshot.source)
  )
    state.data.saves.unshift(snapshot.source);
  shell();
  go("dashboard");
  toast("角色分析已更新。");
}
function importDialog(slotHandler = null) {
  const d = state.data,
    raw = el("textarea");
  raw.placeholder = "貼上 PoB2 分享碼或公開角色連結";
  const submit = async (s) => {
    if (!s.trim()) throw new Error("請輸入分享碼或選擇存檔。");
    closeDrawer();
    if (slotHandler) {
      await slotHandler(s.trim());
      toast("已匯入參考構築。");
    } else await analyse(s);
  };
  drawer(
    slotHandler ? "匯入對比構築" : "匯入角色",
    raw,
    btn(
      slotHandler ? "匯入至新槽位" : "匯入並分析",
      () => submit(raw.value),
      "gold",
    ),
    row(
      btn("選擇 XML、BUILD 或 TXT", async () => {
        const p = await api("dialog/pick", { kind: "file" });
        if (p.source) await submit(p.source);
      }),
      d.sample ? btn("載入範例構築", () => submit(d.sample)) : null,
    ),
  );
  raw.focus();
}
async function guide() {
  const guideText = await api("guide");
  drawer(
    "工坊指南",
    el("pre", "preserve", guideText),
    btn("下次啟動時略過指南", async () => {
      await api("prefs", { skipGuide: true });
      closeDrawer();
    }),
  );
}
async function prefs(change) {
  applyPrefs(await api("prefs", change));
  shell();
}
async function init() {
  state.data = await api("bootstrap");
  state.page = state.data.page;
  state.character = state.data.snapshot;
  applyPrefs(state.data.prefs);
  for (const [id, [title]] of Object.entries(pages)) {
    if (id === "dashboard" || id === "craft")
      $("nav").append(
        el("div", "navgroup", id === "dashboard" ? "角色分析" : "鍛造與資料庫"),
      );
    const b = btn([icon(id), text(title)], () => go(id));
    b.title = title;
    b.ariaLabel = title;
    b.dataset.page = id;
    $("nav").append(b);
  }
  const dc = btn("取消作業", cancel);
  dc.id = "drawerCancel";
  dc.hidden = true;
  $("close").before(dc);
  events.addEventListener("navigate", navigate);
  events.addEventListener("busy", busy);
  on($("import"), "click", () => {
    const h = state.importSlot;
    state.importSlot = null;
    importDialog(h);
  });
  on($("close"), "click", closeDrawer);
  on($("refresh"), "click", () =>
    state.job
      ? cancel()
      : state.character
        ? analyse(state.character.source)
        : importDialog(),
  );
  on($("theme"), "click", () =>
    prefs({
      theme: state.data.prefs.theme === "parchment" ? "obsidian" : "parchment",
    }),
  );
  on($("larger"), "click", () =>
    prefs({ font: (state.data.prefs.font || 14) + 1 }),
  );
  on($("smaller"), "click", () =>
    prefs({ font: (state.data.prefs.font || 14) - 1 }),
  );
  on($("resetFont"), "click", () => prefs({ font: 14 }));
  on($("raw"), "click", async () =>
    drawer(
      "原始角色報告",
      el("pre", "", JSON.stringify(await api("report"), null, 2) || "尚無報告"),
    ),
  );
  on($("guide"), "click", guide);
  on(document, "keydown", (e) => {
    if (e.key === "F1") {
      e.preventDefault();
      return guide();
    }
  });
  on($("character"), "click", () => {
    const c = state.character;
    const files = () =>
      searchable(
        "本機角色存檔",
        state.data.saves.map((p) => [p, p.split(/[\\/]/).pop(), p]),
        analyse,
      );
    drawer(
      "目前角色",
      c
        ? stack(
            el("h3", "", c.name),
            small("上次分析　" + new Date(c.updated).toLocaleString("zh-TW")),
          )
        : empty("尚未載入角色。"),
      btn("選擇本機存檔", files),
      btn("變更存檔目錄", async () => {
        const r = await api("dialog/pick", { kind: "dir" });
        state.data.saves = r.saves;
        files();
      }),
      btn("匯入其他角色", () => importDialog()),
    );
  });
  on($("pob"), "click", async () => {
    try {
      await run("character/open-pob", {
        source: state.character?.source || "",
      });
      toast("已啟動 PoB2。");
    } catch (err) {
      drawer(
        "開啟 PoB2",
        small(err.message),
        btn("選擇編輯器", async () => {
          const p = await api("dialog/pick", { kind: "launcher" });
          if (p.source) {
            closeDrawer();
            $("pob").click();
          }
        }),
      );
    }
  });
  on($("update"), "click", async () => {
    const r = await run("update/check", {});
    drawer(
      "程式更新",
      text("版本 " + r.version),
      r.changed.length
        ? btn("安裝更新", async () => {
            await run("update/install", {});
            drawer("程式更新", text("安裝完成，重新啟動工坊以使用新版。"));
          })
        : text("目前已是最新版。"),
    );
  });
  shell();
  navigate();
  if (state.data.guide) await guide();
}
init().catch((e) => $("main").replaceChildren(empty(e.message)));
