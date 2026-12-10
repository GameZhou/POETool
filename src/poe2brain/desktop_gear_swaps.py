# SPDX-License-Identifier: GPL-3.0-only
"""Measure each reference item independently in the currently selected PoB build."""

import re
from copy import deepcopy
from xml.etree import ElementTree as ET

from poe2brain.desktop_compare_data import _item_name
from poe2brain.desktop_results import _slot_name, term
from poe2brain.pob.bridge import Pob2BridgeError


def _main_skill(snapshot):
    skills = snapshot["skills"]
    return next(
        (
            g.get("mainActiveSkillName")
            for g in skills["socketGroups"]
            if g["index"] == skills["mainSocketGroup"]
        ),
        None,
    )


def _swap_xml(source, slot, candidate):
    # Each trial starts from the same export. Copy the entire Item, including ModRange
    # children and variant flags. A fresh id keeps every other equipment set intact.
    root = ET.fromstring(source)
    items = root.find("Items")
    if items is None:
        raise ValueError("目前構築沒有裝備配置")
    if slot.startswith("Jewel ") and slot[6:].isdecimal():
        tree = root.find("Tree")
        spec = tree.findall("Spec")[int(tree.get("activeSpec", "1")) - 1]
        sockets = spec.find("Sockets")
        if sockets is None:
            sockets = ET.SubElement(spec, "Sockets")
        node = sockets.find(f"Socket[@nodeId='{slot[6:]}']")
        if node is None:
            node = ET.SubElement(sockets, "Socket", nodeId=slot[6:])
    else:
        active = items.find(f"ItemSet[@id='{items.get('activeItemSet', '1')}']")
        node = (
            next((s for s in active.findall("Slot") if s.get("name") == slot), None)
            if active is not None
            else None
        )
        if node is None:
            raise ValueError("目前裝備配置沒有這個欄位")
    new_id = 0
    if candidate is not None:
        new_id = max((int(i.get("id")) for i in items.findall("Item")), default=0) + 1
        replacement = deepcopy(candidate)
        replacement.set("id", str(new_id))
        items.insert(0, replacement)
    node.set("itemId", str(new_id))
    return ET.tostring(root, encoding="unicode"), new_id


def _same_item(a, b):
    if a is None or b is None:
        return False

    def signature(item):
        copy = deepcopy(item)
        copy.attrib.pop("id", None)
        return ET.canonicalize(ET.tostring(copy, encoding="unicode"), strip_text=True)

    return signature(a) == signature(b)


def _jewel_issue(slot, item, candidate, current, allocated):
    if int(slot[6:]) not in allocated:
        return "目前天賦未配置此珠寶插槽"
    limit = re.search(r"(?m)^\s*Limited to: (\d+)\s*$", candidate.text or "")
    if limit and item.get("title"):
        copies = sum(
            equipped.get("title") == item["title"]
            for key, equipped in current.items()
            if key != slot
            and key.startswith("Jewel ")
            and key[6:].isdecimal()
            and int(key[6:]) in allocated
        )
        if copies >= int(limit[1]):
            return f"同名珠寶裝備上限為 {limit[1]}，其他插槽已裝備"
    return ""


def gear_swaps(service, exports, sides):
    left, right = ({i["slot"]: i for i in s["items"]} for s in sides)
    catalogs = [
        {int(i.get("id")): i for i in ET.fromstring(xml).findall("Items/Item")} for xml in exports
    ]
    baseline = sides[0]
    base_stats = baseline["stats"]
    skill = _main_skill(baseline)
    minion = ((base_stats.get("Minion") or {}).get("CombinedDPS") or 0) > (
        base_stats.get("CombinedDPS") or 0
    )

    def skill_dps(stats):
        output = (stats.get("Minion") or {}) if minion else stats
        return output.get("CombinedDPS")

    rows = []
    allocated = set()
    if any(k.startswith("Jewel ") and k[6:].isdecimal() for k in right):
        summary = service.bridge.call("get_build_summary", {"slot": "main"})
        allocated = set(summary["tree"]["allocatedNodeIds"])
    for slot in dict.fromkeys([*left, *right]):
        a, b = left.get(slot), right.get(slot)
        original = catalogs[0].get(a["itemId"]) if a else None
        candidate = catalogs[1].get(b["itemId"]) if b else None
        row = dict(
            slotKey=slot,
            slot=_slot_name(slot),
            current=_item_name(a) if a else "空欄",
            reference=_item_name(b) if b else "卸下",
            changed=True,
        )
        rows.append(row)
        try:
            if (a and original is None) or (b and candidate is None):
                raise ValueError("找不到此物品的完整存檔資料")
            if _same_item(original, candidate):
                row["changed"] = False
                stats = base_stats
            else:
                if slot.startswith("Jewel ") and slot[6:].isdecimal() and b:
                    issue = _jewel_issue(slot, b, candidate, left, allocated)
                    if issue:
                        raise ValueError(issue)
                xml, new_id = _swap_xml(exports[0], slot, candidate)
                probe = "gear_swap_probe"
                service.bridge.call(
                    "load_build_xml", {"slot": probe, "xml": xml}, timeout=30, retry_on_crash=False
                )
                after = service.bridge.call(
                    "get_character_snapshot",
                    {"slot": probe, "includeItems": True},
                    timeout=30,
                    retry_on_crash=False,
                )
                actual = next((i["itemId"] for i in after["items"] if i["slot"] == slot), 0)
                if actual != new_id:
                    raise ValueError("PoB 未能在此欄位裝備參考物品")
                stats = after["stats"]
                if _main_skill(after) != skill:
                    row["note"] = "換裝後主技能已改變，無法比較原技能傷害"
            row["dps"] = None if row.get("note") else skill_dps(stats)
            row["ehp"] = stats.get("TotalEHP")
        except (Pob2BridgeError, ValueError) as exc:
            row["note"] = str(exc)
    return dict(
        skill=(term(skill) if skill else "主技能") + ("（召喚物）" if minion else ""),
        dps=skill_dps(base_stats),
        ehp=base_stats.get("TotalEHP"),
        rows=rows,
    )
