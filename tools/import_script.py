# -*- coding: utf-8 -*-
"""Ставит скрипт, выгруженный из панели, рабочим скриптом агента.

Панель умеет загрузить чужой скрипт обслуживания и показать по нему слабые
места. Но разбирать разговоры по нему агент начнёт только после того, как
скрипт ляжет в config/script.yaml — это единственный источник правды для
core/analyze_visit.py и для генератора разметки.

Запуск: python tools/import_script.py путь/к/script.json
        python tools/import_script.py script.json --dry-run

Старый файл сохраняется рядом как config/script.yaml.bak. Комментарии из
прежнего YAML в новый файл не переносятся — их там физически нет.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.export_script import FORMAT                       # noqa: E402

TARGET = ROOT / "config" / "script.yaml"
HEADER = (
    "# Скрипт обслуживания, загруженный через панель SkyNet Signal.\n"
    "# Источник: %s\n"
    "# Файл перезаписан командой tools/import_script.py; прежняя версия лежит\n"
    "# рядом как script.yaml.bak. Агент сверяет разговоры именно с этим файлом.\n\n"
)


class ScriptError(ValueError):
    """Загруженный файл нельзя считать скриптом."""


def to_yaml_script(payload: dict, previous: dict | None = None) -> dict:
    """Собирает YAML-структуру: этапы из загруженного файла, словари — из него
    же, а чего нет — из прежнего скрипта, чтобы не обнулить таксономии."""
    if not isinstance(payload, dict):
        raise ScriptError("Ожидался объект JSON со скриптом.")
    if payload.get("format") != FORMAT:
        raise ScriptError(
            "Неизвестный format: %r. Нужен %r." % (payload.get("format"), FORMAT)
        )
    stages = payload.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ScriptError("В скрипте нет ни одного этапа (stages).")

    previous = previous or {}
    out_stages = []
    seen: set[str] = set()
    for number, stage in enumerate(stages, 1):
        if not isinstance(stage, dict):
            raise ScriptError("Этап %d не является объектом." % number)
        stage_id = str(stage.get("id") or "").strip()
        if not stage_id:
            raise ScriptError("У этапа %d нет id." % number)
        if stage_id in seen:
            raise ScriptError("Этап %s встречается дважды." % stage_id)
        seen.add(stage_id)
        item = {
            "id": stage_id,
            "name": stage.get("name") or stage_id,
            "must": stage.get("must") or "",
            "applies_to": list(stage.get("applies_to") or ["all_business"]),
            "phrases": list(stage.get("phrases") or []),
            "why": stage.get("why") or "",
        }
        if stage.get("objections"):
            item["objections"] = [
                {"trigger": o.get("trigger", ""), "answer": o.get("answer", "")}
                for o in stage["objections"] if isinstance(o, dict)
            ]
        out_stages.append(item)

    def keep(name: str, fallback):
        value = payload.get(name)
        return value if value else previous.get(name, fallback)

    return {
        "version": int(payload.get("version") or previous.get("version") or 1),
        "stages": out_stages,
        "statuses": keep("statuses", ["done", "partial", "missed",
                                      "not_applicable", "unknown"]),
        "visit_types": keep("visit_types", {}),
        "outcomes": keep("outcomes", {}),
        "deviations": keep("deviations", {}),
    }


def render(script: dict, source: str) -> str:
    body = yaml.safe_dump(script, allow_unicode=True, sort_keys=False,
                          default_flow_style=False, width=100)
    return HEADER % source + body


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="JSON-файл формата " + FORMAT)
    parser.add_argument("--dry-run", action="store_true",
                        help="показать результат, но ничего не записывать")
    args = parser.parse_args()

    source = Path(args.path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    previous = yaml.safe_load(TARGET.read_text(encoding="utf-8")) if TARGET.exists() else {}
    script = to_yaml_script(payload, previous)
    text = render(script, source.name)

    if args.dry_run:
        print(text)
        return

    if TARGET.exists():
        shutil.copyfile(TARGET, TARGET.with_suffix(".yaml.bak"))
    TARGET.write_text(text, encoding="utf-8")
    print("этапов %d -> %s (прежний файл: %s)" % (
        len(script["stages"]), TARGET, TARGET.with_suffix(".yaml.bak")))
    print("Дальше: python tools/export_script.py, затем перезапуск разбора.")


if __name__ == "__main__":
    main()
