# -*- coding: utf-8 -*-
"""Запись с микрофона должна доезжать до панели.

Между микрофоном и панелью два шва: audio/pipeline.py режет запись на
разговоры по-своему, а панель читает skynet-signal/conversations. Если шов
разойдётся, человек узнает об этом на защите, когда файл не загрузится.
Поэтому здесь проверяется и перевод формата, и то, что получившийся файл
принимает тот самый разбор, которым пользуется панель.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.shift_from_audio import AudioShiftError, convert, guess_date, shift_time

ROOT = Path(__file__).resolve().parents[1]

PIPELINE_OUTPUT = {
    "shift_id": "shift-2026-12-28-1030",
    "source": "audio",
    "recording": {"file": "shift-2026-12-28-1030.wav", "duration_s": 5400.0},
    "visits": [
        {
            "visit_id": "shift-2026-12-28-1030-a01",
            "started_at": "00:12",
            "turns": [
                {"idx": 0, "speaker": "manager", "text": "Здравствуйте, SkyNet."},
                {"idx": 1, "speaker": "visitor", "text": "У нас интернета нет."},
                {"idx": 2, "speaker": "manager", "text": ""},
            ],
        },
        {
            "visit_id": "shift-2026-12-28-1030-a02",
            "started_at": "01:40",
            "turns": [
                {"idx": 0, "speaker": "менеджер", "text": "Как к вам обращаться?"},
                {"idx": 1, "speaker": "посетитель", "text": "Белов Сергей."},
            ],
        },
    ],
    "rejected": [{"why": "один голос: менеджер сам с собой или по телефону"}],
}


def test_перевод_в_формат_панели() -> None:
    result = convert(PIPELINE_OUTPUT, village="СНТ Кукуево", manager="Орлов")

    assert result["format"] == "skynet-signal/conversations"
    shift = result["shifts"][0]
    assert shift["village"] == "СНТ Кукуево"
    assert shift["manager"] == "Орлов"
    assert shift["date"] == "2026-12-28", "дата берётся из идентификатора смены"
    assert len(shift["visits"]) == 2


def test_роли_сводятся_к_двум_и_нумерация_реплик_сплошная() -> None:
    shift = convert(PIPELINE_OUTPUT, village="СНТ Кукуево")["shifts"][0]
    turns = shift["visits"][0]["turns"]

    assert [t["speaker"] for t in turns] == ["manager", "visitor"]
    assert [t["idx"] for t in turns] == [0, 1]
    assert [t["speaker"] for t in shift["visits"][1]["turns"]] == ["manager", "visitor"]


def test_нераспознанные_реплики_выбрасываются_но_их_можно_оставить() -> None:
    """Пустая реплика — это кусок, который ASR не разобрал. Агенту читать в
    ней нечего, но при отладке звука их полезно видеть."""
    without = convert(PIPELINE_OUTPUT, village="СНТ Кукуево")
    with_empty = convert(PIPELINE_OUTPUT, village="СНТ Кукуево", keep_empty=True)

    assert len(without["shifts"][0]["visits"][0]["turns"]) == 2
    assert len(with_empty["shifts"][0]["visits"][0]["turns"]) == 3


def test_время_визита_сдвигается_на_начало_записи() -> None:
    shift = convert(PIPELINE_OUTPUT, village="СНТ Кукуево", started_at="10:30")["shifts"][0]

    assert shift["visits"][0]["started_at"] == "10:42"
    assert shift["visits"][1]["started_at"] == "12:10"
    assert shift_time("01:40", "23:30") == "01:10", "через полночь не ломается"


def test_дата_по_умолчанию_не_выдумывается_из_воздуха() -> None:
    assert guess_date("duplino-2026-07-03-am") == "2026-07-03"
    assert guess_date("без-даты", fallback="2026-01-09") == "2026-01-09"


@pytest.mark.parametrize("payload, piece", [
    ({"shift_id": "x"}, "visits"),
    ({"shift_id": "x", "visits": [{"turns": [{"speaker": "manager", "text": ""}]}]},
     "Ни одного разговора"),
])
def test_негодный_вывод_отклоняется_с_понятным_текстом(payload: dict, piece: str) -> None:
    with pytest.raises(AudioShiftError) as error:
        convert(payload, village="СНТ Кукуево")

    assert piece in str(error.value)


def test_без_посёлка_не_собираем() -> None:
    with pytest.raises(AudioShiftError) as error:
        convert(PIPELINE_OUTPUT, village="")

    assert "посёлок" in str(error.value)


@pytest.mark.skipif(shutil.which("node") is None, reason="node не установлен")
def test_панель_принимает_получившийся_файл(tmp_path: Path) -> None:
    """Последняя проверка: файл читает тот же site/import.js, что и панель."""
    result = convert(PIPELINE_OUTPUT, village="СНТ Кукуево", manager="Орлов",
                     started_at="10:30")
    path = tmp_path / "import.json"
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")

    script = (
        "const imports = require(%s);"
        "const fs = require('node:fs');"
        "const out = imports.parse(fs.readFileSync(%s, 'utf8'));"
        "console.log(JSON.stringify({ok: out.ok, errors: out.errors,"
        " visits: out.visits.length, kind: out.kind,"
        " analyzed: out.visits[0].analyzed, date: out.visits[0].date_label,"
        " role: out.visits[0].turns[0].role}));"
    ) % (json.dumps(str(ROOT / "site" / "import.js")), json.dumps(str(path)))

    done = subprocess.run([shutil.which("node"), "-e", script],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)

    assert report["ok"] is True, report["errors"]
    assert report["kind"] == "asr"
    assert report["visits"] == 2
    assert report["analyzed"] is False, "разбора ещё нет, визиты ждут агента"
    assert report["date"] == "28 декабря"
    assert report["role"] == "Менеджер"


@pytest.mark.skipif(shutil.which("node") is None, reason="node не установлен")
def test_скрипт_запускается_как_команда(tmp_path: Path) -> None:
    source = tmp_path / "pipeline.json"
    source.write_text(json.dumps(PIPELINE_OUTPUT, ensure_ascii=False), encoding="utf-8")

    done = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "shift_from_audio.py"), str(source),
         "--village", "СНТ Кукуево", "--manager", "Орлов"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)

    assert done.returncode == 0, done.stderr
    produced = source.with_name("pipeline-import.json")
    assert produced.exists()
    assert json.loads(produced.read_text(encoding="utf-8"))["format"] == \
        "skynet-signal/conversations"
