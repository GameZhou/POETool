# SPDX-License-Identifier: GPL-3.0-only
"""Selectable step-by-step crafting reports in the desktop text viewer."""

from tkinter.font import Font

# A short label at the left of each field remains visible independently of colour.
FIELDS = {
    "recipe_base": ("底材", "#b9cada"),
    "recipe_check": ("核對", "#9bd7c3"),
    "recipe_action": ("操作", "#b9cada"),
    "recipe_keep": ("保留", "#b9cada"),
    "recipe_pass": ("續做", "#9bd7c3"),
    "recipe_branch": ("分支", "#e9bd85"),
    "recipe_stop": ("收手", "#e9bd85"),
    "recipe_done": ("完成", "#9bd7c3"),
    "recipe_state": ("進度", "#aebcc9"),
    "recipe_sample": ("示例", "#aebcc9"),
    "recipe_note": ("備註", "#aebcc9"),
}
SECONDARY = {"recipe_state", "recipe_sample", "recipe_note"}


def configure_recipe(widget):
    font = Font(widget, font=widget.tag_cget("body", "font"))
    family, size = font.actual("family"), font.actual("size")
    em = font.measure("製")
    inset, gutter = em // 2, int(3.1 * em)
    widget.tag_configure("step_gap", font=(family, 1), spacing3=em // 3)
    widget.tag_configure(
        "recipe_step",
        font=(family, size + 1, "bold"),
        foreground="#f2f4f6",
        background="#28343f",
        wrap="word",
        lmargin1=inset,
        lmargin2=inset,
        spacing1=em // 2,
        spacing3=em // 3,
    )
    widget.tag_configure("step_number", foreground="#f1cb89")
    widget.tag_configure("step_chance", font=(family, max(size - 1, 9)), foreground="#cad6e1")
    widget.tag_configure(
        "recipe_field",
        font=widget.tag_cget("body", "font"),
        wrap="char",
        lmargin1=inset,
        lmargin2=gutter,
        tabs=(gutter,),
        tabstyle="wordprocessor",
        spacing1=em // 3,
        spacing2=2,
        spacing3=1,
    )
    widget.tag_configure("field_continuation", spacing1=1)
    widget.tag_configure("branch_list", lmargin2=gutter + font.measure("• "))
    widget.tag_configure("recipe_secondary", font=(family, max(size - 1, 9)), foreground="#b3c0cc")
    for tag, (_, colour) in FIELDS.items():
        widget.tag_configure(tag, font=(family, max(size - 1, 9), "bold"), foreground=colour)
    widget.tag_configure(
        "material_head",
        font=(family, max(size - 1, 9), "bold"),
        foreground="#b9cada",
        background="#25303a",
        spacing1=3,
        spacing3=3,
    )
    widget.tag_configure(
        "material_row",
        font=widget.tag_cget("body", "font"),
        spacing1=2,
        spacing3=2,
        wrap="char",
    )
    widget.tag_configure("material_quantity", foreground="#f1cb89")


def _material_columns(widget, lines):
    # Put figures first so a long currency name can wrap naturally in the last column.
    font = Font(widget, font=widget.tag_cget("body", "font"))
    header = Font(widget, font=widget.tag_cget("material_head", "font"))
    gap = font.measure("製") + 2
    first, second = header.measure("一次"), header.measure("平均")
    for tag, text in lines:
        if tag == "material_row":
            _, once, mean = text.split("\t")
            first = max(first, font.measure(once))
            second = max(second, font.measure(mean))
    first += gap // 2
    second += first + gap
    for tag in ("material_head", "material_row"):
        widget.tag_configure(
            tag,
            tabs=(first, "right", second, "right", second + gap, "left"),
            tabstyle="wordprocessor",
            lmargin2=second + gap,
        )


def write_report(widget, lines):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    if any(tag == "material_head" for tag, _ in lines):
        _material_columns(widget, lines)
    for tag, text in lines:
        if tag == "recipe_step":
            title, _, chance = text.partition("\t")
            widget.insert("end", "\n", "step_gap")
            if chance:
                number, _, name = title.partition("　")
                widget.insert("end", number + "　", (tag, "step_number"))
                widget.insert("end", name, tag)
                widget.insert("end", "   " + chance.replace(" ", "\u202f"), (tag, "step_chance"))
            else:
                widget.insert("end", title, tag)
            widget.insert("end", "\n", tag)
        elif tag in FIELDS:
            paragraphs = text.splitlines()
            for i, line in enumerate(paragraphs):
                field = ("recipe_field",) if not i else ("recipe_field", "field_continuation")
                if tag == "recipe_branch" and len(paragraphs) > 1:
                    field += ("branch_list",)
                    line = "• " + line
                label = FIELDS[tag][0] if not i else ""
                widget.insert("end", label + "\t", (*field, tag))
                face = (*field, "recipe_secondary") if tag in SECONDARY else field
                widget.insert("end", line + "\n", face)
        elif tag in ("material_head", "material_row"):
            name, once, mean = text.split("\t")
            widget.insert("end", "\t" + once + "\t", tag)
            face = (tag, "material_quantity") if tag == "material_row" else tag
            widget.insert("end", mean, face)
            widget.insert("end", "\t" + name + "\n", tag)
        else:
            widget.insert("end", text + "\n", tag)
    widget.configure(state="disabled")
