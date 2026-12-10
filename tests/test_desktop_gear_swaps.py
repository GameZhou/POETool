from xml.etree import ElementTree as ET

from poe2brain.desktop_gear_swaps import _jewel_issue, _same_item, _swap_xml, gear_swaps
from poe2brain.pob.bridge import Pob2BridgeError

SOURCE = """<PathOfBuilding2>
<Items activeItemSet="2">
  <Item id="4">Original</Item>
  <ItemSet id="1"><Slot name="Ring 1" itemId="4"/></ItemSet>
  <ItemSet id="2"><Slot name="Ring 1" itemId="4"/><Slot name="Ring 2" itemId="4"/></ItemSet>
</Items>
<Tree activeSpec="2"><Spec/><Spec><Sockets><Socket nodeId="123" itemId="4"/></Sockets></Spec></Tree>
</PathOfBuilding2>"""


def test_each_swap_uses_original_build_and_preserves_reference_rolls():
    candidate = ET.fromstring('<Item id="4" variant="2">New<ModRange id="1" range="0.3"/></Item>')
    for name, other in (("Ring 1", "Ring 2"), ("Ring 2", "Ring 1")):
        xml, new_id = _swap_xml(SOURCE, name, candidate)
        root = ET.fromstring(xml)
        assert new_id == 5
        assert root.find(f"Items/ItemSet[@id='2']/Slot[@name='{name}']").get("itemId") == "5"
        assert root.find(f"Items/ItemSet[@id='2']/Slot[@name='{other}']").get("itemId") == "4"
        assert root.find("Items/ItemSet[@id='1']/Slot").get("itemId") == "4"
        item = root.find("Items/Item[@id='5']")
        assert item.get("variant") == "2" and item.find("ModRange").get("range") == "0.3"
        assert candidate.get("id") == "4"


def test_jewel_uses_active_spec_and_exact_socket_including_an_empty_socket():
    item = ET.fromstring('<Item id="1">Jewel</Item>')
    xml, _ = _swap_xml(SOURCE, "Jewel 456", item)
    root = ET.fromstring(xml)
    specs = root.findall("Tree/Spec")
    assert specs[0].find("Sockets") is None
    assert specs[1].find("Sockets/Socket[@nodeId='456']").get("itemId") == "5"
    assert specs[1].find("Sockets/Socket[@nodeId='123']").get("itemId") == "4"
    removed, new_id = _swap_xml(SOURCE, "Jewel 123", None)
    assert new_id == 0 and ET.fromstring(removed).find(".//Socket").get("itemId") == "0"


def test_identical_items_ignore_only_the_inventory_id():
    a = ET.fromstring('<Item id="7">Limited to: 1</Item>')
    b = ET.fromstring('<Item id="2">Limited to: 1</Item>')
    assert _same_item(a, b)
    b.set("variant", "3")
    assert not _same_item(a, b)
    a = ET.fromstring('<Item><ModRange id="1" range="0.5"/></Item>')
    b = ET.fromstring('<Item><ModRange id="2" range="0.5"/></Item>')
    assert not _same_item(a, b)


def test_jewel_limit_counts_only_other_allocated_sockets():
    b = ET.fromstring("<Item>Limited to: 1</Item>")
    jewel = {"title": "Heart of the Well"}
    current = {"Jewel 123": jewel, "Jewel 789": jewel}
    assert "上限" in _jewel_issue("Jewel 456", jewel, b, current, {123, 456})
    assert "未配置" in _jewel_issue("Jewel 456", jewel, b, current, {123})
    assert not _jewel_issue("Jewel 123", jewel, b, current, {123})


def test_failed_trial_does_not_hide_next_ring_or_change_the_baseline():
    from types import SimpleNamespace
    from unittest.mock import Mock

    item = {"baseName": "", "rarity": "RARE", "title": "Ring", "itemId": 4}
    equipped = [dict(item, slot=s) for s in ("Ring 1", "Ring 2")]
    skills = {"mainSocketGroup": 1, "socketGroups": [{"index": 1, "mainActiveSkillName": None}]}
    left = {"items": equipped, "skills": skills, "stats": {"CombinedDPS": 100, "TotalEHP": 200}}
    right = {"items": equipped}
    after = dict(
        left,
        stats={"CombinedDPS": 110, "TotalEHP": 180},
        items=[equipped[0], dict(equipped[1], itemId=5)],
    )
    bridge = Mock()
    bridge.call.side_effect = [Pob2BridgeError("trial failed"), {}, after]
    result = gear_swaps(
        SimpleNamespace(bridge=bridge), [SOURCE, SOURCE.replace("Original", "New")], [left, right]
    )
    first, second = result["rows"]
    assert "dps" not in first and first["note"] == "trial failed"
    assert (result["dps"], result["ehp"], second["dps"], second["ehp"]) == (100, 200, 110, 180)
    xml = ET.fromstring(bridge.call.call_args_list[1].args[1]["xml"])
    assert xml.find("Items/ItemSet[@id='2']/Slot[@name='Ring 1']").get("itemId") == "4"
