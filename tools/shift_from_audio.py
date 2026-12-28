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


def clock_seconds(value: str) -> int | None:
    """Секунда суток из «2026-12-28T10:30:00» или из «10:30»."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        parts = text.split(":")
        try:
            numbers = [int(p) for p in parts]
        except ValueError:
            return None
        if len(numbers) < 2:
            return None
        numbers = (numbers + [0])[:3]
        return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    return moment.hour * 3600 + moment.minute * 60 + moment.second


def wall_clock(session_started_at: str, offset_s: float = 0.0,
               t_start_s: float = 0.0) -> str:
    """Реальное время дня для разговора: ЧЧ:ММ.

    Между панелью и пайплайном ровно две величины. Панель показывает часы дня,
    пайплайн считает секунды от начала своего файла. Складываем: когда начался
    отсчёт (смена или кусок), сколько секунд от него до начала куска и сколько
    от начала куска до разговора. Пустая строка, если отсчёт неизвестен —
    выдумывать время хуже, чем его не показать.
    """
    base = clock_seconds(session_started_at)
    if base is None:
        return ""
    total = int(base + float(offset_s or 0.0) + float(t_start_s or 0.0))
    return "%02d:%02d" % ((total // 3600) % 24, (total % 3600) // 60)


def visit_offset(visit: dict) -> float:
    """Сколько секунд от начала файла до разговора.

    У свежего вывода пайплайна есть t_start в секундах; у старых выгрузок
    остался только started_at — тот же отсчёт, но огрублённый до минуты.
    """
    t_start = visit.get("t_start")
    if isinstance(t_start, (int, float)):
        return float(t_start)
    return float(clock_seconds(guess_time(visit)) or 0.0)


def visit_clock(visit: dict, started_at: str = "", session_started_at: str = "",
                chunk_offset_s: float = 0.0) -> str:
    """Время визита для панели. Если известно начало отсчёта по часам дня,
    считаем от него по секундам; иначе остаёмся на минутном отсчёте пайплайна.
    """
    if session_started_at:
        return wall_clock(session_started_at, chunk_offset_s, visit_offset(visit))
    return shift_time(guess_time(visit), started_at)


def convert(payload: dict, village: str, manager: str = "",
            date: str | None = None, started_at: str = "",
            keep_empty: bool = False, session_started_at: str = "",
            chunk_offset_s: float = 0.0, shift_id: str | None = None,
            visit_prefix: str = "") -> dict:
    """Перевод одного вывода пайплайна в формат панели.

    session_started_at и chunk_offset_s нужны, когда кусок смены разбирается
    отдельно от неё: тогда время дня считается по часам, а не по отсчёту от
    нуля файла. shift_id и visit_prefix позволяют собрать несколько кусков в
    одну смену — у кусков свои идентификаторы, а смена в панели одна.
    """
    if not isinstance(payload, dict) or "visits" not in payload:
        raise AudioShiftError(
            "В файле нет поля visits. Это должен быть вывод "
            "python -m audio.pipeline --out ..."
        )
    if not village:
        raise AudioShiftError("Не указан посёлок: --village \"СНТ Кукуево\".")

    shift_id = str(shift_id or payload.get("shift_id") or "shift")
    prefix = visit_prefix or shift_id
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
        own_id = "%s-a%02d" % (prefix, len(visits) + 1)
        visits.append({
            "visit_id": source.get("visit_id") or own_id,
            "started_at": visit_clock(source, started_at, session_started_at,
                                      chunk_offset_s),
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


def convert_chunk(payload: dict, village: str, session_started_at: str,
                  chunk_offset_s: float = 0.0, **extra) -> dict:
    """Тот же перевод, но для куска смены: время дня обязательно.

    Отдельное имя, чтобы в process_shift было видно, что кусок переводится не
    сам по себе, а как часть смены, у которой есть начало по часам.
    """
    return convert(payload, village, session_started_at=session_started_at,
                   chunk_offset_s=chunk_offset_s, **extra)


def chunk_for(session: dict, filename: str) -> dict | None:
    """Запись о куске в session.json по имени файла, который разобрал пайплайн."""
    for chunk in session.get("chunks", []):
        if str(chunk.get("file") or "") == filename:
            return chunk
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="JSON, который написал audio/pipeline.py")
    parser.add_argument("--session", default=None,
                        help="session.json от записи смены — тогда время визитов "
                             "считается по часам дня, а --started-at не нужен")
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

    # Начало отсчёта по часам дня: либо из учёта времени записи, либо руками.
    base = ""
    if args.session:
        session = json.loads(Path(args.session).read_text(encoding="utf-8"))
        chunk = chunk_for(session, str(payload.get("recording", {}).get("file") or ""))
        if chunk:
            # У куска есть своё время начала: рез ждал тишины и мог уехать от
            # ровного часа на несколько минут, по offset_s время было бы врать.
            base = str(chunk.get("started_at") or "")
        if not base:
            base = str(session.get("started_at") or "")
            print("Куска %s в session.json нет: считаю время от начала смены."
                  % payload.get("recording", {}).get("file"))

    try:
        result = convert(payload, args.village, args.manager, args.date,
                         args.started_at, args.keep_empty,
                         session_started_at=base)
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
