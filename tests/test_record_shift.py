# -*- coding: utf-8 -*-
"""Правила нарезки смены и учёта времени.

Эти вещи проверяются без микрофона нарочно: ошибка здесь стоит целой смены, а
поймать её на живой записи можно только через два часа ожидания. Поэтому
запись подменяется заглушкой, а проверяется то, из-за чего смена теряется —
когда режется кусок, что остаётся в манифесте после аварии и каким получается
порог тишины.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.record_shift import (
    SILENCE_PEAK,
    combine_threshold,
    SILENCE_PEAK_MAX,
    SILENCE_PEAK_MIN,
    ShiftRecorder,
    hms,
    level_bar,
    room_threshold,
    smooth_level,
    voice_threshold,
)


class FakeFile:
    """Вместо WAV: считает кадры и помнит, закрыт ли файл."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.frames = 0
        self.closed = False
        self.path.write_bytes(b"")

    def write(self, block) -> None:
        self.frames += len(block)

    def close(self) -> None:
        self.closed = True


class FakeSound:
    """Подмена soundfile: нужен только SoundFile."""

    def __init__(self) -> None:
        self.files: list[FakeFile] = []

    def SoundFile(self, path, mode, samplerate, channels, subtype):  # noqa: N802
        handle = FakeFile(path)
        self.files.append(handle)
        return handle


def make_recorder(tmp_path: Path, **kwargs) -> ShiftRecorder:
    return ShiftRecorder(FakeSound(), tmp_path / "shift-2026-12-28-1030",
                         rate=16000, channels=1,
                         chunk_minutes=kwargs.pop("chunk_minutes", 60),
                         device="Тестовый вход", manager="Орлов",
                         village="СНТ Кукуево", **kwargs)


def test_кусок_не_режется_раньше_срока(tmp_path: Path) -> None:
    rec = make_recorder(tmp_path, chunk_minutes=60, silence_minutes=5)

    assert rec.due(elapsed=59 * 60, quiet=30 * 60) is False, "срок ещё не вышел"
    assert rec.due(elapsed=61 * 60, quiet=4 * 60) is False, "тишины мало"
    assert rec.due(elapsed=61 * 60, quiet=5 * 60) is True


def test_без_тишины_кусок_дорезается_силой(tmp_path: Path) -> None:
    """Иначе в людный день кусок растёт до конца смены и разбор ждёт вечер."""
    rec = make_recorder(tmp_path, chunk_minutes=60, silence_minutes=5)

    assert rec.due(elapsed=70 * 60, quiet=0) is False
    assert rec.due(elapsed=75 * 60, quiet=0) is True


def test_нарезку_можно_выключить(tmp_path: Path) -> None:
    rec = make_recorder(tmp_path, chunk_minutes=0)

    assert rec.due(elapsed=12 * 3600, quiet=3600) is False


def test_время_куска_считается_от_начала_смены(tmp_path: Path) -> None:
    """offset_s второго куска — это длина первого, иначе разговоры встанут на
    часах не на своё место."""
    rec = make_recorder(tmp_path, chunk_minutes=1, silence_minutes=0.01)
    block = [0.0] * 16000                       # ровно секунда

    for _ in range(70):
        rec.write(block, speech=False)
    rec.rotate()
    for _ in range(30):
        rec.write(block, speech=True)
    meta = rec.finish()

    assert [c["offset_s"] for c in meta["chunks"]] == [0.0, 70.0]
    assert "open_chunk" not in meta, "смена закрыта, незакрытых кусков нет"
    assert [c["duration_s"] for c in meta["chunks"]] == [70.0, 30.0]
    assert meta["chunks"][0]["speech_s"] == 0.0
    assert meta["chunks"][1]["speech_s"] == 30.0
    assert meta["duration_s"] == 100.0


def test_после_реза_манифест_сразу_знает_про_новый_кусок(tmp_path: Path) -> None:
    """Между резами проходит час; если манифест узнаёт о новом куске только на
    следующем резе, аварийное закрытие окна стирает этот час из учёта."""
    rec = make_recorder(tmp_path, chunk_minutes=1, silence_minutes=0.01)
    rec.write([0.0] * 16000 * 70, speech=True)
    rec.rotate()
    rec.write([0.0] * 16000 * 12, speech=True)

    meta = json.loads((rec.dir / "session.json").read_text(encoding="utf-8"))
    assert len(meta["chunks"]) == 1
    assert meta["open_chunk"]["file"] == "chunk-02.wav"
    assert meta["open_chunk"]["offset_s"] == 70.0


def test_манифест_описывает_и_незакрытый_кусок(tmp_path: Path) -> None:
    """Самая вероятная авария — закрытое окно консоли на первом часе. Тогда
    кусок остался незакрытым, и единственный след о нём — open_chunk."""
    rec = make_recorder(tmp_path, chunk_minutes=60)
    rec.write([0.0] * 16000 * 42, speech=True)
    rec.save()

    meta = json.loads((rec.dir / "session.json").read_text(encoding="utf-8"))
    assert meta["chunks"] == [], "ни один кусок ещё не закрыт"
    assert meta["open_chunk"]["file"] == "chunk-01.wav"
    assert meta["open_chunk"]["duration_s"] == 42.0
    assert meta["open_chunk"]["offset_s"] == 0.0
    assert meta["manager"] == "Орлов" and meta["village"] == "СНТ Кукуево"

    rec.finish()
    meta = json.loads((rec.dir / "session.json").read_text(encoding="utf-8"))
    assert "open_chunk" not in meta, "кусок закрыт — он теперь в chunks"
    assert meta["chunks"][0]["duration_s"] == 42.0


def test_манифест_переписывается_по_ходу_а_не_только_на_резе(tmp_path: Path) -> None:
    rec = make_recorder(tmp_path, chunk_minutes=60)
    manifest = rec.dir / "session.json"

    assert manifest.exists(), "манифест заводится сразу вместе с папкой смены"

    rec.write([0.0] * 16000 * 5, speech=True)
    before = manifest.read_text(encoding="utf-8")
    rec.save_often(elapsed=10)
    assert manifest.read_text(encoding="utf-8") == before, \
        "раз в полминуты, а не на каждый блок"

    rec.save_often(elapsed=31)
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    assert meta["open_chunk"]["duration_s"] == 5.0


# --------------------------------------------------------------------------- #
# Порог тишины
# --------------------------------------------------------------------------- #

def test_порог_считается_по_полу_шума_а_не_по_среднему() -> None:
    """Среднее тянут вверх редкие стуки и речь; пол шума — это нижняя часть
    замеров, то есть комната, когда у окна никого нет."""
    quiet_room = [0.004] * 90 + [0.4] * 10

    assert room_threshold(quiet_room) == pytest.approx(0.01, abs=1e-6)


def test_порог_зажимается_границами() -> None:
    assert room_threshold([0.0] * 100) == SILENCE_PEAK_MIN
    assert room_threshold([0.3] * 100) == SILENCE_PEAK_MAX


def test_без_замеров_берётся_запасное_значение() -> None:
    assert room_threshold([]) == SILENCE_PEAK


def test_порог_из_слепка_голоса(tmp_path: Path) -> None:
    path = tmp_path / "orlov.json"
    path.write_text(json.dumps({
        "name": "Орлов",
        "vector": [0.0] * 40,
        "calibration": {"noise_peak": 0.008, "silence_peak": 0.02, "snr_db": 28.0},
    }, ensure_ascii=False), encoding="utf-8")

    value, source = voice_threshold(path)

    assert value == pytest.approx(0.02)
    assert "Орлов" in source


def test_в_слепке_без_готового_порога_он_считается_от_шума(tmp_path: Path) -> None:
    path = tmp_path / "orlov.json"
    path.write_text(json.dumps({"name": "Орлов", "vector": [0.0] * 40,
                                "calibration": {"noise_peak": 0.01}}),
                    encoding="utf-8")

    value, _ = voice_threshold(path)

    assert value == pytest.approx(0.025)


@pytest.mark.parametrize("payload", [
    {"name": "Орлов", "vector": [0.0] * 40},
    {"name": "Орлов", "vector": [0.0] * 40, "calibration": {}},
])
def test_слепок_без_калибровки_не_выдаёт_порог(tmp_path: Path, payload: dict) -> None:
    """Старый слепок не должен молча превращаться в выдуманный порог: запись
    тогда честно меряет комнату сама."""
    path = tmp_path / "orlov.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    value, source = voice_threshold(path)

    assert value is None
    assert "калибровки" in source


def test_порог_поднимается_если_комната_громче_калибровки() -> None:
    """Слепок снимают в тишине, а смена идёт при генераторе. Если оставить
    порог из слепка, тишины не случится никогда и нарезка выродится."""
    value, why = combine_threshold(0.006, 0.045)

    assert value == 0.045
    assert "комнате" in why


def test_тихую_комнату_порог_из_слепка_переживает() -> None:
    value, why = combine_threshold(0.03, 0.008)

    assert value == 0.03
    assert "слепка" in why


def test_без_слепка_берётся_замер_комнаты() -> None:
    value, why = combine_threshold(None, 0.012)

    assert value == 0.012
    assert "комнате" in why


def test_испорченный_слепок_не_роняет_запись(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{не json", encoding="utf-8")

    value, source = voice_threshold(path)

    assert value is None
    assert "не прочитан" in source


# --------------------------------------------------------------------------- #
# Мелочи, которые видит человек
# --------------------------------------------------------------------------- #

def test_одиночный_щелчок_не_считается_речью() -> None:
    """Пик от стука по столу выше любого порога, и по одному блоку он сбросил
    бы счётчик тишины. По медиане полусекунды — нет."""
    assert smooth_level([0.004] * 40 + [0.9]) == pytest.approx(0.004)


def test_речь_держит_уровень_а_не_даёт_один_пик() -> None:
    assert smooth_level([0.2, 0.35, 0.18, 0.4, 0.25]) == pytest.approx(0.25)


def test_пустое_окно_считается_тишиной() -> None:
    assert smooth_level([]) == 0.0


def test_время_печатается_часами_а_не_секундами() -> None:
    assert hms(0) == "0:00:00"
    assert hms(61) == "0:01:01"
    assert hms(3 * 3600 + 25 * 60 + 9) == "3:25:09"


def test_индикатор_уровня_не_вылезает_за_шкалу() -> None:
    assert level_bar(0.0, 10) == "[..........]"
    assert level_bar(1.0, 10) == "[##########]"
    assert level_bar(5.0, 10) == "[##########]", "перегрузка не ломает строку"
