# SPDX-License-Identifier: GPL-3.0-only
"""Publish stage counts from an isolated desktop worker while stdout carries its result."""

import json
import os
from pathlib import Path

PROGRESS_ENV = "POE2BRAIN_DESKTOP_PROGRESS_FILE"


def report_stage(completed, total, label):
    path = os.environ.get(PROGRESS_ENV)
    if path:
        try:
            Path(path).write_text(
                json.dumps({"completed": completed, "total": total, "label": label}),
                encoding="utf-8",
            )
        except OSError:
            # Progress is optional; calculation results still travel via stdout.
            pass
