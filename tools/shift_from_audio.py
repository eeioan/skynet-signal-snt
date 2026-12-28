# -*- coding: utf-8 -*-
"""Превращает разбор записи в файл, который принимает панель.

audio/pipeline.py режет запись смены на разговоры и распознаёт реплики, но
пишет свой внутренний JSON. Панель читает формат skynet-signal/conversations —
тот самый, что описан в окне импорта. Этот скрипт переводит одно в другое.

Запуск:
    python tools/shift_from_audio.py out/shift-2026-12-28-1030.json \\
        --village "СНТ Кукуево" --manager Орлов

Результат по умолчанию кладётся рядом с исходным файлом, имя — <имя>-import.json.
Дальше файл загружается в панели: «Импорт разговоров» -> выбрать файл.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
from pathlib import Path

FORMAT = "skynet-signal/conversations"
VERSION = 1

# Пайплайн размечает роли своими словами; панель ждёт manager/visitor.
ROLES = {
    "manager": "manager", "менеджер": "manager", "operator": "manager",
    "visitor": "visitor", "посетитель": "visitor", "client": "visitor",
    "guest": "visitor",
}

DATE_IN_NAME = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")


class AudioShiftError(ValueError):
    """Файл не похож на вывод audio/pipeline.py."""


def guess_date(shift_id: str, fallback: str | None = None) -> str:
    """Дата смены из её идентификатора: shift-2026-12-28-1030 -> 2026-12-28."""
    found = DATE_IN_NAME.search(shift_id or "")
    if found:
        return found.group(0)
    return fallback or datetime.date.today().isoformat()


def guess_time(visit: dict) -> str:
    """Время визита. У пайплайна это отсчёт от начала записи, а не часы дня,
    поэтому без --started-at честнее оставить то, что он посчитал."""
    started = str(visit.get("started_at") or "").strip()
    return started if re.fullmatch(r"\d{1,2}:\d{2}", started) else ""


def shift_time(started_at: str, offset: str) -> str:
    """Сдвигает отсчёт от начала записи на реальное время её начала."""
    if not started_at or not offset:
        return started_at
    try:
        base_h, base_m = (int(x) for x in offset.split(":"))
        off_h, off_m = (int(x) for x in started_at.split(":"))
    except ValueError:
        return started_at
    total = (base_h * 60 + base_m) + (off_h * 60 + off_m)
    return "%02d:%02d" % ((total // 60) % 24, total % 60)


def convert(payload: dict, village: str, manager: str = "",
            date: str | None = None, started_at: str = "",
            keep_empty: bool = False) -> dict:
    if not isinstance(payload, dict) or "visits" not in payload:
        raise AudioShiftError(
            "В файле нет поля visits. Это должен быть вывод "
            "python -m audio.pipeline --out ..."
        )
    if not village:
        raise AudioShiftError("Не указан посёлок: --village \"СНТ Кукуево\".")

    shift_id = str(payload.get("shift_id") or "shift")
    day = date or guess_date(shift_id)

    visits = []
    skipped = 0
    for source in payload["visits"]:
        turns = []
        for turn in source.get("turns", []):
            text = str(turn.get("text") or "").strip()
            if not text and not keep_empty:
                # Реплика без текста — это кусок, который ASR не разобрал.
                # Пускать её в панель незачем: агенту нечего читать.
                continue
            turns.append({
                "idx": len(turns),
                "speaker": ROLES.get(str(turn.get("speaker") or "").lower(), "visitor"),
                "text": text,
            })
        if not turns:
            skipped += 1
            continue
        visits.append({
            "visit_id": source.get("visit_id") or "%s-a%02d" % (shift_id, len(visits) + 1),
            "started_at": shift_time(guess_time(source), started_at),
            "turns": turns,
        })

    if not visits:
        raise AudioShiftError(
            "Ни одного разговора с текстом. Пайплайн запускали с --no-asr? "
            "Тогда реплики пустые, и панели нечего показывать."
        )

    return {
        "format": FORMAT,
        "version": VERSION,
        "source": {
            "kind": "microphone",
            "recording": payload.get("recording", {}),
            "rejected": len(payload.get("rejected", [])) + skipped,
        },
        "shifts": [{
            "shift_id": shift_id,
            "village": village,
            "date": day,
            "manager": manager,
            "visits": visits,
        }],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="JSON, который написал audio/pipeline.py")
    parser.add_argument("--village", required=True, help="посёлок смены")
    parser.add_argument("--manager", default="", help="кто вёл приём")
    parser.add_argument("--date", default=None, help="дата смены, ГГГГ-ММ-ДД")
    parser.add_argument("--started-at", default="",
                        help="во сколько включили запись, ЧЧ:ММ — тогда время "
                             "визитов станет часами дня, а не отсчётом от нуля")
    parser.add_argument("--keep-empty", action="store_true",
                        help="оставить реплики, которые ASR не разобрал")
    parser.add_argument("--out", default=None, help="куда записать файл для панели")
    args = parser.parse_args()

    source = Path(args.path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    try:
        result = convert(payload, args.village, args.manager, args.date,
                         args.started_at, args.keep_empty)
    except AudioShiftError as error:
        print(error)
        return 1

    out_path = Path(args.out) if args.out else source.with_name(source.stem + "-import.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    shift = result["shifts"][0]
    turns = sum(len(v["turns"]) for v in shift["visits"])
    print("разговоров %d, реплик %d, пропущено пустых %d" % (
        len(shift["visits"]), turns, result["source"]["rejected"]))
    print("файл для панели:", out_path)
    print("Загрузите его в панели: «Импорт разговоров» -> выбрать файл.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
