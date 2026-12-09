# SPDX-License-Identifier: GPL-3.0-only
"""Keep desktop forms compatible with the CLI when either surface changes."""

import pytest
from typer.main import get_command

from poe2brain.cli import app
from poe2brain.desktop_catalog import CATALOG


def test_desktop_forms_match_cli_parameters():
    root = get_command(app)
    for group in CATALOG.values():
        for action in group:
            values = [
                field.default or ("测试" if field.required else "") for field in action.fields
            ]
            arguments = action.arguments(values)
            cmd = root
            for name in action.command.split():
                cmd = cmd.commands[name]
                assert arguments.pop(0) == name
            with cmd.make_context(cmd.name, arguments) as context:
                assert context.params["json_output"]


def test_player_input_is_passed_as_literal_text():
    assert list(CATALOG) == ["BD 分析与优化", "装备制作模拟"]
    audit = CATALOG["BD 分析与优化"][0]
    assert audit.arguments(["--help"])[-2:] == ["--", "--help"]
    with pytest.raises(ValueError, match="請填寫"):
        audit.arguments(["  "])
