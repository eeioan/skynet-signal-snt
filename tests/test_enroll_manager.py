# -*- coding: utf-8 -*-
"""Слепок голоса менеджера должен отличать своего от чужого и мерить комнату.

Весь разбор смены висит на одном выборе: какой из кластеров — менеджер.
Ошиблись кластером — роли в репликах меняются местами, и агент оценивает
посетителя вместо сотрудника. Поэтому здесь проверяется не форма JSON, а то
ради чего он снимается: по слепку, снятому с одной записи, менеджер находится
в другой, где рядом звучит посторонний голос.

Второе дело слепка — порог тишины для записи смены. Зашитое число оказалось
ниже комнатного шума, запись считалась вечно говорящей, и нарезка по тишине
не срабатывала. Поэтому здесь же проверяется, что калибровка доезжает до
tools/record_shift.py теми же полями, которыми он её читает.

Микрофон не трогаем: голоса синтетические, две гласные с разным основным
тоном и разными формантами. Это не люди, но MFCC разводит их так же, как
разводил бы настоящих, а тест от этого перестаёт зависеть от железа.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

# Без звукового слоя проверять нечего: pip install -r requirements-audio.txt
pytest.importorskip("librosa")
pytest.importorskip("soundfile")

from audio.pipeline import (  # noqa: E402
    SR,
    cluster_voices,
    embed,
    load_voice,
    manager_from_voice,
    raw_embed,
    speech_regions,
)
from tools.enroll_manager import (  # noqa: E402
    MIN_SNR_DB,
    EnrollError,
    calibrate,
    calibration_warning,
    enroll,
    loud_regions,
    save,
    slugify,
    voice_print,
)
from tools.record_shift import (  # noqa: E402
    SILENCE_PEAK_MAX,
    SILENCE_PEAK_MIN,
    voice_threshold,
)

# Основной тон и три форманты на голос: менеджер — низкий, посетитель — выше.
MANAGER = (110.0, (620.0, 1180.0, 2500.0))
GUEST = (215.0, (400.0, 1900.0, 3100.0))

SEGMENT_S = 1.5
GAP_S = 1.0


def _voice(spec, seconds: float, rng) -> np.ndarray:
    """Гласный звук: пила из гармоник основного тона плюс усиленные форманты.
    Фазы случайные, иначе два куска одного голоса совпадут побитово и тест
    будет проверять равенство массивов, а не похожесть голосов."""
    f0, formants = spec
    t = np.arange(int(seconds * SR)) / SR
    wave = np.zeros_like(t)
    for k in range(1, 14):
        wave += np.sin(2 * np.pi * f0 * k * t + rng.random() * 6.28) / k
    for f in formants:
        wave += 0.8 * np.sin(2 * np.pi * f * t + rng.random() * 6.28)
    return wave * (0.25 / np.abs(wave).max())


def _room(seconds: float, rng) -> np.ndarray:
    """Пауза: не идеальный ноль, а тихий фон, как в вагончике."""
    return rng.normal(0, 0.0008, int(seconds * SR))


def _recording(order, rng, gap: float = GAP_S):
    """Запись из кусков речи, разделённых паузами, и разметка кто где."""
    parts = [_room(gap, rng)]
    marks = []
    for who in order:
        start = sum(len(p) for p in parts) / SR
        parts.append(_voice(MANAGER if who == "m" else GUEST, SEGMENT_S, rng))
        marks.append((who, start + SEGMENT_S / 2))
        parts.append(_room(gap, rng))
    return np.concatenate(parts).astype(np.float32), marks


def _true_labels(regions, marks) -> list[int]:
    """Кто говорит в каждом найденном куске — по разметке, а не по кластерам:
    так тест проверяет выбор по слепку, а не качество sklearn."""
    out = []
    for t0, t1 in regions:
        middle = (t0 + t1) / 2
        who = min(marks, key=lambda m: abs(m[1] - middle))[0]
        out.append(0 if who == "m" else 1)
    return out


@pytest.fixture(scope="module")
def sample() -> dict:
    """Образец перед сменой: менеджер один у микрофона."""
    signal, _ = _recording("mmmm", np.random.default_rng(99))
    return voice_print(signal)


@pytest.fixture(scope="module")
def shift():
    """Запись смены: менеджер и посетитель по очереди, по четыре куска."""
    signal, marks = _recording("mgmgmgmg", np.random.default_rng(7))
    regions = speech_regions(signal)
    return signal, regions, _true_labels(regions, marks)


def test_слепок_голоса_это_сорок_чисел_без_nan(sample: dict) -> None:
    assert sample["dim"] == 40, "20 MFCC mean + 20 std, как в audio/pipeline.py"
    assert len(sample["vector"]) == 40
    assert np.all(np.isfinite(sample["vector"]))
    assert sample["samplerate"] == SR
    assert sample["regions"] >= 3, "слепок по одной фразе запоминает фразу, не голос"
    assert sample["speech_s"] >= 5.0


def test_слепок_выбирает_кластер_своего_голоса(sample: dict, shift) -> None:
    signal, regions, labels = shift
    raw = raw_embed(signal, regions)

    best, scores = manager_from_voice(raw, labels, sample["vector"])

    assert best == 0, "выбран посетитель вместо менеджера"
    assert scores[0] < scores[1] / 10, (
        "расстояния до своего и чужого голоса одного порядка: "
        "слепок ничего не решает, выбор случаен")


def test_слепок_работает_и_поверх_настоящей_кластеризации(sample: dict, shift) -> None:
    """Кластеризация дробит один голос на несколько кластеров — это
    нормально. Важно, что выбранный по слепку кластер собран из кусков
    менеджера, а не склеен с посетителем."""
    signal, regions, labels = shift
    clusters = cluster_voices(embed(signal, regions))

    best, _ = manager_from_voice(raw_embed(signal, regions), clusters,
                                 sample["vector"])
    inside = {labels[i] for i, c in enumerate(clusters) if c == best}

    assert inside == {0}, "в кластере менеджера оказался чужой голос"


def test_слепок_читается_обратно_пайплайном(sample: dict, tmp_path) -> None:
    """Пишет enroll_manager, читает audio/pipeline. Разойдись имена полей —
    разбор молча пойдёт по эвристике, и заметить это будет нечем."""
    payload = dict(sample)
    payload.update({"name": "Орлов", "created_at": "2026-12-28T09:00:00",
                    "source": "microphone"})
    path = save(payload, tmp_path / "orlov.json")

    name, vector = load_voice(path)

    assert name == "Орлов"
    assert vector.shape == (40,)
    assert np.allclose(vector, sample["vector"])
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert set(on_disk) >= {"name", "created_at", "samplerate", "seconds",
                            "speech_s", "regions", "dim", "vector", "source"}


def test_образец_сплошной_речи_не_остаётся_без_слепка() -> None:
    """Главный случай ради которого всё писалось: менеджер говорит пятнадцать
    секунд почти без пауз. Детектор пайплайна в таком образце не находит
    ничего — он считает фоном тридцатый процентиль громкости, а тот попадает
    в саму речь. Слепок всё равно обязан сняться."""
    signal, _ = _recording("mmmmm", np.random.default_rng(5), gap=0.4)

    assert speech_regions(signal) == [], "образец и правда сплошной"
    assert len(loud_regions(signal)) >= 3

    payload = voice_print(signal)

    assert payload["dim"] == 40
    assert payload["speech_s"] >= 5.0


def test_тихий_образец_отвергается_с_объяснением() -> None:
    """Самая частая поломка на выезде: микрофон выключен в системе, а человек
    пятнадцать секунд честно говорит. Молча сохранить нули нельзя."""
    with pytest.raises(EnrollError) as silent:
        voice_print(np.zeros(SR * 5, dtype=np.float32))
    with pytest.raises(EnrollError) as empty:
        voice_print(np.zeros(100, dtype=np.float32))
    with pytest.raises(EnrollError) as noise:
        # Шум в микрофоне есть, речи нет: ровная громкость без всплесков.
        voice_print(np.random.default_rng(1).normal(0, 0.05, SR * 6))

    assert "микрофон" in str(silent.value).lower()
    assert "микрофон" in str(empty.value).lower()
    assert "речи" in str(noise.value)


def test_имя_файла_слепка_из_русского_имени() -> None:
    """Слепки копируют между машинами и кладут в репозиторий, поэтому имя
    файла — латиница: кириллица в путях под Windows переживает не всё."""
    assert slugify("Орлов") == "orlov"
    assert slugify("Орлов Пётр Ильич") == "orlov-petr-ilich"
    assert slugify("") == "manager"
    assert slugify("../../etc/passwd") == "etc-passwd", "путь не должен уехать"


def test_паспорт_слепка_помнит_источник(shift) -> None:
    signal, _, _ = shift

    payload = enroll(signal, SR, "Орлов", "проба.wav")

    assert payload["name"] == "Орлов"
    assert payload["source"] == "проба.wav"
    assert payload["created_at"].startswith("20")


# --------------------------------------------------------------------------- #
# Калибровка порога тишины
# --------------------------------------------------------------------------- #

def test_калибровка_доезжает_до_записи_смены(sample: dict, tmp_path) -> None:
    """Слепок пишет порог, record_shift его читает. Если поля разойдутся,
    запись молча вернётся к замеру комнаты, и на выезде этого не заметят."""
    payload = dict(sample)
    payload.update({"name": "Орлов", "created_at": "2026-12-28T09:00:00",
                    "source": "microphone"})
    path = save(payload, tmp_path / "orlov.json")

    threshold, source = voice_threshold(path)

    assert set(payload["calibration"]) == {"noise_peak", "speech_peak",
                                           "silence_peak", "snr_db",
                                           "noise_seconds"}
    assert threshold == pytest.approx(payload["calibration"]["silence_peak"])
    assert "Орлов" in source


def test_порог_тишины_зажат_границами(shift) -> None:
    """Порог ниже нижней границы сделает запись вечно говорящей, выше
    верхней — утопит в тишине обычную речь. Оба края проверяем на том, что
    бывает в жизни: немой вход и вагончик рядом с генератором."""
    signal, regions, _ = shift

    mute = calibrate(signal, regions, noise=np.zeros(SR * 3, dtype=np.float32))
    roaring = calibrate(signal, regions,
                        noise=np.full(SR * 3, 0.4, dtype=np.float32))

    assert mute["silence_peak"] == pytest.approx(SILENCE_PEAK_MIN)
    assert roaring["silence_peak"] == pytest.approx(SILENCE_PEAK_MAX)


def test_запас_между_речью_и_шумом_считается_в_децибелах(shift) -> None:
    signal, regions, _ = shift
    rng = np.random.default_rng(11)

    calibration = calibrate(signal, regions,
                            noise=rng.uniform(-0.01, 0.01, SR * 3))

    expected = 20 * np.log10(calibration["speech_peak"]
                             / calibration["noise_peak"])
    assert calibration["snr_db"] == pytest.approx(expected, abs=0.1)
    assert calibration["noise_seconds"] == pytest.approx(3.0, abs=0.1)
    assert calibration["snr_db"] > MIN_SNR_DB, "чистый синтетик, запас большой"
    assert calibration_warning(calibration) == ""


def test_громкий_фон_честно_назван_проблемой(shift) -> None:
    """Микрофон на другом конце вагончика: речь едва громче гула. Слепок
    всё равно сохраняем, но молчать об этом нельзя."""
    signal, regions, _ = shift
    rng = np.random.default_rng(12)

    calibration = calibrate(signal, regions, noise=rng.uniform(-0.1, 0.1, SR * 3))

    assert calibration["snr_db"] < MIN_SNR_DB
    assert "дБ" in calibration_warning(calibration)


def test_образец_без_пауз_признаётся_приблизительным() -> None:
    """В готовом wav тишины может не оказаться вовсе: тогда порог считается
    по обрывкам, и об этом надо сказать, а не выдать число за измеренное."""
    signal, _ = _recording("mmmmm", np.random.default_rng(5), gap=0.4)
    payload = voice_print(signal)

    calibration = dict(payload["calibration"], noise_seconds=0.4)

    assert "приблизительно" in calibration_warning(calibration)
    assert payload["calibration"]["silence_peak"] >= SILENCE_PEAK_MIN
