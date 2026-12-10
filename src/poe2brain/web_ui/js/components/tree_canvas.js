import { api } from "../api.js";
import { events } from "../state.js";
import {
  el,
  text,
  small,
  btn,
  row,
  stack,
  card,
  input,
  select,
  table,
  on,
} from "../components.js";
const cache = new Map();
async function geometry(version) {
  if (!cache.has(version))
    cache.set(
      version,
      api("tree/geometry/" + encodeURIComponent(version))
        .then((data) => ({
          nodes: new Map(data.nodes.map((n) => [n[0], n])),
          edges: data.edges,
        }))
        .catch((e) => {
          cache.delete(version);
          throw e;
        }),
    );
  return cache.get(version);
}
export async function treePair(host, data) {
  const geo = await Promise.all(data.trees.map((t) => geometry(t.treeVersion)));
  if (!host.isConnected) return;
  const sides = data.trees.map((t) => new Set(t.allocatedNodeIds)),
    ids = [...new Set([...sides[0], ...sides[1]])];
  const mode = (id) => (sides[0].has(id) ? (sides[1].has(id) ? 0 : 1) : 2);
  const labels = ["共同", "僅目前", "僅參考"],
    colors = ["--cmp-shared", "--cmp-left", "--cmp-right"];
  const node = (id) => geo[0].nodes.get(id) || geo[1].nodes.get(id);
  const cvs = [el("canvas"), el("canvas")],
    q = input("search", "", "節點 ID 或名稱"),
    info = small(""),
    listing = el("div");
  let scale = 0.02,
    x = 0,
    y = 0,
    selected = null,
    frame = 0,
    filter = "",
    drag = null;
  function draw() {
    frame = 0;
    const style = getComputedStyle(document.documentElement),
      color = (v) => style.getPropertyValue(v).trim();
    cvs.forEach((cv, idx) => {
      const w = cv.clientWidth,
        h = cv.clientHeight,
        dpr = window.devicePixelRatio || 1;
      if (!w || !h) return;
      if (
        cv.width !== Math.round(w * dpr) ||
        cv.height !== Math.round(h * dpr)
      ) {
        cv.width = Math.round(w * dpr);
        cv.height = Math.round(h * dpr);
      }
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const points = geo[idx].nodes,
        s = sides[idx],
        px = (n) => w / 2 + (n[1] - x) * scale,
        py = (n) => h / 2 + (n[2] - y) * scale;
      for (const active of [false, true]) {
        ctx.beginPath();
        ctx.strokeStyle = color(active ? colors[idx + 1] : "--bd");
        ctx.lineWidth = active ? 1.5 : 1;
        for (const [a, b] of geo[idx].edges) {
          if ((s.has(a) && s.has(b)) !== active) continue;
          const p = points.get(a),
            n = points.get(b);
          ctx.moveTo(px(p), py(p));
          ctx.lineTo(px(n), py(n));
        }
        ctx.stroke();
      }
      for (const [id, n] of points) {
        const cx = px(n),
          cy = py(n);
        if (cx < -10 || cx > w + 10 || cy < -10 || cy > h + 10) continue;
        const active = s.has(id),
          r = Math.max(
            active ? 2.5 : 1,
            Math.min(n[5] ? 8 : 5, scale * (n[5] ? 66 : 34)),
          );
        ctx.fillStyle = color(active ? colors[mode(id)] : "--bd-strong");
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fill();
        if ((n[5] && active) || id === selected) {
          ctx.strokeStyle = color("--gold");
          ctx.lineWidth = id === selected ? 2 : 1;
          ctx.beginPath();
          ctx.arc(cx, cy, r + (id === selected ? 5 : 2), 0, Math.PI * 2);
          ctx.stroke();
        }
        if (scale > 0.14 && active && n[5]) {
          ctx.fillStyle = color("--tx");
          ctx.font = '12px "Microsoft JhengHei UI"';
          ctx.fillText(n[3], cx + r + 3, cy);
        }
      }
    });
  }
  function redraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function fit() {
    const points = ids.flatMap((id) =>
      geo.map((g) => g.nodes.get(id)).filter(Boolean),
    );
    if (!points.length) points.push(...geo[0].nodes.values());
    if (!points.length) return;
    const xs = points.map((n) => n[1]),
      ys = points.map((n) => n[2]),
      a = Math.min(...xs),
      b = Math.max(...xs),
      c = Math.min(...ys),
      d = Math.max(...ys);
    x = (a + b) / 2;
    y = (c + d) / 2;
    scale = Math.min(
      (cvs[0].clientWidth - 32) / Math.max(200, b - a),
      (cvs[0].clientHeight - 32) / Math.max(200, d - c),
    );
    redraw();
  }
  function focus(n) {
    if (!n) return;
    selected = n[0];
    x = n[1];
    y = n[2];
    scale = Math.max(scale, 0.075);
    info.textContent = n[3] + " · " + n[0] + "　" + n[4].join(" / ");
    redraw();
  }
  function find() {
    const key = q.value.trim().toLowerCase();
    if (!key) return;
    const n = [...geo[0].nodes.values(), ...geo[1].nodes.values()].find(
      (n) => String(n[0]) === key || n[3].toLowerCase().includes(key),
    );
    if (n) focus(n);
    else info.textContent = "找不到符合的節點。";
  }
  function rows() {
    listing.replaceChildren(
      table(
        ["配置", "ID", "天賦名稱", "效果"],
        ids
          .filter((id) => filter === "" || String(mode(id)) === filter)
          .map((id) => {
            const n = node(id);
            return [
              text(labels[mode(id)], ["shared", "left", "right"][mode(id)]),
              id,
              n ? btn(n[3], () => focus(n)) : id,
              n?.[4].join(" / "),
            ];
          }),
      ),
    );
    listing
      .querySelectorAll("tbody tr")
      .forEach((tr) =>
        on(tr, "click", () => focus(node(Number(tr.cells[1].textContent)))),
      );
  }
  const legend = row(
    ...labels.map((l, i) =>
      text(
        "● " + l + " " + ids.filter((id) => mode(id) === i).length,
        ["shared", "left", "right"][i],
      ),
    ),
  );
  host.replaceChildren(
    stack(
      row(legend, q, btn("查節點", find), btn("適合視窗", fit)),
      el(
        "div",
        "pair",
        cvs.map((cv, i) => stack(small(data.captions[i]), cv)),
      ),
      info,
      card(
        "天賦差異明細",
        stack(
          select(
            [["", "全部配置"], ...labels.map((l, i) => [String(i), l])],
            "",
            (v) => {
              filter = v;
              rows();
            },
          ),
          listing,
        ),
      ),
    ),
  );
  on(q, "keydown", (e) => {
    if (e.key === "Enter") find();
  });
  rows();
  fit();
  for (const [idx, cv] of cvs.entries()) {
    cv.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const r = cv.getBoundingClientRect(),
          dx = e.clientX - r.left - r.width / 2,
          dy = e.clientY - r.top - r.height / 2;
        const next = Math.max(
          0.003,
          Math.min(0.65, scale * Math.exp(-e.deltaY * 0.0015)),
        );
        x += dx * (1 / scale - 1 / next);
        y += dy * (1 / scale - 1 / next);
        scale = next;
        redraw();
      },
      { passive: false },
    );
    cv.onpointerdown = (e) => {
      cv.setPointerCapture(e.pointerId);
      drag = { sx: e.clientX, sy: e.clientY, x, y };
    };
    cv.onpointermove = (e) => {
      if (!drag) return;
      x = drag.x - (e.clientX - drag.sx) / scale;
      y = drag.y - (e.clientY - drag.sy) / scale;
      redraw();
    };
    cv.onpointerup = (e) => {
      if (drag && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 4) {
        const r = cv.getBoundingClientRect(),
          wx = (e.clientX - r.left - r.width / 2) / scale + x,
          wy = (e.clientY - r.top - r.height / 2) / scale + y;
        let nearest = null,
          d = 9 / scale;
        for (const n of geo[idx].nodes.values()) {
          const dist = Math.hypot(n[1] - wx, n[2] - wy);
          if (dist < d) {
            nearest = n;
            d = dist;
          }
        }
        focus(nearest);
      }
      drag = null;
    };
    cv.onpointercancel = () => (drag = null);
  }
  const obs = new ResizeObserver(redraw);
  cvs.forEach((cv) => obs.observe(cv));
  events.addEventListener("theme", redraw);
  const cleanup = new MutationObserver(() => {
    if (!host.isConnected) {
      obs.disconnect();
      cleanup.disconnect();
      events.removeEventListener("theme", redraw);
      cancelAnimationFrame(frame);
    }
  });
  cleanup.observe(document.querySelector("main"), {
    childList: true,
    subtree: true,
  });
}
