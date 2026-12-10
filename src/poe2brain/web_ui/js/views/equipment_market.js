import { api } from "../api.js";
import { btn, closeDrawer, drawer, el, input, row, select, small, stack, text } from "../components.js";

const flags = [["", "不限"], ["true", "是"], ["false", "否"]];
const rarities = [["", "不限"], ["normal", "普通"], ["magic", "魔法"], ["rare", "稀有"],
  ["unique", "傳奇"], ["uniquefoil", "聖物"], ["nonunique", "非傳奇"]];
const field = (label, node) => el("label", "market-field", text(label), node);
let lastLeague = "";

export function equipmentMarket(slot, items) {
  let side = items[1] ? 1 : 0;
  let request = 0, ready = false, busy = false, selections = [];
  const available = items.flatMap((item, i) => item
    ? [[i, (i ? "參考" : "目前") + " · " + item.label]] : []);
  const source = select(available, side, (v) => loadItem(+v), "搜尋依據");
  const league = select([], "", (id) => { lastLeague = id; }, "交易聯盟");
  const rarity = select(rarities, "", () => updateName(), "稀有度");
  const status = select([["securable", "可立即購買"], ["available", "可交易"],
    ["online", "賣家在線"], ["any", "不限"]], "securable", null, "交易狀態");
  const corrupt = select(flags, "", null, "腐化");
  const sanctify = select(flags, "", null, "聖化");
  const ilvl = input("number", "", "不限");
  const price = input("number", "", "不限");
  ilvl.min = price.min = "0";
  price.step = "any";
  const currency = select([["divine", "神聖石"], ["exalted", "崇高石"], ["chaos", "混沌石"]], "divine", null, "通貨");
  const name = input("checkbox");
  const nameLabel = el("label", "", name, "限定此傳奇名稱");
  const mods = stack(), leagueStatus = el("div"), message = el("small", "bad");
  message.setAttribute("role", "alert");
  const action = btn("開啟官方市集", submit, "gold");
  const root = stack(
    field("搜尋依據", source),
    row(field("交易聯盟", league), field("稀有度", rarity)),
    leagueStatus, nameLabel,
    row(field("腐化", corrupt), field("聖化", sanctify), field("交易狀態", status)),
    row(field("最低物品等級", ilvl), field("價格上限", price), field("通貨", currency)),
    el("h3", "", "搜尋詞綴"), mods, message, action,
  );
  drawer(slot + " · 市集搜尋", root);
  loadItem(side);
  loadLeagues();

  function updateName() {
    const item = items[side];
    nameLabel.hidden = !item.title || !["UNIQUE", "RELIC"].includes(item.rarity)
      || !["", "unique", "uniquefoil"].includes(rarity.value);
  }
  function updateButton() {
    action.disabled = busy || !ready || !league.value;
  }
  async function loadLeagues() {
    leagueStatus.replaceChildren(small("正在讀取市集聯盟…"));
    try {
      const leagues = await api("market/leagues", {});
      if (!leagues.length) throw new Error("目前沒有可交易的聯盟。");
      for (const id of leagues) league.add(new Option(id, id));
      if (leagues.includes(lastLeague)) league.value = lastLeague;
      leagueStatus.replaceChildren();
    } catch (err) {
      leagueStatus.replaceChildren(small(err.message), btn("重新讀取聯盟", loadLeagues));
    }
    updateButton();
  }
  async function loadItem(i) {
    const id = ++request;
    side = i;
    const item = items[i];
    ready = false;
    updateButton();
    selections = [];
    message.textContent = "";
    rarity.value = item.rarity === "RELIC" ? "uniquefoil" : item.rarity.toLowerCase();
    name.checked = true;
    updateName();
    mods.replaceChildren(small("正在核對詞綴階級…"));
    try {
      const options = await api("market/options", { item });
      if (id !== request) return;
      mods.replaceChildren(...options.map(makeAffix));
      if (!options.length) mods.append(small("這件裝備沒有可選詞綴。"));
      ready = true;
    } catch (err) {
      if (id !== request) return;
      mods.replaceChildren(small(err.message), btn("重新讀取詞綴", () => loadItem(i)));
    }
    updateButton();
  }
  function makeAffix(opt) {
    const active = input("checkbox");
    active.disabled = !opt.ids.length;
    const label = el("label", "", active, opt.label);
    const line = el("div", "market-affix", label);
    if (active.disabled) {
      line.append(small(opt.kind + " · 市集沒有對應篩選"));
      return line;
    }
    const matches = opt.tiers.filter((t) => t.contains);
    const initial = matches.length === 1 ? opt.tiers.indexOf(matches[0]) : "";
    const tiers = select([["", "只要求有此詞綴"], ...opt.tiers.map((t, i) =>
      [i, "T" + t.tier + "　" + t.range])], initial, () => { active.checked = true; }, opt.label + " 階級");
    if (opt.tiers.length) line.append(tiers);
    else line.append(small(opt.kind + " · 僅篩選有此詞綴，無可核對的單一階級"));
    selections.push({ index: opt.index, active, tiers });
    return line;
  }
  async function submit() {
    if (action.disabled) return;
    if (!ilvl.reportValidity() || !price.reportValidity()) return;
    busy = true;
    source.disabled = true;
    action.textContent = "正在建立市集搜尋…";
    message.textContent = "";
    updateButton();
    try {
      await api("market/open", {
        item: items[side], league: league.value,
        settings: { rarity: rarity.value, status: status.value, uniqueName: !nameLabel.hidden && name.checked,
          corrupted: corrupt.value, sanctified: sanctify.value, ilvl: ilvl.value,
          price: price.value, currency: currency.value },
        selected: selections.filter((s) => s.active.checked).map((s) =>
          ({ index: s.index, tier: s.tiers.value === "" ? null : +s.tiers.value })),
      });
      if (root.isConnected) closeDrawer();
    } catch (err) {
      message.textContent = err.message;
    } finally {
      busy = false;
      source.disabled = false;
      action.textContent = "開啟官方市集";
      updateButton();
    }
  }
}
