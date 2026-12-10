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
                    raise ValueError(f"請填寫「{field.label}」。")
                continue
            if field.option:
                args.extend([field.option, value])
            else:
                positional.append(value)
        return [*args, "--json", "--", *positional]


SLOT = Field("構築欄位", "--slot", "main")
BASE = Field("物品基底", "--base", "調和法杖")
TARGET = Field("目標詞綴", "--target", "T1 法術傷害")
LEVEL = Field("物品等級", "--ilvl", "82")
CATALOG = {
    "BD 分析与优化": (
        Action(
            "分析目前角色",
            "pob audit",
            "選擇角色存檔或輸入分享碼，點擊「更新」即可重新分析。",
            (Field("角色存檔、PoB2 分享碼或連結", kind="character"),),
        ),
        Action(
            "匯入對比用構築",
            "pob load",
            "選擇 XML 或 .build 檔案，或貼上 PoB2 分享碼或連結。匯入後會更新選定的構築欄位。",
            (Field("構築來源", kind="build"), SLOT),
        ),
        Action(
            "檢視構築欄位",
            "pob stats",
            "查看已匯入構築的面板、技能、裝備及天賦。",
            (Field("構築欄位", "--slot", kind="saved_slot"),),
        ),
        Action(
            "對比兩個構築",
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
            "製作路線",
            "craft plan",
            "輸入基底、起始詞綴與目標詞綴。目標可留白。查看各步驟要用的通貨與預兆，以及做成一件的平均用量。",
            (BASE, TARGET, LEVEL),
        ),
        Action(
            "詞綴命中率",
            "craft odds",
            "依目前物品計算下一步取得任一缺少詞綴的機率。基底與詞綴沿用「製作路線」的選擇。",
            (BASE, TARGET, LEVEL),
        ),
    ),
}
