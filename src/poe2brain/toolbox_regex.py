# SPDX-License-Identifier: GPL-3.0-only
"""Build and test the quoted search terms used by the desktop stash tools."""

import random
import re
from decimal import Decimal

from poe2brain.toolbox_data import NUM, SPAN, shape


def digit_range(low, high):
    """Both bounds have the same width, including any leading zeroes."""
    if low == high:
        return low
    if low == "0" * len(low) and high == "9" * len(high):
        return "[0-9]" if len(low) == 1 else f"[0-9]{{{len(low)}}}"
    if low[0] == high[0]:
        return low[0] + digit_range(low[1:], high[1:])
    width = len(low) - 1
    a, b = int(low[0]), int(high[0])
    parts = []
    if low[1:] != "0" * width:
        parts.append(str(a) + digit_range(low[1:], "9" * width))
        a += 1
    last = None
    if high[1:] != "9" * width:
        last = str(b) + digit_range("0" * width, high[1:])
        b -= 1
    if a <= b:
        prefix = str(a) if a == b else f"[{a}-{b}]"
        parts.append(prefix + digit_range("0" * width, "9" * width))
    if last:
        parts.append(last)
    return "|".join(parts) if len(parts) <= 1 else "(" + "|".join(parts) + ")"


def numeric_range(minimum, maximum):
    if not (str(minimum).strip() or str(maximum).strip()):
        return ""
    try:
        lo = int(minimum or 0)
        hi = int(maximum) if str(maximum).strip() else None
    except ValueError as exc:
        raise ValueError("範圍請填寫非負整數") from exc
    if lo < 0 or (hi is not None and hi < lo) or max(lo, hi or 0) > 999999:
        raise ValueError("數值需介於 0 至 999999，且下限不能大於上限")
    bound = hi if hi is not None else 10 ** len(str(lo)) - 1
    terms = []
    for width in range(len(str(lo)), len(str(bound)) + 1):
        start = max(lo, 10 ** (width - 1) if width > 1 else 0)
        stop = min(bound, 10**width - 1)
        terms.append(digit_range(str(start), str(stop)))
    if hi is None:
        terms.append(f"[1-9][0-9]{{{len(str(lo))},}}")
    return terms[0] if len(terms) == 1 else "(" + "|".join(terms) + ")"


def affix_pattern(description):
    # The first clause identifies the mod; map reward boilerplate is shared by many affixes.
    text = shape(description.split(" / ")[0])
    return re.escape(text).replace(r"\#", r"[0-9.]+").replace(r"\ ", r"\s*")


def expression(terms, logic="或", exclude=False):
    terms = list(dict.fromkeys(t for t in terms if t))
    if not terms:
        return ""
    prefix = "!" if exclude else ""
    if logic == "或":
        return prefix + '"' + "|".join(terms) + '"'
    return " ".join(prefix + '"' + term + '"' for term in terms)


def test_search(pattern, sample):
    """Quoted stash terms are conjunctive. A bare custom expression is a single regex."""
    if not pattern.strip():
        return False, []
    if '"' in pattern:
        terms = re.findall(r'(!?)"([^"]*)"', pattern)
        if re.sub(r'!?"[^"]*"', "", pattern).strip() or not terms:
            raise ValueError("請檢查搜尋式的雙引號")
    else:
        negative = pattern.startswith("!")
        terms = [(negative, pattern[1:] if negative else pattern)]
    results = []
    for negative, term in terms:
        regex = re.compile(term, re.I | re.M)
        found = regex.search(sample)
        results.append(
            (not found if negative else bool(found), term, found.group() if found else "")
        )
    return all(r[0] for r in results), results


def divine_roll(text, rng=None):
    rng = rng or random.SystemRandom()

    def replace(match):
        low, high = sorted(map(Decimal, match.groups()))
        places = max(0, -min(low.as_tuple().exponent, high.as_tuple().exponent))
        scale = 10**places
        value = Decimal(rng.randint(int(low * scale), int(high * scale))) / scale
        return format(value, "f")

    return SPAN.sub(replace, text)


# Terms match the clipboard labels of the selected game client.
FIELDS = {
    "階級": ("tier", "階", "阶"),
    "群怪大小": ("Pack Size", "怪(物)?群大小", "怪物群规模"),
    "物品稀有度": ("Item Rarity", "物品稀有度", "物品稀有度"),
    "換界石掉落": ("Waystone Drop Chance", "換界石掉落", "引路石掉落"),
    "怪物稀有度": ("Monster Rarity", "怪物稀有度", "怪物稀有度"),
    "怪物效用": ("Monster Effectiveness", "怪物(的)?(效用|效能|強度)", "怪物(的)?(效用|效能|强度)"),
    "復活次數": ("Revives Available", "復活(次)?數", "(复活|复生)次数"),
    "使用次數": ("(Uses( Remaining)?|Remaining Uses)", "(剩餘|使用次數)", "(剩余次数|使用次数)"),
    "物品等級": ("Item Level", "物品等級", "物品等级"),
    "品質": ("Quality", "品質", "品质"),
    "插槽": ("Sockets", "插槽", "插槽"),
    "移動速度": ("Movement Speed", "移動速度", "移动速度"),
}
RARITY = {
    "普通": ("Normal", "普通", "普通"),
    "魔法": ("Magic", "魔法", "魔法"),
    "稀有": ("Rare", "稀有", "稀有"),
}
CURRENCY = {
    "崇高石": "exa",
    "神聖石": "div",
    "混沌石": "chaos",
    "點金石": "alch",
    "富豪石": "regal",
    "瓦爾寶珠": "vaal",
}


def field_pattern(field, minimum, maximum, lang):
    number = numeric_range(minimum, maximum)
    if not number:
        return ""
    name = FIELDS[field][lang]
    if field == "階級" and lang == 1:
        return rf"[（(]\s*階級\s*{number}(?=[^\d]|$)"
    if field == "階級" and lang == 2:
        return rf"[（(]\s*{number}\s*{name}"
    if field == "移動速度":
        if lang == 2:
            return rf"{name}[^\d\r\n]*{number}%"
        return rf"(^|[^\d]){number}%[^\r\n]*{name}"
    if field == "插槽":
        # The clipboard lists socket symbols separated by spaces, not a decimal count.
        low, high = int(minimum or 0), int(maximum) if maximum else None
        options = [
            r"[ \t]+".join([r"\S+"] * n)
            for n in range(low, min(high if high is not None else 6, 6) + 1)
        ]
        if not options:
            raise ValueError("插槽數量上限為 6")
        return name + r"[:：][ \t]*(" + "|".join(options) + r")[ \t]*$"
    return name + r"[^\d\r\n]*" + number + r"(?=[^\d]|$)"


def price_pattern(minimum, maximum, currencies):
    number = numeric_range(minimum, maximum)
    if not number and not currencies:
        return ""
    codes = [CURRENCY[c] for c in currencies] or list(CURRENCY.values())
    return r"~(price|b/o)\s+" + (number or NUM) + r"\s+(" + "|".join(codes) + r")\b"


def run_test():
    import json
    import sys

    try:
        pattern, sample = json.load(sys.stdin)
        matched, terms = test_search(pattern, sample)
        result = {"matched": matched, "terms": terms}
    except (re.error, ValueError) as exc:
        result = {"error": str(exc)}
    print(json.dumps(result))


if __name__ == "__main__":
    run_test()
