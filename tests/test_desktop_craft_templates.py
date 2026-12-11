# SPDX-License-Identifier: GPL-3.0-only

from poe2brain.desktop_web import Workshop


def test_template_targets_use_the_current_pool(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_POB2_DIR", str(tmp_path))
    data = tmp_path / "PathOfBuilding-PoE2" / "src" / "Data"
    data.mkdir(parents=True)
    (data / "Rares.lua").write_text(
        """return {
[[
+2 Critical Quiver
Visceral Quiver
Crafted: true
Prefix: DamageWithBows4
Suffix: AttackCriticalStrikeChance3
Suffix: GlobalProjectileSkillGemLevel2
]], [[
Purity Aura Sceptre
Shrine Sceptre
Variant: Purity of Fire
Variant: Purity of Ice
Variant: Purity of Lightning
Crafted: true
Prefix: LocalIncreasedSpiritPercent6
]], [[
Rarity: MAGIC
Potent Ultimate Life Flask of the Distiller
Prefix: {range:0.338}FlaskIncreasedRecoveryAmount7
Suffix: {range:0.887}FlaskChargesUsed4__
Quality: 20
72% increased Amount Recovered
]], [[
Unknown Example
Unknown Base
Prefix: UnknownModifier
]]
}""",
        encoding="utf-8",
    )
    app = Workshop()
    rows = app.get("craft/templates", {"ilvl": "82"})
    (quiver,) = (r for r in rows if r["name"] == "+2 暴擊箭袋")
    assert quiver["target"] == [
        "DamageWithBows4",
        None,
        None,
        "AttackCriticalStrikeChance3",
        None,
        None,
    ]
    assert len(quiver["skipped"]) == 1
    assert "此基底的製作詞池未收錄" in quiver["skipped"][0]
    (sceptre,) = (r for r in rows if r["name"] == "淨化光環權杖")
    assert len({key for key, _ in sceptre["bases"]}) == 3
    for key, _ in sceptre["bases"]:
        options = app.get("craft/pool", {"ilvl": "82", "base": key})["options"]
        assert any(mod[0] == sceptre["target"][0] for mod in options)
    (flask,) = (r for r in rows if r["name"].startswith("增量省充能"))
    assert flask["target"] == [
        "FlaskIncreasedRecoveryAmount7",
        None,
        None,
        "FlaskChargesUsed4__",
        None,
        None,
    ]
    assert "品質 +20%" in flask["details"] and any("72%" in s for s in flask["details"])
    (unknown,) = (r for r in rows if r["name"] == "Unknown Example（無法翻譯）")
    assert not unknown["bases"] and not any(unknown["target"])
    assert unknown["baseName"] == "Unknown Base（無法翻譯）"
    assert "UnknownModifier（無法翻譯）" in unknown["skipped"][0]
    (low,) = (r for r in app.get("craft/templates", {"ilvl": "1"}) if r["name"] == quiver["name"])
    assert not any(low["target"]) and any("需要物等" in line for line in low["skipped"])
