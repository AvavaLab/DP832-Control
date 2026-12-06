# DP832 Control — https://github.com/AvavaLab/DP832-Control
# Copyright (C) 2026 Avava (AvavaLab)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Языки: основной русский, дополнительные украинский и английский. Выбор хранится в settings.json."""
import json
import os

import sys

# у собранного .exe настройки лежат рядом с ним, а не во внутренней папке _internal
if getattr(sys, "frozen", False) and sys.platform == "darwin":
    # inside a macOS .app bundle nothing may be written; keep settings and logs in Application Support
    HERE = os.path.join(os.path.expanduser("~/Library/Application Support"), "DP832 Control")
    os.makedirs(HERE, exist_ok=True)
elif getattr(sys, "frozen", False):
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
LANG = "ru"
_TR = None


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(d):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def init():
    global LANG
    LANG = load_settings().get("lang", "ru")


def tr(s):
    global _TR
    if LANG not in ("uk", "en"):
        return s
    if _TR is None:
        try:
            if LANG == "uk":
                from dp_i18n_uk import UK as table
            else:
                from dp_i18n_en import EN as table
        except ImportError:
            table = {}
        _TR = table
    return _TR.get(s, s)
