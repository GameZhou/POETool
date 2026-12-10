# SPDX-License-Identifier: GPL-3.0-only
"""Interactive upgrade ranking and clipboard crafting windows."""

import math
import threading
import tkinter as tk
from concurrent.futures import Future
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from poe2brain.desktop_results import AFFIX_STATS, _material_list, finish_lines, gate_lines
from poe2brain.knowledge.tw_names import tw_name


class GuidanceWindow(ttk.Frame):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.busy = False
        self.controls = ttk.Frame(self, padding=10)
        self.controls.grid(sticky="ew")
        self.result = ScrolledText(
            self,
            bg="#18212b",
            fg="#e7edf3",
            height=8,
            wrap="word",
            padx=12,
            pady=8,
            state="disabled",
        )
        self.result.tag_configure("heading", font=("Microsoft YaHei UI", 13, "bold"))
        self.result.tag_configure("title", font=("Microsoft YaHei UI", 11, "bold"), spacing1=8)
        self.result.tag_configure("error", foreground="#ff998e")

    def show(self, lines):
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        for tag, text in lines:
            for english, chinese in AFFIX_STATS.items():
                text = text.replace(" to " + english, " " + chinese)
            self.result.insert("end", text + "\n", tag)
        self.result.configure(state="disabled")

    def submit(self, work, finish, status):
        if self.busy:
            return
        self.busy = True
        job = Future()
        self.show([("body", status)])

        def calculate():
            try:
                job.set_result(work())
            except Exception as exc:
                job.set_exception(exc)

        def poll():
            if not job.done():
                self.after(120, poll)
                return
            self.busy = False
            finish(job)

        threading.Thread(target=calculate, daemon=True).start()
        self.after(120, poll)


class PriorityWindow(GuidanceWindow):
    def __init__(self, parent, report):
        super().__init__(parent, "下一步提升方案（最多 15 项）")
        self.report = report
        self.ran = False
        self.mode = tk.StringVar(self, "清图")
        self.points = tk.StringVar(self, "0")
        self.result.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.rowconfigure(1, weight=1)
        row = self.controls
        ttk.Combobox(
            row, textvariable=self.mode, values=("清图", "打首领"), state="readonly", width=7
        ).pack(side="left")
        for title, var in (("可用天賦點", self.points),):
            ttk.Label(row, text=title).pack(side="left", padx=(8, 2))
            ttk.Entry(row, textvariable=var, width=7).pack(side="left")
        self.go = ttk.Button(row, text="计算可选方案（最多15项）", command=self.rank)
        self.go.pack(side="left", padx=8)
        for var in (self.mode, self.points):
            var.trace_add(
                "write", lambda *_: self.show([("body", "条件已更改，点击「计算可选方案」查看。")])
            )
        self.show([("body", "選擇玩法並填入可用天賦點，查看最多 15 项独立可选提升与材料用量。")])

    def set_report(self, report):
        if report is self.report:
            return
        self.report = report
        if report and self.ran and not self.busy:
            self.rank()
        elif not report:
            self.show([("body", "等待读取当前角色存档。")])

    def rank(self):
        from poe2brain.desktop_priorities import priorities

        report = self.report
        if not report or not report.get("equipment_build_code"):
            self.ran = True
            message = (report or {}).get("calculation_error") or (report or {}).get("error")
            self.show(
                [("error", message)]
                if message
                else [("body", "等待读取角色。分析完成后会按这里的条件计算。")]
            )
            return
        inputs = (self.mode.get(), self.points.get())
        try:
            points = int(inputs[1])
        except ValueError:
            self.show([("error", "請填寫整數天賦點。")])
            return
        self.ran = True
        self.go.config(state="disabled")

        def finish(job):
            self.go.config(state="normal")
            if self.report is not report:
                self.rank()
            elif inputs == (self.mode.get(), self.points.get()):
                self.show([("error", str(job.exception()))] if job.exception() else job.result())

        self.submit(
            lambda: priorities(report, inputs[0], points=points),
            finish,
            "正在当前存档的副本中比较提升，並計算材料用量…",
        )


class BudgetCraftWindow(GuidanceWindow):
    def __init__(self, parent, report, item, amount="5"):
        super().__init__(parent, "單項試作")
        self.report, self.item = report, item
        self.plan = None
        self.budget = tk.StringVar(self, amount)
        self.keep_sockets = tk.BooleanVar(self)
        ttk.Label(self.controls, text="最多操作次數").pack(side="left")
        entry = ttk.Entry(self.controls, textvariable=self.budget, width=8)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _: self.calculate())
        ttk.Checkbutton(self.controls, text="保留已镶嵌的符文", variable=self.keep_sockets).pack(
            side="left", padx=6
        )
        self.go = ttk.Button(self.controls, text="推荐路线", command=self.calculate)
        self.go.pack(side="left")
        self.follow = ttk.Button(self.controls, text="按这条路线跟做", command=self.start_follow)
        self.follow.pack(side="left", padx=6)
        self.result.grid(row=1, sticky="nsew", padx=10, pady=(0, 10))
        self.rowconfigure(1, weight=1)
        for var in (self.budget, self.keep_sockets):
            var.trace_add("write", self.invalidate)
        self.calculate()

    def invalidate(self, *_):
        self.plan = None
        self.follow.config(state="disabled")
        self.show([("body", "条件已更改，请重新推荐。")])

    def calculate(self):
        from poe2brain.crafting.affordable import recommend

        if self.busy:
            return
        self.invalidate()
        inputs = self.budget.get(), self.keep_sockets.get()
        try:
            amount = int(inputs[0])
            if amount <= 0:
                raise ValueError
        except ValueError:
            self.show([("error", "請填寫正整數次數。")])
            return
        self.go.config(state="disabled")

        def finish(job):
            self.go.config(state="normal")
            if inputs != (self.budget.get(), self.keep_sockets.get()):
                return
            if job.exception():
                self.show([("error", str(job.exception()))])
                return
            self.plan = job.result()
            self.show(budget_lines(self.plan, self.item))
            if "cap" in self.plan:
                self.follow.config(state="normal")

        self.submit(
            lambda: recommend(
                self.report, self.item, amount, keep_sockets=inputs[1], materials_only=True
            ),
            finish,
            "正在比较保留词缀的单项制作和符文替换，并核对角色净收益…",
        )

    def start_follow(self):
        if self.plan and "cap" in self.plan:
            root = self.winfo_toplevel()
            plan, name = self.plan, self.item["baseName"]
            FollowWindow(root.open_drawer("逐步跟做"), name, {"單項試作": plan}).pack(
                fill="both", expand=True
            )


def budget_lines(p, item):
    from poe2brain.desktop_results import _affix, equipped_label

    lines = [("heading", equipped_label(item))]
    if p.get("keep"):
        lines.extend(
            [
                ("title", "先保这些词缀"),
                ("body", "、".join(_affix(s).split("  ·  ")[0] for s in p["keep"])),
            ]
        )
    if p.get("materials_only") and "cap" in p:
        from collections import Counter

        counts = Counter(p["currencies"])

        def amounts(n):
            return "、".join(
                f"{tw_name(k)} × {v * n:,.2f}".rstrip("0").rstrip(".") for k, v in counts.items()
            )

        lines.extend(
            [
                ("title", "固定用量 · 每次"),
                ("body", amounts(1)),
                ("title", "考慮提前達標的平均用量"),
                ("body", amounts(p["expected"])),
                (
                    "body",
                    f"最多 {p['cap']} 次 · 上限用量 {amounts(p['cap'])}"
                    f" · 達標率 {p['success']:.1%}",
                ),
                ("title", "可停手的結果"),
                ("body", "、".join(p["labels"])),
                (
                    "body",
                    f"每秒傷害 {p['diff']['full_dps_pct']:+.2f}%"
                    f" · 有效生命 {p['diff']['total_ehp_pct']:+.2f}%",
                ),
            ]
        )
        if p.get("socket") and p["socket"].get("old"):
            lines.append(("body", f"將覆蓋原有的{tw_name(p['socket']['old'])}。"))
        return lines
    if "cap" not in p:
        lines.append(("title", p["reason"]))
        if p.get("best_chance"):
            lines.append(("body", f"可验证的候选在预算内最高达标率为 {p['best_chance']:.1%}。"))
    else:
        socket = p["socket"]
        if socket:
            old = tw_name(socket["old"]) if socket["old"] else "空槽"
            lines.append(("title", f"只动符文槽 · {old} → {tw_name(socket['new'])}"))
            if socket["old"]:
                if socket["old_effects"]:
                    lines.append(
                        (
                            "body",
                            "会失去旧符文的效果："
                            + "、".join(_affix(s).split("  ·  ")[0] for s in socket["old_effects"]),
                        )
                    )
                note = (
                    f"按当前报价换回来约需 {socket['restore']:,.2f} 混沌石。"
                    if socket["restore"]
                    else "旧符文的恢复价格暂无报价。"
                )
                lines.append(("body", "覆盖后旧符文无法取回。" + note))
            if p["editable_count"] > 1:
                n = p["editable_count"]
                lines.append(
                    (
                        "body",
                        f"指定一条词缀来洗，普通混沌石有 {n - 1}/{n} 的概率移除别条。"
                        "此路线保留全部显性词缀。",
                    )
                )
        else:
            lines.append(("title", "只洗这一条 · " + p["edit"] if p["edit"] else "只补一个空词缀"))
            coins = [tw_name(k) for k in reversed(p["currencies"])]
            lines.append(("body", " → ".join(coins) + "。每次做完核对装备。"))
        lines.extend(
            [
                ("title", "值得停手的结果"),
                ("body", "满足以下任一项就停。\n" + "\n".join(p["labels"])),
                (
                    "body",
                    f"单次约 {p['unit']:,.2f} 混沌石，最多 {p['cap']} 次，"
                    f"总投入上限 {p['maximum']:,.2f} / {p['budget']:g} 混沌石。",
                ),
                (
                    "body",
                    f"预算内达标率 {p['success']:.1%}。做到达标或触发停手，"
                    f"平均花费 {p['expected']:,.2f} 混沌石。"
                    "次数用完或保留词缀丢失就停止。",
                ),
            ]
        )
        d = p["diff"]
        lines.append(
            (
                "body",
                f"PoB2 首领模拟 · 有效生命 {d['total_ehp_before']:,.0f} → "
                f"{d['total_ehp_after']:,.0f}，混沌单次承伤 {d['chaos_max_hit_delta']:+,.0f}，"
                f"完整 DPS {d['full_dps_pct']:+.2f}%。",
            )
        )
        if not socket:
            lines.append(("body", "面板按入选词缀的低数值样本模拟，显示入选目标中收益最低的一项。"))
    if "league" in p and not p.get("materials_only"):
        lines.append(
            (
                "body",
                f"按生成路线时的 {p['league']} 赛季报价估算。"
                if p["league"]
                else "未取得赛季报价，仅普通混沌石可计价。",
            )
        )
    return lines


class FollowWindow(GuidanceWindow):
    def __init__(self, parent, title, sessions, base_price="", *, budget_source=None):
        super().__init__(parent, "制作逐步跟做")
        self.sessions = sessions = {
            name: {**session, "materials_only": True} if "cap" not in session else session
            for name, session in sessions.items()
        }
        self.previous = None
        self.choice = tk.StringVar(self, next(iter(sessions)))
        self.price = tk.StringVar(self, base_price)
        capped = next(iter(sessions.values())).get("cap")
        self.budget = tk.StringVar(
            self,
            str(next(iter(sessions.values()))["budget"])
            if capped and not next(iter(sessions.values())).get("materials_only")
            else "",
        )
        self.attempts = tk.StringVar(self, "0")
        ttk.Label(self.controls, text=title).pack(side="left")
        box = ttk.Combobox(
            self.controls,
            values=list(sessions),
            textvariable=self.choice,
            width=12,
            state="readonly",
        )
        box.pack(side="left", padx=7)
        box.bind("<<ComboboxSelected>>", lambda _: self.reset())
        if any("steps" in s and not s.get("materials_only") for s in sessions.values()):
            ttk.Label(self.controls, text="同起点单价（混沌石）").pack(side="left", padx=(5, 0))
            ttk.Entry(self.controls, textvariable=self.price, width=7).pack(side="left")
        self.input = ScrolledText(self, height=9, wrap="word")
        self.input.grid(row=1, sticky="nsew", padx=10)
        bar = ttk.Frame(self, padding=10)
        bar.grid(row=2, sticky="ew")
        self.paste = ttk.Button(bar, text="粘贴洗后装备并判断", command=self.paste_item)
        self.paste.pack(side="left")
        self.go = ttk.Button(bar, text="判断框内装备", command=self.evaluate)
        self.go.pack(side="left", padx=6)
        if capped:
            self.paste.config(
                text="已操作一次，粘贴结果", command=lambda: self.paste_item(record=True)
            )
            self.go.config(text="仅核对框内装备")
            ttk.Label(self.controls, text="已用次数").pack(side="left")
            ttk.Entry(self.controls, textvariable=self.attempts, width=5).pack(side="left")
        if not all(s.get("materials_only") for s in sessions.values()):
            ttk.Label(bar, text="剩余预算（混沌石，可留空）").pack(side="left", padx=(8, 2))
            ttk.Entry(bar, textvariable=self.budget, width=8).pack(side="left")
        if budget_source:
            ttk.Button(
                bar,
                text="从存档按预算重选",
                command=lambda: BudgetCraftWindow(
                    self, *budget_source, self.budget.get().strip() or "50"
                ),
            ).pack(side="left", padx=4)
        self.input.bind("<<Paste>>", self.paste_item)
        self.result.grid(row=3, sticky="nsew", padx=10, pady=(0, 10))
        self.rowconfigure(3, weight=1)
        self.reset()

    def reset(self):
        self.previous = None
        session = self.sessions[self.choice.get()]
        lines = [("heading", self.choice.get()), ("body", "目标：" + "、".join(session["labels"]))]
        if session.get("replacement"):
            base = session.get("base_name")
            label = (tw_name(base) or base) if base else "所选基底"
            lines.append(("body", f"开工用物等 {session['ilvl']} 的{label}白装。"))
            if session.get("required_implicits"):
                from poe2brain.knowledge.tw_affixes import rolled_affix

                lines.append(
                    (
                        "body",
                        "开工固定词　"
                        + " / ".join(
                            rolled_affix(s)
                            for s in (
                                session.get("allowed_implicits") or session["required_implicits"]
                            )
                        ),
                    )
                )
        if session.get("upgrade_warning"):
            lines.append(("body", session["upgrade_warning"]))
        if "cap" in session:
            lines.append(
                (
                    "body",
                    "每次实际操作后点「已操作一次，粘贴结果」。"
                    "仅复查请按 Ctrl+V 或点「仅核对框内装备」。",
                )
            )
        else:
            lines.append(("body", "在游戏里复制洗后的装备，再点击「粘贴洗后装备并判断」。"))
        self.show(lines)

    def paste_item(self, _event=None, *, record=False):
        if self.busy:
            return "break"
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            self.show([("error", "剪贴板没有装备文本。")])
            return "break"
        self.input.delete("1.0", "end")
        self.input.insert("1.0", raw)
        self.evaluate(record=record)
        return "break"

    def evaluate(self, *, record=False):
        from poe2brain.crafting.follow import assess

        session = self.sessions[self.choice.get()]
        raw = self.input.get("1.0", "end-1c")
        try:
            price = float(self.price.get()) if self.price.get().strip() else None
            budget = float(self.budget.get()) if self.budget.get().strip() else None
            attempts = int(self.attempts.get()) + int(record)
            if attempts < 0:
                raise ValueError()
            if budget is not None and (not math.isfinite(budget) or budget < 0):
                raise ValueError()
        except ValueError:
            self.show([("error", "请核对预算、单价与已用次数。次数须为非负整数。")])
            return
        self.go.config(state="disabled")
        self.paste.config(state="disabled")
        self.input.config(state="disabled")

        def finish(job):
            self.go.config(state="normal")
            self.paste.config(state="normal")
            self.input.config(state="normal")
            if self.sessions[self.choice.get()] is not session:
                return
            if job.exception():
                self.show([("error", str(job.exception()))])
                return
            result = job.result()
            if record:
                self.attempts.set(str(attempts))
            lines = follow_lines(
                result, self.previous, budget, materials_only=session.get("materials_only", False)
            )
            if "mods" in result:
                self.previous = result["mods"]
            self.show(lines)

        self.submit(
            lambda: assess(session, raw, price, attempts=attempts, remaining=budget),
            finish,
            "正在核对当前词缀并重算剩余消耗…",
        )


def follow_lines(r, previous, budget=None, *, materials_only=False):
    if budget is not None and r["status"] in ("继续", "可收手", "可选精修"):
        cost = r.get("total") if r.get("total") is not None else r.get("materials")
        if "click_chaos" in r:
            cost = r["click_chaos"]
        if cost is not None and cost > budget:
            r = {
                **r,
                "status": "停手",
                "currencies": [],
                "reason": f"本次材料需要 {cost:,.2f} 混沌石，超过剩余预算 {budget:g}。"
                if "click_chaos" in r
                else f"剩余期望花费至少 {cost:,.2f} 混沌石，超过你填写的 {budget:g} 混沌石。",
            }
    lines = [("heading", r["status"]), ("body", r["reason"])]
    if cur := r.get("currencies"):
        omens = [tw_name(n) for n in cur if n.startswith("Omen of ")]
        action = "，再" if omens else ""
        lines.append(
            (
                "title",
                ("先启用 " + "、".join(omens) if omens else "")
                + action
                + "使用 "
                + " → ".join(tw_name(n) for n in cur if not n.startswith("Omen of ")),
            )
        )
    if "goals" in r:
        lines.append(
            (
                "body",
                f"达标 {len(r['matched'])}/{len(r['goals'])}。还缺："
                + ("、".join(g for g in r["goals"] if g not in r["matched"]) or "无"),
            )
        )
    if r["status"] != "停手":
        if r.get("gate"):
            lines.extend(gate_lines(r["gate"]))
        lines.extend(finish_lines(r.get("finish", [])))
    if previous is not None and "mods" in r:
        mods = r["mods"]
        for title, a, b in (("新增", mods, previous), ("移除", previous, mods)):
            if diff := a.keys() - b.keys():
                lines.append(("body", title + "：" + "、".join(a[k] for k in sorted(diff))))
    if "success" in r:
        lines.append(("body", f"从当前状态，这件装备在停手前达标的概率为 {r['success']:.3%}。"))
        if r.get("first_stop") is not None:
            lines.append(("body", f"下一颗误删保留词缀的概率为 {r['first_stop']:.1%}。"))
        lines.append(
            (
                "body",
                "本件做到成功或停手，平均还需 " + _material_list(r["this_item"]) + "。",
            )
        )
    if r.get("expected_units"):
        lines.append(
            (
                "body",
                "剩餘平均用量  " + _material_list(r["expected_units"]),
            )
        )
    if "units" in r and not r.get("single_item"):
        lines.append(("title", "从现在做到一件达标装备，含失败重试"))
        lines.append(("body", _material_list(r["units"])))
        if r.get("replacements"):
            lines.append(("body", f"预计还需 {r['replacements']:,.2f} 件同起点底材。"))
        if not materials_only and r.get("missing"):
            lines.append(("body", "缺少行情：" + "、".join(map(tw_name, r["missing"]))))
    if not materials_only and r.get("total") is not None:
        lines.append(("title", f"预计还需 {r['total']:,.2f} 混沌石"))
    elif not materials_only and r.get("materials") is not None:
        lines.append(
            ("body", f"材料约 {r['materials']:,.2f} 混沌石。填入同起点单价可计入换底费用。")
        )
    if r.get("note"):
        lines.append(("body", r["note"]))
    if not materials_only and "budget_spend" in r:
        lines.append(("body", f"从现在做到达标或停手，平均还需 {r['budget_spend']:,.2f} 混沌石。"))
    if r["status"] == "停手":
        lines.append(("body", "本件停止投入。"))
    return lines
