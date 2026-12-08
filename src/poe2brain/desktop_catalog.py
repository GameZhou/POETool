# SPDX-License-Identifier: GPL-3.0-only
"""Chinese desktop forms. Each action maps to a public poe2 CLI command."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    label: str
    option: str = ""
    default: str = ""
    kind: str = "text"
    required: bool = True
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Action:
    title: str
    command: str
    hint: str
    fields: tuple[Field, ...] = ()
    flags: tuple[str, ...] = ()

    def arguments(self, values: list[str]) -> list[str]:
        args = self.command.split() + list(self.flags)
        positional = []
        for field, value in zip(self.fields, values, strict=True):
            value = value.strip()
            if not value:
                if field.required:
                    raise ValueError(f"请填写「{field.label}」。")
                continue
            if field.option:
                args.extend([field.option, value])
            else:
                positional.append(value)
        return [*args, "--json", "--", *positional]


SLOT = Field("构筑槽位", "--slot", "main")
BASE = Field("物品基底", "--base", "調和法杖")
TARGET = Field("目标词缀", "--target", "T1 法術傷害")
LEVEL = Field("物品等级", "--ilvl", "82")
CATALOG = {
    "BD 分析与优化": (
        Action(
            "分析当前角色",
            "pob audit",
            "選擇角色存檔或輸入分享碼，點擊「更新」即可重新分析。",
            (Field("角色存档或 PoB2 分享码／链接", kind="character"),),
        ),
        Action(
            "导入对比用构筑",
            "pob load",
            "选择 XML 或 .build 文件，也可以粘贴 PoB2 分享码或链接。导入会更新所选槽位。",
            (Field("构筑来源", kind="build"), SLOT),
        ),
        Action(
            "查看构筑槽位",
            "pob stats",
            "查看已匯入構築的面板、技能、裝備及天賦。",
            (Field("構築槽位", "--slot", kind="saved_slot"),),
        ),
        Action(
            "对比两个构筑",
            "pob compare",
            "左右各選一份已匯入的構築，也可直接選擇本機存檔。",
            (
                Field("目前構築（左）", "--slot-a", kind="compare_build"),
                Field("參考構築（右）", "--slot-b", kind="compare_build"),
            ),
        ),
    ),
    "装备制作模拟": (
        Action(
            "制作路线",
            "craft plan",
            "输入基底与初始、目标词缀。目标留空即不限。按所选赛季市价比较做成整件装备的混沌石预算。",
            (BASE, TARGET, LEVEL),
        ),
        Action(
            "词缀命中率",
            "craft odds",
            "按当前物品计算下一次操作命中任一缺失目标的概率。沿用制作路线的基底与词缀。",
            (BASE, TARGET, LEVEL),
        ),
    ),
}
