# -*- coding: utf-8 -*-
"""Выкладывает эталонный скрипт обслуживания в панель.

Агент сверяет каждый разговор с config/script.yaml. Панель должна показывать
ровно тот же скрипт, иначе вкладка «Скрипт» будет рассказывать про одно, а
разбор считаться по другому.

Запуск: python tools/export_script.py
Результат: site/data/script.js (window.SIGNAL_SCRIPT) и site/data/script.json.
"""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.data import load_script                            # noqa: E402

FORMAT = "skynet-signal/script"
OUT = ROOT / "site" / "data"


def to_payload(script: dict, source: str = "config/script.yaml") -> dict:
    """Приводит YAML-скрипт к формату, который читают панель и импорт."""
    stages = []
    for stage in script.get("stages", []):
        item = {
            "id": stage["id"],
            "name": stage.get("name", stage["id"]),
            "must": stage.get("must", ""),
            "applies_to": list(stage.get("applies_to", ["all_business"])),
            "phrases": list(stage.get("phrases", [])),
            "why": stage.get("why", ""),
        }
        if stage.get("objections"):
            item["objections"] = [
                {"trigger": o.get("trigger", ""), "answer": o.get("answer", "")}
                for o in stage["objections"]
            ]
        stages.append(item)

    return {
        "format": FORMAT,
        "version": int(script.get("version", 1)),
        "source": source,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "stages": stages,
        "visit_types": dict(script.get("visit_types", {})),
        "outcomes": dict(script.get("outcomes", {})),
        "deviations": dict(script.get("deviations", {})),
    }


def main() -> None:
    payload = to_payload(load_script())
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (OUT / "script.json").write_text(text, encoding="utf-8")
    (OUT / "script.js").write_text("window.SIGNAL_SCRIPT = " + text + ";\n",
                                   encoding="utf-8")
    print("этапов %d, типов визита %d, %.1f КБ -> %s" % (
        len(payload["stages"]), len(payload["visit_types"]),
        len(text) / 1024, OUT / "script.js"))


if __name__ == "__main__":
    main()
