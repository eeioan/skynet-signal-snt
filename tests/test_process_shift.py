# -*- coding: utf-8 -*-
"""Смена, записанная кусками, должна доезжать до панели одним файлом.

Самое дорогое здесь не разбор звука, а шов между кусками: у каждого свой
отсчёт от нуля, своя нумерация разговоров и своё время дня. Если шов разойдётся,
панель покажет два разговора под одним номером или визит в 00:12 вместо 11:44,
и заметить это будет нечем — звука рядом уже не будет.

Звук, whisper и numpy здесь не нужны: разбор куска подменяется, а на вход
кладутся готовые chunk-NN.pipeline.json в формате пайплайна.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools import process_shift
from tools.process_shift import ShiftError, process
from tools.shift_from_audio import wall_clock

ROOT = Path(__file__).resolve().parents[1]

SESSION = {
    "session_id": "shift-2026-12-28-1030",
    "started_at": "2026-12-28T10:30:00",
    "device": "USB Microphone",
    "manager": "",
    "village": "",
    "samplerate": 16000,
    "channels": 1,
    "chunk_minutes": 60,
    "duration_s": 7200.0,
    "finished_at": "2026-12-28T12:32:00",
    "chunks": [
        {"index": 1, "file": "chunk-01.wav", "offset_s": 0.0,
         "started_at": "2026-12-28T10:30:00", "duration_s": 3720.0,
         "speech_s": 900.0},
        # Рез ждал тишины и уехал на две минуты от ровного часа: время дня
        # во втором куске считается от его started_at, а не от offset_s.
        {"index": 2, "file": "chunk-02.wav", "offset_s": 3600.0,
         "started_at": "2026-12-28T11:32:00", "duration_s": 3480.0,
         "speech_s": 800.0},
    ],
}


def pipeline_output(shift_id: str, visits: list[dict]) -> dict:
    """То, что пишет audio/pipeline.py для одного куска."""
    return {
        "shift_id": shift_id,
        "source": "audio",
        "recording": {"file": shift_id + ".wav", "duration_s": 3600.0},
        "visits": visits,
        "rejected": [{"why": "один голос: менеджер сам с собой или по телефону"}],
        "stats": {"visits": len(visits), "rejected": 1},
    }


def visit(visit_id: str, t_start: float, text: str = "Здравствуйте, SkyNet.") -> dict:
    minutes = int(t_start // 60)
    return {
        "visit_id": visit_id,
        "shift_id": "",
        "manager": "",
        "started_at": "%02d:%02d" % (minutes // 60, minutes % 60),
        "t_start": t_start,
        "t_end": t_start + 300,
        "speakers": ["manager", "visitor"],
        "turns": [
            {"idx": 0, "speaker": "manager", "text": text,
             "t_start": t_start, "t_end": t_start + 4},
            {"idx": 1, "speaker": "visitor", "text": "У нас интернета нет.",
             "t_start": t_start + 5, "t_end": t_start + 9},
        ],
    }


FIRST = pipeline_output("shift-2026-12-28-1030-c01", [
    visit("shift-2026-12-28-1030-c01-a01", 720.0),
    visit("shift-2026-12-28-1030-c01-a02", 2400.0),
])
SECOND = pipeline_output("shift-2026-12-28-1030-c02", [
    visit("shift-2026-12-28-1030-c02-a01", 720.0),
])


@pytest.fixture()
def shift_dir(tmp_path: Path) -> Path:
    """Папка смены: манифест, два куска и готовый разбор обоих."""
    folder = tmp_path / "shift-2026-12-28-1030"
    folder.mkdir()
    (folder / "session.json").write_text(
        json.dumps(SESSION, ensure_ascii=False), encoding="utf-8")
    for name, payload in (("chunk-01", FIRST), ("chunk-02", SECOND)):
        (folder / (name + ".wav")).write_bytes(b"")
        (folder / (name + ".pipeline.json")).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return folder


def mute(*args) -> None:
    """Команда разговаривает с человеком печатью; в тестах это шум."""


def panel(folder: Path) -> dict:
    """Файл, который человек загрузит в панель."""
    return json.loads((folder / "shift-import.json").read_text(encoding="utf-8"))


def test_куски_склеиваются_в_одну_смену(shift_dir: Path) -> None:
    lines = []
    report = process(shift_dir, village="СНТ Кукуево", manager="Орлов",
                     log=lines.append)

    produced = panel(shift_dir)
    assert produced["format"] == "skynet-signal/conversations"
    assert len(produced["shifts"]) == 1, "смена одна, кусков может быть сколько угодно"

    shift = produced["shifts"][0]
    assert shift["shift_id"] == "shift-2026-12-28-1030"
    assert shift["village"] == "СНТ Кукуево"
    assert shift["manager"] == "Орлов"
    assert shift["date"] == "2026-12-28"
    assert len(shift["visits"]) == 3
    assert report["chunks"] == 2
    assert report["path"] == shift_dir / "shift-import.json"


def test_время_дня_считается_от_начала_куска(shift_dir: Path) -> None:
    """Визит на 720-й секунде куска, начавшегося в 11:32, — это 11:44."""
    process(shift_dir, village="СНТ Кукуево", log=mute)

    visits = panel(shift_dir)["shifts"][0]["visits"]

    assert [v["started_at"] for v in visits] == ["10:42", "11:10", "11:44"]
    assert wall_clock("2026-12-28T11:32:00", 0.0, 720.0) == "11:44"
    assert wall_clock("23:50", 0.0, 1200.0) == "00:10", "через полночь не ломается"
    assert wall_clock("", 0.0, 720.0) == "", "без отсчёта время не выдумываем"


def test_визиты_идут_по_времени_и_номера_не_повторяются(shift_dir: Path) -> None:
    process(shift_dir, village="СНТ Кукуево", log=mute)
    visits = panel(shift_dir)["shifts"][0]["visits"]

    ids = [v["visit_id"] for v in visits]
    assert len(set(ids)) == len(ids), "панель склеивает визиты по visit_id"
    assert [v["started_at"] for v in visits] == sorted(v["started_at"] for v in visits)


def test_одинаковые_номера_из_разных_кусков_разводятся(shift_dir: Path) -> None:
    """Разбор, сделанный когда-то одним и тем же shift_id на оба куска, не
    должен схлопнуть два разных разговора в один визит панели."""
    same = pipeline_output("shift-2026-12-28-1030", [visit("повтор-a01", 60.0)])
    for name in ("chunk-01", "chunk-02"):
        (shift_dir / (name + ".pipeline.json")).write_text(
            json.dumps(same, ensure_ascii=False), encoding="utf-8")

    process(shift_dir, village="СНТ Кукуево", log=mute)
    visits = panel(shift_dir)["shifts"][0]["visits"]

    assert len(visits) == 2
    assert len({v["visit_id"] for v in visits}) == 2


def test_повторный_запуск_не_переразбирает_куски(tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / "shift-2026-12-28-1030"
    folder.mkdir()
    (folder / "session.json").write_text(
        json.dumps(SESSION, ensure_ascii=False), encoding="utf-8")
    for name in ("chunk-01", "chunk-02"):
        (folder / (name + ".wav")).write_bytes(b"")

    calls = []

    def fake_analyse(audio, shift_id, report, model="small", no_asr=False,
                     voice=None):
        calls.append(Path(audio).name)
        payload = FIRST if Path(audio).name == "chunk-01.wav" else SECOND
        Path(report).write_text(json.dumps(payload, ensure_ascii=False),
                                encoding="utf-8")
        return payload

    monkeypatch.setattr(process_shift, "analyse", fake_analyse)

    first = process(folder, village="СНТ Кукуево", log=mute)
    assert calls == ["chunk-01.wav", "chunk-02.wav"]
    assert first["fresh"] == 2

    second = process(folder, village="СНТ Кукуево", log=mute)
    assert calls == ["chunk-01.wav", "chunk-02.wav"], "разбор уже лежит рядом"
    assert second["fresh"] == 0
    assert second["visits"] == first["visits"]

    again = process(folder, village="СНТ Кукуево", force=True, log=mute)
    assert len(calls) == 4, "--force разбирает заново"
    assert again["fresh"] == 2


def test_без_манифеста_разбор_идёт_но_без_учёта_времени(tmp_path: Path) -> None:
    """Папку могли собрать руками или потерять session.json. Разбор должен
    пройти, но время дня выдумывать нельзя — оставляем отсчёт пайплайна."""
    folder = tmp_path / "ручная-папка"
    folder.mkdir()
    for name, payload in (("chunk-01", FIRST), ("chunk-02", SECOND)):
        (folder / (name + ".wav")).write_bytes(b"")
        (folder / (name + ".pipeline.json")).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    lines = []
    process(folder, village="СНТ Кукуево", log=lines.append)
    produced = panel(folder)

    assert produced["source"]["recording"]["timed"] is False
    assert any("учёта времени нет" in line for line in lines), \
        "про потерянное время человеку говорят вслух"
    shift = produced["shifts"][0]
    assert [v["started_at"] for v in shift["visits"]] == ["00:12", "00:40", "00:12"]
    assert len({v["visit_id"] for v in shift["visits"]}) == 3


def test_пустая_папка_и_пустой_разбор_объясняются_словами(tmp_path: Path) -> None:
    folder = tmp_path / "пусто"
    folder.mkdir()

    with pytest.raises(ShiftError) as error:
        process(folder, village="СНТ Кукуево", log=mute)
    assert "куска записи" in str(error.value)

    # Разбор без распознавания: реплики пустые, панели нечего показывать.
    silent = pipeline_output("shift-c01", [visit("shift-c01-a01", 60.0, text="")])
    silent["visits"][0]["turns"] = [
        {"idx": 0, "speaker": "manager", "text": "", "t_start": 60, "t_end": 64},
    ]
    (folder / "chunk-01.wav").write_bytes(b"")
    (folder / "chunk-01.pipeline.json").write_text(
        json.dumps(silent, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ShiftError) as error:
        process(folder, village="СНТ Кукуево", log=mute)
    assert "--no-asr" in str(error.value), "подсказка, а не трассировка"


def test_без_посёлка_не_собираем(shift_dir: Path) -> None:
    with pytest.raises(ShiftError) as error:
        process(shift_dir, village="", log=mute)

    assert "посёлок" in str(error.value)


def test_слежение_подхватывает_новый_кусок(tmp_path: Path, monkeypatch) -> None:
    """Прямой эфир: пока смена идёт, закрытый кусок уходит в разбор сам."""
    folder = tmp_path / "shift-2026-12-28-1030"
    folder.mkdir()
    half = dict(SESSION, chunks=[SESSION["chunks"][0]])
    (folder / "session.json").write_text(
        json.dumps(half, ensure_ascii=False), encoding="utf-8")
    for name, payload in (("chunk-01", FIRST), ("chunk-02", SECOND)):
        (folder / (name + ".wav")).write_bytes(b"")
        (folder / (name + ".pipeline.json")).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(process_shift, "analyse", lambda *a, **k: {})
    lines = []

    first = process_shift.watch(folder, "СНТ Кукуево", pause=0, rounds=1,
                                log=lines.append)
    assert first["visits"] == 2, "второй кусок ещё пишется и в манифесте не значится"

    (folder / "session.json").write_text(
        json.dumps(SESSION, ensure_ascii=False), encoding="utf-8")
    second = process_shift.watch(folder, "СНТ Кукуево", pause=0, rounds=1,
                                log=lines.append)
    assert second["visits"] == 3, "закрытый кусок подхвачен и файл переписан"


@pytest.mark.skipif(shutil.which("node") is None, reason="node не установлен")
def test_панель_принимает_склеенный_файл(shift_dir: Path) -> None:
    """Последняя проверка: файл читает тот же site/import.js, что и панель."""
    process(shift_dir, village="СНТ Кукуево", manager="Орлов", log=mute)
    path = shift_dir / "shift-import.json"

    script = (
        "const imports = require(%s);"
        "const fs = require('node:fs');"
        "const out = imports.parse(fs.readFileSync(%s, 'utf8'));"
        "console.log(JSON.stringify({ok: out.ok, errors: out.errors,"
        " visits: out.visits.length, kind: out.kind,"
        " ids: out.visits.map(v => v.visit_id),"
        " times: out.visits.map(v => v.started_at),"
        " date: out.visits[0].date_label}));"
    ) % (json.dumps(str(ROOT / "site" / "import.js")), json.dumps(str(path)))

    done = subprocess.run([shutil.which("node"), "-e", script],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)

    assert report["ok"] is True, report["errors"]
    assert report["kind"] == "asr"
    assert report["visits"] == 3
    assert report["times"] == ["10:42", "11:10", "11:44"]
    assert len(set(report["ids"])) == 3
    assert report["date"] == "28 декабря"


def test_команда_запускается_и_подсказывает_про_импорт(shift_dir: Path) -> None:
    # PYTHONIOENCODING — не прихоть теста: консоль Windows отдаёт вывод в
    # кодировке страницы, и без этого сравнивать русский текст не с чем.
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    done = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "process_shift.py"), str(shift_dir),
         "--village", "СНТ Кукуево", "--manager", "Орлов"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=ROOT, env=env)

    assert done.returncode == 0, done.stderr
    assert "Импорт разговоров" in done.stdout
    assert (shift_dir / "shift-import.json").exists()
