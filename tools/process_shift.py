# -*- coding: utf-8 -*-
"""Разбор записанной смены одной командой: куски -> разговоры -> файл панели.

Запись смены лежит в папке кусками (tools/record_shift.py), рядом session.json
с учётом времени. Руками это три шага на каждый кусок: запустить пайплайн,
перевести вывод в формат панели, свести куски вместе. Здесь они собраны в одну
команду, потому что на смене человеку некогда держать в голове три.

Запуск:
    python tools/process_shift.py audio/recordings/shift-2026-12-28-1030 \\
        --village "СНТ Кукуево" --manager Орлов
    ... --voice config/voices/orlov.json      слепок голоса менеджера
    ... --no-asr                              только нарезка, без распознавания
    ... --watch                               разбирать куски по ходу смены

Результат — один файл <папка смены>/shift-import.json: одна смена, все
разговоры всех кусков, время по часам дня. Его и загружают в панели через
«Импорт разговоров».

Куски разбираются по одному и результат разбора остаётся рядом как
chunk-NN.pipeline.json. Это не кэш ради скорости, а условие того, что
--watch вообще возможен: заново пересчитывать уже разобранные часы на каждом
круге нельзя, распознавание идёт дольше самой записи.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.shift_from_audio import (                            # noqa: E402
    FORMAT, VERSION, AudioShiftError, convert_chunk, guess_date,
)

OUT_NAME = "shift-import.json"
# Куски закрываются раз в час; десять секунд — пауза, при которой слежение
# ничего не стоит, а панель обновляется сразу после реза.
WATCH_PAUSE = 10.0


class ShiftError(RuntimeError):
    """То, что нужно сказать человеку словами, а не трассировкой."""


# --------------------------------------------------------------------------- #
# Из чего состоит смена
# --------------------------------------------------------------------------- #

def read_session(folder: Path) -> dict | None:
    """Учёт времени записи, если он есть."""
    path = Path(folder) / "session.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as error:
        raise ShiftError("session.json не читается (%s). Удалите его — тогда "
                         "куски разберутся без учёта времени." % error) from error


def report_path(audio: Path) -> Path:
    """Куда пайплайн кладёт разбор этого куска."""
    return audio.with_name(audio.stem + ".pipeline.json")


def plan_chunks(folder: Path, session: dict | None) -> list[dict]:
    """Список кусков к разбору.

    Закрытым считается кусок, перечисленный в session.json: запись добавляет
    его туда только после того, как WAV закрыт. Тот кусок, в который пишут
    прямо сейчас, в манифесте ещё не значится — и правильно, разбирать
    недописанный файл нечего.
    """
    folder = Path(folder)
    plan = []
    if session:
        for entry in session.get("chunks", []):
            audio = folder / str(entry.get("file") or "")
            if not audio.exists():
                continue
            started = str(entry.get("started_at") or "")
            plan.append({
                "index": int(entry.get("index") or len(plan) + 1),
                "file": audio.name,
                "audio": audio,
                "report": report_path(audio),
                # Время дня берём у самого куска: рез ждёт тишины и уезжает от
                # ровного часа на минуты, по offset_s время врало бы.
                "base": started or str(session.get("started_at") or ""),
                "offset_s": 0.0 if started else float(entry.get("offset_s") or 0.0),
            })
        return plan

    for number, audio in enumerate(sorted(folder.glob("*.wav")), start=1):
        plan.append({
            "index": number,
            "file": audio.name,
            "audio": audio,
            "report": report_path(audio),
            "base": "",
            "offset_s": 0.0,
        })
    return plan


def shift_date(session: dict | None, session_id: str) -> str:
    """Дата смены: из её имени, иначе из времени начала записи."""
    started = str((session or {}).get("started_at") or "")
    fallback = started[:10] if len(started) >= 10 and started[4:5] == "-" else None
    return guess_date(session_id, fallback)


def chunk_shift_id(session_id: str, index: int) -> str:
    """Идентификатор, под которым кусок уходит в пайплайн.

    Пайплайн нумерует разговоры внутри своего вызова, поэтому у двух кусков
    получились бы одинаковые visit_id, а панель склеивает визиты именно по ним.
    Свой идентификатор на кусок разводит их сразу, в месте рождения.
    """
    return "%s-c%02d" % (session_id, index)


def unique_visit_id(visit_id: str, index: int, seen: set) -> str:
    """Страховка на случай разбора, сделанного до появления этого правила."""
    candidate = visit_id
    if candidate in seen:
        candidate = "%s-c%02d" % (visit_id, index)
    attempt = 1
    while candidate in seen:
        attempt += 1
        candidate = "%s-c%02d-%d" % (visit_id, index, attempt)
    seen.add(candidate)
    return candidate


# --------------------------------------------------------------------------- #
# Разбор куска
# --------------------------------------------------------------------------- #

def asr_ready() -> bool:
    """Установлено ли распознавание. Проверяем до разбора: узнать об этом
    через час работы, по пустым репликам, обидно."""
    import importlib.util

    return importlib.util.find_spec("faster_whisper") is not None


def analyse(audio: Path, shift_id: str, report: Path, model: str = "small",
            no_asr: bool = False, voice: str | None = None) -> dict:
    """Единственное место, где нужен звуковой слой.

    Вынесено отдельной функцией ради тестов: подменив её, весь путь от кусков
    до файла панели можно прогнать без звука, numpy и моделей.
    """
    try:
        from audio import pipeline
    except ImportError as error:                                # pragma: no cover
        raise ShiftError(
            "Звуковой слой не установлен (%s).\n"
            "    python -m pip install -r requirements-audio.txt" % error) from error
    return pipeline.run(str(audio), shift_id, str(report), model_size=model,
                        no_asr=no_asr, voice=voice)


def analyse_pending(chunks: list[dict], session_id: str, model: str = "small",
                    no_asr: bool = False, voice: str | None = None,
                    force: bool = False, log=print) -> int:
    """Разбирает куски, у которых разбора ещё нет. Возвращает, сколько сделал."""
    pending = {c["file"] for c in chunks if force or not c["report"].exists()}
    if pending and not no_asr and not asr_ready():
        log("faster-whisper не установлен: нарезка и голоса отработают, а текст "
            "реплик останется пустым.")
        log("    поставить распознавание:   python -m pip install faster-whisper")
        log("    проверить только нарезку:  --no-asr")

    done = 0
    for chunk in chunks:
        if chunk["file"] not in pending:
            log("кусок %s: разбор уже есть, беру готовый (%s)" % (
                chunk["file"], chunk["report"].name))
            continue
        log("кусок %s: разбираю..." % chunk["file"])
        analyse(chunk["audio"], chunk_shift_id(session_id, chunk["index"]),
                chunk["report"], model, no_asr, voice)
        done += 1
    return done


# --------------------------------------------------------------------------- #
# Склейка кусков в одну смену
# --------------------------------------------------------------------------- #

def merge(chunks: list[dict], session: dict | None, session_id: str, village: str,
          manager: str = "", keep_empty: bool = False, log=print) -> dict:
    """Собирает разборы кусков в один файл формата панели.

    Порядок визитов — порядок записи: кусок за куском, внутри куска как нашёл
    пайплайн. Это и есть порядок времени, причём он не ломается на смене,
    перешедшей через полночь, где сортировка по строке «ЧЧ:ММ» соврала бы.
    """
    if not village:
        raise ShiftError("Не указан посёлок: --village \"СНТ Кукуево\".")

    day = shift_date(session, session_id)
    visits: list[dict] = []
    seen: set = set()
    rejected = 0
    silent = []

    for chunk in chunks:
        if not chunk["report"].exists():
            continue
        payload = json.loads(chunk["report"].read_text(encoding="utf-8"))
        try:
            piece = convert_chunk(
                payload, village, chunk["base"], chunk["offset_s"],
                manager=manager, date=day, keep_empty=keep_empty,
                shift_id=session_id,
                visit_prefix=chunk_shift_id(session_id, chunk["index"]))
        except AudioShiftError as error:
            # Кусок без единой распознанной реплики — обычное дело: час тишины
            # или смена, записанная с --no-asr. Это не повод ронять разбор.
            silent.append((chunk["file"], str(error)))
            rejected += len(payload.get("rejected", []))
            continue
        rejected += piece["source"]["rejected"]
        for visit in piece["shifts"][0]["visits"]:
            visit["visit_id"] = unique_visit_id(visit["visit_id"], chunk["index"], seen)
            visits.append(visit)

    for name, why in silent:
        log("кусок %s: разговоров нет (%s)" % (name, why.split(".")[0].lower()))

    if not visits:
        raise ShiftError(
            "Ни одного разговора с текстом во всей смене.\n"
            "Если разбор шёл без распознавания (--no-asr или нет "
            "faster-whisper), реплики пустые, и панели нечего показывать:\n"
            "    python -m pip install faster-whisper\n"
            "    python tools/process_shift.py <папка> --village ... --force\n"
            "Если распознавание было, посмотрите chunk-NN.pipeline.json: "
            "возможно, микрофон писал тишину.")

    return {
        "format": FORMAT,
        "version": VERSION,
        "source": {
            "kind": "microphone",
            "recording": {
                "folder": session_id,
                "chunks": len(chunks),
                "duration_s": (session or {}).get("duration_s", 0),
                # Без session.json время визитов — отсчёт от начала файла.
                "timed": bool(session),
            },
            "rejected": rejected,
        },
        "shifts": [{
            "shift_id": session_id,
            "village": village,
            "date": day,
            "manager": manager or str((session or {}).get("manager") or ""),
            "visits": visits,
        }],
    }


def process(folder: Path | str, village: str, manager: str = "",
            voice: str | None = None, model: str = "small", no_asr: bool = False,
            force: bool = False, keep_empty: bool = False, log=print) -> dict:
    """Вся смена: разобрать что не разобрано и переписать файл для панели."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ShiftError("Папки смены нет: %s" % folder)

    session = read_session(folder)
    chunks = plan_chunks(folder, session)
    if not chunks:
        raise ShiftError(
            "В папке нет ни одного куска записи (*.wav): %s\n"
            "Если смена ещё идёт, первый кусок появится после первого реза." % folder)

    session_id = str((session or {}).get("session_id") or folder.name)
    if session is None:
        log("session.json в папке нет: учёта времени нет, время визитов — "
            "отсчёт от начала каждого куска, а не часы дня.")

    fresh = analyse_pending(chunks, session_id, model, no_asr, voice, force, log)
    result = merge(chunks, session, session_id, village, manager, keep_empty, log)

    out_path = folder / OUT_NAME
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    shift = result["shifts"][0]
    turns = sum(len(v["turns"]) for v in shift["visits"])
    where = "смена %s, посёлок %s" % (session_id, village)
    if shift["manager"]:
        where += ", менеджер " + shift["manager"]
    log("")
    log(where)
    log("кусков %d (разобрано сейчас %d, взято готовых %d)" % (
        len(chunks), fresh, len(chunks) - fresh))
    log("разговоров %d, реплик %d, отброшено как не-консультации %d" % (
        len(shift["visits"]), turns, result["source"]["rejected"]))
    log("файл для панели: %s" % out_path)
    log("Загрузите его в панели: «Импорт разговоров» -> выбрать файл.")

    return {
        "path": out_path,
        "chunks": len(chunks),
        "fresh": fresh,
        "visits": len(shift["visits"]),
        "turns": turns,
        "rejected": result["source"]["rejected"],
    }


# --------------------------------------------------------------------------- #
# Прямой эфир
# --------------------------------------------------------------------------- #

def watch(folder: Path | str, village: str, pause: float = WATCH_PAUSE,
          rounds: int | None = None, log=print, **options) -> dict | None:
    """Разбирает куски по ходу смены.

    Пока вагончик работает, панель не должна ждать вечера: каждый закрытый
    кусок уходит в разбор, и файл смены переписывается целиком — импорт в
    панели склеивает визиты по visit_id, поэтому повторная загрузка того же
    файла ничего не удваивает.

    rounds ограничивает число кругов — нужен тестам, человеку же нужен Ctrl+C.
    """
    folder = Path(folder)
    log("Слежу за папкой смены: %s" % folder)
    log("Каждый закрытый кусок уходит в разбор. Закончить — Ctrl+C.")

    handled: set = set()
    summary = None
    circle = 0
    try:
        while rounds is None or circle < rounds:
            circle += 1
            session = read_session(folder)
            chunks = plan_chunks(folder, session)
            new = [c for c in chunks if c["file"] not in handled]
            if new:
                log("\nновых закрытых кусков: %d (%s)" % (
                    len(new), ", ".join(c["file"] for c in new)))
                handled.update(c["file"] for c in chunks)
                try:
                    summary = process(folder, village, log=log, **options)
                except ShiftError as error:
                    # Ранние куски бывают без единого разговора; смена идёт
                    # дальше, и бросать слежение из-за этого незачем.
                    log(str(error))
            if rounds is None or circle < rounds:
                time.sleep(pause)
    except KeyboardInterrupt:
        log("\nСлежение остановлено.")
    if summary:
        log("Последний файл панели: %s" % summary["path"])
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="папка смены из tools/record_shift.py")
    parser.add_argument("--village", required=True, help="посёлок смены")
    parser.add_argument("--manager", default="", help="кто вёл приём")
    parser.add_argument("--voice", default=None,
                        help="слепок голоса менеджера из tools/enroll_manager.py")
    parser.add_argument("--model", default="small",
                        help="размер модели faster-whisper")
    parser.add_argument("--no-asr", action="store_true",
                        help="только нарезка и голоса, без распознавания")
    parser.add_argument("--force", action="store_true",
                        help="разобрать заново даже те куски, у которых разбор есть")
    parser.add_argument("--keep-empty", action="store_true",
                        help="оставить реплики, которые ASR не разобрал")
    parser.add_argument("--watch", action="store_true",
                        help="следить за папкой и разбирать куски по ходу смены")
    args = parser.parse_args()

    options = dict(manager=args.manager, voice=args.voice, model=args.model,
                   no_asr=args.no_asr, force=args.force, keep_empty=args.keep_empty)
    try:
        if args.watch:
            watch(args.folder, args.village, **options)
        else:
            process(args.folder, args.village, **options)
    except ShiftError as error:
        print(error)
        return 1
    except KeyboardInterrupt:
        # Разбор часа записи идёт минутами, и прерывать его нормально:
        # разобранные куски уже лежат рядом, следующий запуск начнёт с них.
        print("\nПрервано. Разобранные куски остались в папке смены.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
