# -*- coding: utf-8 -*-
"""Слепок голоса менеджера: пятнадцать секунд перед сменой.

Разделение голосов в audio/pipeline.py находит менеджера эвристикой «кого
слышно весь день». Она ломается в двух случаях, и оба бывают каждую неделю:
менеджер за смену сказал мало, а сосед зашёл на два часа поговорить за жизнь;
или в вагончике два сотрудника, и оба звучат везде. Слепок снимает вопрос:
кластер менеджера выбирается по расстоянию до заранее записанного образца.

Заодно слепок калибрует порог тишины: человек стоит у того же микрофона и в
той же комнате, что и всю смену, и сначала три секунды молчит. Измеренный шум
и уровень речи ложатся в поле calibration, откуда их читает
tools/record_shift.py, — зашитое число 0.02 на живом микрофоне оказывалось
ниже комнатного шума, и нарезка по тишине не срабатывала вовсе.

Образец — те же признаки, что считает пайплайн (20 MFCC mean + 20 std), но
усреднённые по всем кускам речи. Нормализовать их внутри записи нельзя:
нормированный вектор сравним только сам с собой, а слепок должен работать
на завтрашней записи с другого микрофона.

Запуск:
    python tools/enroll_manager.py --name Орлов
    python tools/enroll_manager.py --name Орлов --device 1 --seconds 20
    python tools/enroll_manager.py --from-wav audio/recordings/проба.wav --name Орлов
    python tools/enroll_manager.py --list

Слепок кладётся в config/voices/<slug>.json и дальше передаётся разбору:
    python -m audio.pipeline --audio ... --voice config/voices/<slug>.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from audio.pipeline import (                                      # noqa: E402
    HOP,
    MAX_GAP_IN_SPEECH,
    MIN_SPEECH,
    SR,
    frame_energy,
    raw_embed,
    speech_regions,
)
from tools.record_shift import (                                  # noqa: E402
    SILENCE_PEAK,
    MissingAudio,
    ask_device,
    device_name,
    pick_samplerate,
    room_threshold,
)

VOICES_DIR = ROOT / "config" / "voices"
SCRIPT = ROOT / "config" / "script.yaml"

# Меньше этого речи в образце — слепок получается шумным: усреднять почти
# нечего, и расстояние до чужого кластера оказывается того же порядка.
MIN_SPEECH_S = 5.0

# Фон в образце: самые тихие пять процентов. Пайплайновские тридцать здесь
# не годятся, почему — в loud_regions.
QUIET_PERCENTILE = 5
QUIET_SNR_DB = 8.0

# СЕКУНДЫ. Сколько молчать в микрофон перед фразами, чтобы замерить комнату.
# Трёх секунд хватает: порог считается по нижней десятой части замеров, а за
# три секунды блоков по 50 мс набирается шестьдесят.
CALIBRATION_S = 3.0
# СЕКУНДЫ. Блок, по которому берётся пик громкости. Ровно так порог
# применяется в record_shift: там с ним сравнивается пик блока с микрофона.
BLOCK_S = 0.05
# Ниже этого запаса между речью и шумом порог тишины ненадёжен: паузу между
# посетителями от гула генератора он уже не отличит.
MIN_SNR_DB = 15.0

# Если config/script.yaml не прочитался, менеджеру всё равно надо что-то
# проговорить: молчание в микрофон слепка не даёт.
FALLBACK_PHRASES = [
    "Здравствуйте! Меня зовут {manager}, я менеджер SkyNet.",
    "Проходите, присаживайтесь. Чем могу помочь?",
    "Сейчас найду вас в базе. Телефон, на который оформлен договор?",
]

# Транслит только для имени файла. Кириллица в путях местами переживает
# Windows плохо, а слепок потом руками копируют между машинами.
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


class EnrollError(RuntimeError):
    """Образец не годится: речи в нём нет или её слишком мало для вектора."""


def _import_reader():
    """soundfile и librosa нужны обеим веткам: и записи, и готовому wav."""
    try:
        import librosa
        import soundfile
    except Exception as error:                                  # noqa: BLE001
        raise MissingAudio(
            "Нет библиотек разбора звука. Установите их:\n"
            "    python -m pip install soundfile librosa\n"
            "Подробность: %s" % error
        ) from error
    return soundfile, librosa


# --------------------------------------------------------------------------- #
# Имя файла и подсказки менеджеру
# --------------------------------------------------------------------------- #

def slugify(name: str) -> str:
    """Безопасное имя файла из имени менеджера."""
    out = []
    for char in str(name).strip().lower():
        if char in TRANSLIT:
            out.append(TRANSLIT[char])
        elif char.isalnum() and char.isascii():
            out.append(char)
        else:
            out.append("-")
    slug = "".join(out).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug[:40] or "manager"


def phrases_for(name: str) -> list[str]:
    """Что проговорить в микрофон. Берём реплики этапа приветствия из скрипта:
    слепок снимается на тех же словах, которыми менеджер начинает приём, и
    значит, на той же интонации, а не на чтении случайного текста."""
    found: list[str] = []
    try:
        import yaml
        script = yaml.safe_load(SCRIPT.read_text(encoding="utf-8"))
        for stage in script.get("stages", []):
            if stage.get("id") == "greeting":
                found = [str(p) for p in stage.get("phrases", [])][:3]
                break
    except Exception:                                           # noqa: BLE001
        found = []
    if len(found) < 2:
        found = FALLBACK_PHRASES
    return [p.replace("{manager}", name or "менеджер") for p in found]


# --------------------------------------------------------------------------- #
# Сам слепок
# --------------------------------------------------------------------------- #

def loud_regions(x) -> list[tuple[float, float]]:
    """Куски речи в образце, где речь занимает почти всё время.

    speech_regions берёт уровень фона как тридцатый процентиль громкости. Для
    смены это верно: разговоров там два процента, и тридцатый процентиль —
    честный гул генератора. В образце наоборот: человек говорит пятнадцать
    секунд почти без пауз, тридцатый процентиль попадает в саму речь, порог
    оказывается выше неё, и не находится ничего. Проверено на пробной записи:
    фон -62 дБ, речь -22 дБ, тридцатый процентиль -23 дБ.

    Поэтому здесь фон берётся по самым тихим пяти процентам, а превышение
    требуется меньшее: образец пишется вплотную к микрофону, и отличать надо
    речь от паузы, а не речь от дождя по крыше.
    """
    db = frame_energy(x)
    floor = float(np.percentile(db, QUIET_PERCENTILE))
    on = floor + QUIET_SNR_DB
    off = floor + QUIET_SNR_DB * 0.6

    regions, active, start = [], False, 0
    for i, value in enumerate(db):
        if not active and value > on:
            active, start = True, i
        elif active and value < off:
            active = False
            regions.append((start * HOP, i * HOP))
    if active:
        regions.append((start * HOP, len(db) * HOP))

    merged: list[list[float]] = []
    for t0, t1 in regions:
        if merged and t0 - merged[-1][1] < MAX_GAP_IN_SPEECH:
            merged[-1][1] = t1
        else:
            merged.append([t0, t1])
    return [(round(a, 2), round(b, 2)) for a, b in merged if b - a >= MIN_SPEECH]


def block_peaks(x, block_s: float = BLOCK_S) -> list[float]:
    """Пики громкости по блокам.

    Порог тишины в record_shift сравнивается с пиком блока, пришедшего с
    микрофона, а не со средней громкостью. Меряем тем же самым, иначе
    откалиброванное число будет описывать другую величину.
    """
    x = np.asarray(x, dtype=np.float32)
    size = max(1, int(block_s * SR))
    if len(x) < size:
        return [float(np.abs(x).max())] if len(x) else []
    count = len(x) // size
    blocks = x[:count * size].reshape(count, size)
    return [float(v) for v in np.abs(blocks).max(axis=1)]


def noise_floor(peaks) -> float:
    """Пол шума: нижняя десятая часть замеров.

    Не среднее: среднее тянут вверх случайные стуки по столу и шаги за
    стеной. Правило то же, что в record_shift.room_threshold, — иначе порог
    из слепка и порог, измеренный самой записью, разойдутся.
    """
    if not peaks:
        return 0.0
    ordered = sorted(peaks)
    return float(ordered[max(0, int(len(ordered) * 0.1) - 1)])


def calibrate(x, regions, noise=None) -> dict:
    """Порог тишины по тому же микрофону и той же комнате.

    Зашитое число 0.02 на живом микрофоне оказалось ниже комнатного шума:
    запись считалась вечно говорящей, и нарезка по тишине не срабатывала.
    Снятие слепка — момент, когда калибровать проще всего: человек уже стоит
    у микрофона, сначала молчит, потом говорит.

    noise — отдельная запись тишины (ветка с микрофоном). Если её нет
    (ветка --from-wav), тишина берётся из участков вне найденной речи.
    """
    peaks = block_peaks(x)
    loud, quiet = [], []
    for i, peak in enumerate(peaks):
        middle = (i + 0.5) * BLOCK_S
        inside = any(t0 <= middle <= t1 for t0, t1 in regions)
        (loud if inside else quiet).append(peak)

    if noise is not None and len(noise):
        quiet = block_peaks(noise)
    noise_seconds = len(quiet) * BLOCK_S
    noise_peak = noise_floor(quiet)
    speech_peak = float(np.percentile(loud, 90)) if loud else 0.0
    # Порог считает потребитель: берём его же функцию, чтобы число совпадало
    # с тем, которое record_shift получил бы, померив комнату сам.
    silence_peak = room_threshold(quiet) if quiet else SILENCE_PEAK
    snr = 20 * np.log10(speech_peak / max(noise_peak, 1e-6)) if speech_peak else 0.0
    return {
        "noise_peak": round(noise_peak, 6),
        "speech_peak": round(speech_peak, 6),
        "silence_peak": round(float(silence_peak), 6),
        "snr_db": round(float(snr), 1),
        "noise_seconds": round(noise_seconds, 2),
    }


def calibration_warning(calibration: dict) -> str:
    """Текст про плохой замер — пустой, если замер нормальный."""
    if not calibration:
        return ""
    if calibration.get("noise_seconds", 0.0) < 1.0:
        return ("Тишину замерить почти не на чем (%.1f с): в образце нет пауз. "
                "Порог тишины взят приблизительно." % calibration["noise_seconds"])
    if calibration.get("snr_db", 0.0) < MIN_SNR_DB:
        return ("Запас между речью и шумом всего %.0f дБ (нужно от %.0f). "
                "Микрофон далеко или фон слишком громкий: пересядьте ближе "
                "или заглушите источник шума. Слепок и порог тишины будут "
                "неточными." % (calibration["snr_db"], MIN_SNR_DB))
    return ""


def to_mono_16k(x, sr: int):
    """Пайплайн работает только с моно 16 кГц, слепок обязан быть в том же
    виде — иначе MFCC считаются по другой сетке частот и векторы несравнимы."""
    x = np.asarray(x, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1).astype(np.float32)
    if sr != SR:
        _, librosa = _import_reader()
        x = librosa.resample(x, orig_sr=sr, target_sr=SR)
    return x


def voice_print(x, sr: int = SR, noise=None) -> dict:
    """Слепок из массива: признаки голоса плюс калибровка порога тишины.

    Отдельной функцией, чтобы её можно было проверить на синтетическом
    сигнале, не трогая микрофон (см. tests/test_enroll_manager.py).
    """
    mono = to_mono_16k(x, sr)
    seconds = len(mono) / SR
    if seconds < 0.5:
        raise EnrollError(
            "Образец пустой (%.2f с). Проверьте, что микрофон пишет." % seconds)
    if float(np.abs(mono).max()) < SILENCE_PEAK:
        raise EnrollError(
            "В образце тишина: громче %.3f сигнал не поднимается. Похоже, "
            "микрофон выключен в системе или выбран не тот вход." % SILENCE_PEAK)
    # Сначала пробуем ровно тот же детектор, которым потом пойдёт разбор.
    # Если он промолчал (а на сплошной речи он молчит), считаем по-своему.
    regions = speech_regions(mono)
    if sum(b - a for a, b in regions) < 1.0:
        regions = loud_regions(mono)
    speech_s = sum(b - a for a, b in regions)
    if not regions or speech_s < 1.0:
        raise EnrollError(
            "В образце не слышно речи: громкость не поднимается над фоном. "
            "Проверьте, что выбран нужный микрофон и он не отключён в системе.")
    vectors = raw_embed(mono, regions)
    vector = np.mean(vectors, axis=0)
    if not np.all(np.isfinite(vector)):
        raise EnrollError("В признаках голоса получились NaN: образец испорчен.")
    return {
        "samplerate": SR,
        # Порог тишины для записи смены: record_shift читает его отсюда.
        "calibration": calibrate(mono, regions,
                                 to_mono_16k(noise, sr) if noise is not None
                                 else None),
        "seconds": round(seconds, 2),
        "speech_s": round(speech_s, 2),
        # Сколько кусков речи нашлось: по одному куску слепок снимать нельзя,
        # он запомнит одну фразу, а не голос.
        "regions": len(regions),
        "dim": int(len(vector)),
        "vector": [float(v) for v in vector],
    }


def enroll(x, sr: int, name: str, source: str, noise=None) -> dict:
    """Слепок плюс паспорт: кто, когда и из чего снят."""
    payload = voice_print(x, sr, noise)
    payload.update({
        "name": name,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "source": source,
    })
    return payload


def save(payload: dict, out: Path | None = None) -> Path:
    path = Path(out) if out else VOICES_DIR / (slugify(payload["name"]) + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def from_wav(path: Path, name: str) -> dict:
    """Слепок из готового файла: подходит, когда менеджер уже записал пробу
    на телефон или когда образец вырезан из прошлой смены."""
    sf, _ = _import_reader()
    data, sr = sf.read(str(path), always_2d=True)
    return enroll(data, int(sr), name, Path(path).name)


# --------------------------------------------------------------------------- #
# Запись с микрофона
# --------------------------------------------------------------------------- #

def record_seconds(sd, device: int | None, rate: int, seconds: float):
    """Пишет кусок целиком в память: пятнадцать секунд моно — это полтора
    мегабайта, ради них городить файл и нарезку незачем."""
    buffer = sd.rec(int(seconds * rate), samplerate=rate, channels=1,
                    dtype="float32", device=device)
    started = time.time()
    while True:
        done = min(seconds, time.time() - started)
        print("\r  %4.1f / %.0f с" % (done, seconds), end="", flush=True)
        if done >= seconds:
            break
        time.sleep(0.2)
    sd.wait()
    print("\r  записано %.0f с%s" % (seconds, " " * 12))
    return buffer[:, 0].copy()


def record_sample(sd, device: int | None, seconds: float, name: str):
    """Два куска подряд: сначала тишина комнаты, потом голос.

    Порядок именно такой, потому что комнату надо мерить до того, как человек
    заговорил, а просить его замолчать после фраз — лишний шаг, который на
    выезде пропустят.
    """
    rate = pick_samplerate(sd, device, 1)
    print("\nУстройство: %s, %d Гц" % (device_name(sd, device), rate))

    print("\nМолчите %.0f секунды — замеряю шум комнаты." % CALIBRATION_S)
    noise = record_seconds(sd, device, rate, CALIBRATION_S)

    print("\nТеперь проговорите в микрофон, обычным голосом:")
    for phrase in phrases_for(name):
        print("  - %s" % phrase)
    print("Говорите ровно, как на приёме, не в упор к микрофону.")
    for left in (3, 2, 1):
        print("  %d..." % left, flush=True)
        time.sleep(1.0)
    print("  пишу\n")
    signal = record_seconds(sd, device, rate, seconds)
    return signal, noise, rate


# --------------------------------------------------------------------------- #
# Команды
# --------------------------------------------------------------------------- #

def list_voices() -> int:
    """Показывает, у кого слепок уже снят: перед сменой это единственное, что
    надо проверить, а искать файлы глазами в папке неудобно."""
    files = sorted(VOICES_DIR.glob("*.json"))
    if not files:
        print("Слепков пока нет. Папка: %s" % VOICES_DIR)
        print("Снять: python tools/enroll_manager.py --name Орлов")
        return 0
    print("Слепки голосов (%s):" % VOICES_DIR)
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as error:                              # noqa: BLE001
            print("  %-28s  не читается: %s" % (path.name, error))
            continue
        print("  %-28s  %-18s  речи %.1f с, %d чисел, %s" % (
            path.name, payload.get("name", "?"), payload.get("speech_s", 0.0),
            payload.get("dim", 0), payload.get("created_at", "")[:16]))
    return 0


def report(payload: dict, path: Path) -> None:
    short = payload["speech_s"] < MIN_SPEECH_S
    print("\nСлепок: %s" % path)
    print("Имя %s, вектор из %d чисел, речи %.1f с, отрезков %d" % (
        payload["name"], payload["dim"], payload["speech_s"], payload["regions"]))
    calibration = payload.get("calibration") or {}
    if calibration:
        print("Порог тишины %.4f (шум комнаты %.4f, речь %.3f, запас %.0f дБ)" % (
            calibration["silence_peak"], calibration["noise_peak"],
            calibration["speech_peak"], calibration["snr_db"]))
    trouble = calibration_warning(calibration)
    if trouble:
        print("\n" + trouble)
    if short:
        print("\nОбразец короткий: речи меньше %.0f с. Слепок сохранён, но "
              "расстояние до чужого голоса" % MIN_SPEECH_S)
        print("будет того же порядка, что до своего, и разбор может ошибиться.")
        print("Лучше повторить и говорить без пауз: "
              "python tools/enroll_manager.py --name \"%s\" --seconds 25"
              % payload["name"])
    try:
        shown = path.relative_to(ROOT).as_posix()
    except ValueError:
        shown = str(path)
    print("\nДальше разбор смены идёт так:")
    print("    python -m audio.pipeline --audio <запись.wav> \\")
    print("        --shift-id <смена> --out out/<смена>.json --voice %s" % shown)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="", help="имя менеджера")
    parser.add_argument("--device", type=int, default=None, help="номер микрофона")
    parser.add_argument("--seconds", type=float, default=15.0,
                       help="длина образца в секундах")
    parser.add_argument("--out", default=None, help="куда положить слепок")
    parser.add_argument("--list", action="store_true", help="показать слепки")
    parser.add_argument("--from-wav", default=None,
                       help="снять слепок из готового файла, без микрофона")
    args = parser.parse_args()

    if args.list:
        return list_voices()

    if not args.name:
        print("Не указано имя: python tools/enroll_manager.py --name Орлов")
        return 1

    try:
        if args.from_wav:
            source = Path(args.from_wav)
            if not source.exists():
                print("Файла нет: %s" % source)
                return 1
            payload = from_wav(source, args.name)
        else:
            # sounddevice нужен только здесь, поэтому и спрашивается здесь:
            # ветка --from-wav обязана работать на машине без микрофона.
            try:
                import sounddevice as sd
            except Exception as error:                          # noqa: BLE001
                raise MissingAudio(
                    "Нет библиотеки записи. Установите её:\n"
                    "    python -m pip install sounddevice\n"
                    "Либо снимите слепок из готового файла: --from-wav <файл>\n"
                    "Подробность: %s" % error) from error
            _import_reader()
            if args.seconds < 3:
                print("Меньше трёх секунд записывать нечего.")
                return 1
            device = args.device if args.device is not None else ask_device(sd)
            signal, noise, rate = record_sample(sd, device, args.seconds,
                                                args.name)
            payload = enroll(signal, rate, args.name, "microphone", noise)
    except MissingAudio as error:
        print(error)
        return 2
    except EnrollError as error:
        print("\nСлепок не снят: %s" % error)
        return 1
    except Exception as error:                                  # noqa: BLE001
        print("\nНе получилось: %s" % error)
        return 1

    report(payload, save(payload, Path(args.out) if args.out else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
