import { api } from "./api.js";
export const state = {
  page: "dashboard",
  data: {},
  character: null,
  skillCache: new Map(),
  job: null,
};
export const events = new EventTarget();
export function go(page) {
  state.page = page;
  events.dispatchEvent(new Event("navigate"));
}
let timer;
export function toast(message) {
  const box = document.querySelector("#toast");
  box.textContent = message;
  box.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (box.hidden = true), 5000);
}
export async function run(path, params) {
  if (state.job) throw new Error("已有作業正在執行，可在頂欄取消。");
  state.job = { id: null };
  events.dispatchEvent(new Event("busy"));
  try {
    const { job_id } = await api(path, params);
    state.job.id = job_id;
    events.dispatchEvent(new Event("busy"));
    while (true) {
      await new Promise((resolve) => setTimeout(resolve, 350));
      const job = await api("jobs/" + job_id);
      if (job.status === "done") return job.result;
      if (job.status === "error" || job.status === "cancelled")
        throw new Error(job.error || "已取消作業。");
      if (
        job.progress &&
        state.job.progress?.completed !== job.progress.completed
      ) {
        state.job.progress = job.progress;
        events.dispatchEvent(new Event("busy"));
      }
    }
  } finally {
    state.job = null;
    events.dispatchEvent(new Event("busy"));
  }
}
export function applyPrefs(prefs) {
  Object.assign(state.data.prefs, prefs);
  const { theme, font } = state.data.prefs;
  document.documentElement.dataset.theme = theme || "obsidian";
  document.documentElement.style.fontSize = (font || 14) + "px";
  events.dispatchEvent(new Event("theme"));
}
