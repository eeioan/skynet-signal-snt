# -*- coding: utf-8 -*-
"""Кусок смены, в котором никто не говорил.

Обед, раннее утро, выключенный микрофон — в двенадцатичасовой смене такой
кусок будет обязательно. Раньше он ронял весь разбор: поиск менеджера искал
самый говорливый голос среди пустого списка и падал с max() arg is an empty
sequence, причём падала вся смена, а не один кусок.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

sf = pytest.importorskip("soundfile", reason="нужен soundfile")

from audio import pipeline                                      # noqa: E402


def write_wav(path: Path, data: np.ndarray, rate: int = pipeline.SR) -> Path:
    sf.write(str(path), data.astype(np.float32), rate, subtype="PCM_16")
    return path


def test_тишина_разбирается_в_пустой_отчёт_а_не_в_падение(tmp_path: Path) -> None:
    audio = write_wav(tmp_path / "chunk-01.wav", np.zeros(pipeline.SR * 5))
    out = tmp_path / "chunk-01.json"

    result = pipeline.run(str(audio), "shift-2026-12-28-1030-c01", str(out),
                          no_asr=True)

    assert result["visits"] == []
    assert result["stats"]["visits"] == 0
    assert "нет речи" in result["rejected"][0]["why"]
    assert json.loads(out.read_text(encoding="utf-8"))["shift_id"] \
        == "shift-2026-12-28-1030-c01", "отчёт всё равно записан на диск"


def test_ровный_шум_без_речи_тоже_не_роняет_разбор(tmp_path: Path) -> None:
    """Гул генератора — не речь, и отчёт по нему должен быть пустым, а не
    выдуманным разговором."""
    noise = np.random.default_rng(17).normal(0, 0.01, pipeline.SR * 5)
    audio = write_wav(tmp_path / "chunk-02.wav", noise)

    result = pipeline.run(str(audio), "shift-2026-12-28-1030-c02",
                          str(tmp_path / "chunk-02.json"), no_asr=True)

    assert result["visits"] == []
    assert result["rejected"], "причина обязана быть названа"


def test_запись_нулевой_длины_не_делит_на_ноль(tmp_path: Path) -> None:
    audio = write_wav(tmp_path / "chunk-03.wav", np.zeros(0))

    result = pipeline.run(str(audio), "shift-2026-12-28-1030-c03",
                          str(tmp_path / "chunk-03.json"), no_asr=True)

    assert result["visits"] == []


# --------------------------------------------------------------------------- #
# Выдумки распознавания
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    "Редактор субтитров А.Синецкая Корректор А.Егорова",
    "Субтитры сделал DimaTorzok",
    "Продолжение следует...",
    "Спасибо за просмотр!",
    "да да да да да да да",
])
def test_штампы_распознавания_не_попадают_в_разбор(text: str) -> None:
    """На шуме whisper дописывает титры из обучающей выборки. В разборе такая
    строка неотличима от реплики и уедет в заявку и в отчёт руководителю."""
    assert pipeline.is_hallucination(text) is True


@pytest.mark.parametrize("text", [
    "Здравствуйте, меня зовут Пётр, чем могу помочь?",
    "У нас на Вишнёвой улице интернета нет третий день",
    "Да",
    "Да, да, хорошо",
    "",
])
def test_настоящие_реплики_не_вычёркиваются(text: str) -> None:
    assert pipeline.is_hallucination(text) is False
