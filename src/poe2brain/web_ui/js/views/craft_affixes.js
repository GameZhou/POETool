import { query } from "../api.js";
import { btn, el, searchable, small, stack, text } from "../components.js";
import { toast } from "../state.js";

// A pool belongs to one base and item level. Reuse compatibility checks across slot redraws.
export function craftAffixes(pool, base, ilvl) {
  const options = new Map(pool.options.map((option) => [option[0], option]));
  const families = new Map();
  for (const family of pool.types)
    for (const [, id] of family.tiers) families.set(id, family);
  const cached = new Map();

  function eligible(others) {
    if (!others.length) return Promise.resolve(null);
    const selected = [...others].sort().join(",");
    if (!cached.has(selected)) {
      const request = query("craft/pool", { base, ilvl, selected, ids_only: 1 })
        .then((ids) => new Set(ids))
        .catch((error) => {
          cached.delete(selected);
          throw error;
        });
      if (cached.size >= 32) cached.delete(cached.keys().next().value);
      cached.set(selected, request);
    }
    return cached.get(selected);
  }

  return function slot(index, ids, enabled, change, restoreFocus) {
    const side = index < 3 ? "prefix" : "suffix";
    const title = (index < 3 ? "前綴 " : "後綴 ") + ((index % 3) + 1);
    const id = ids[index];
    const family = families.get(id);
    const others = ids.filter((v, i) => v && i !== index);
    const picker = btn(
      stack(small(title), text(family?.name || "＋ 選擇詞綴類型")),
      async () => {
        const allowed = await eligible(others);
        if (!picker.isConnected) return;
        const choices = [["", "清空此槽位"]];
        for (const type of pool.types) {
          if (type.side !== side) continue;
          const tiers = type.tiers.filter(
            ([, key]) => !allowed || allowed.has(key),
          );
          if (!tiers.length) continue;
          const key =
            type === family && tiers.some(([, key]) => key === id)
              ? id
              : tiers[0][1];
          choices.push([
            key,
            type.name,
            type.search,
            options.get(key)[4],
            ...tiers.map(([, key]) => options.get(key)[3]),
          ]);
        }
        searchable("選擇" + title + "的詞綴類型", choices, (key) =>
          change(key || null),
        );
      },
      "affixslot",
    );
    picker.disabled = !enabled;
    if (!family) return picker;

    const detail = small(options.get(id)[1]);
    const control = el("div", "affix-tier-control");
    const card = el("div", "affix-tier-card", picker, detail, control);
    if (family.tiers.length > 1) {
      eligible(others)
        .then((allowed) => {
          if (!card.isConnected) return;
          const tiers = family.tiers.filter(
            ([, key]) => !allowed || allowed.has(key),
          );
          if (tiers.length < 2 || !tiers.some(([, key]) => key === id)) return;
          const slider = tierSlider(
            title,
            tiers,
            id,
            (key) => options.get(key)[1],
            detail,
            change,
          );
          control.append(slider);
          if (restoreFocus && document.activeElement === document.body)
            slider.querySelector("input").focus({ preventScroll: true });
        })
        .catch((error) => {
          if (card.isConnected) toast(error.message);
        });
    }
    return card;
  };
}

function tierSlider(title, tiers, id, describe, detail, change) {
  const byTier = new Map(tiers);
  const last = Math.max(15, ...byTier.keys());
  const slider = el("input", "affix-tier-slider");
  slider.type = "range";
  slider.dir = "rtl";
  slider.min = 1;
  slider.max = last;
  slider.step = 1;
  slider.setAttribute("aria-label", title + "階級");
  const ticks = el("div", "affix-tier-ticks");
  ticks.setAttribute("aria-hidden", "true");
  for (let tier = last; tier >= 1; tier--)
    ticks.append(el("i", byTier.has(tier) ? "available" : ""));

  function preview(tier) {
    slider.value = tier;
    detail.textContent = describe(byTier.get(tier));
    slider.setAttribute("aria-valuetext", "T" + tier);
  }
  function commit() {
    const key = byTier.get(Number(slider.value));
    if (key !== id) change(key, true);
  }
  preview(tiers.find(([, key]) => key === id)[0]);
  slider.addEventListener("input", () => {
    const requested = Number(slider.value);
    const nearest = tiers.reduce((best, t) =>
      Math.abs(t[0] - requested) < Math.abs(best[0] - requested) ? t : best,
    );
    preview(nearest[0]);
  });
  slider.addEventListener("change", commit);
  slider.addEventListener("keydown", (event) => {
    const i = tiers.findIndex(([tier]) => tier === Number(slider.value));
    const next = {
      ArrowLeft: i + 1,
      ArrowRight: i - 1,
      ArrowUp: i + 1,
      ArrowDown: i - 1,
      Home: 0,
      End: tiers.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    preview(tiers[Math.max(0, Math.min(tiers.length - 1, next))][0]);
    commit();
  });
  return el(
    "div",
    "affix-tier-scale",
    el("div", "affix-tier-track", ticks, slider),
    el("div", "affix-tier-ends", small("T" + last), small("T1")),
  );
}
