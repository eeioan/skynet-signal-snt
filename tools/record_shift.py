# -*- coding: utf-8 -*-
"""Запись смены мобильного офиса с микрофона.

Это та самая ветка «вагончик пишет микрофон весь день», про которую написано
в окне импорта панели. Здесь только запись: нарезку на разговоры и
распознавание делает audio/pipeline.py, а превратить его вывод в файл для
панели умеет tools/shift_from_audio.py.

Запуск:
    python tools/record_shift.py --list          показать устройства
    python tools/record_shift.py                 спросить устройство и писать
    python tools/record_shift.py --device 1      писать сразу с устройства 1

Остановка — Ctrl+C: тогда WAV закрывается правильно. Файл пишется на диск по
ходу записи, поэтому даже после аварийного закрытия окна звук в нём остаётся —
но заголовок WAV не дописан, и часть плееров такой файл не откроет. Разбору это
не мешает (soundfile читает), а привести файл в порядок можно так:

    python tools/record_shift.py --repair audio/recordings/shift-....wav
"""

from __future__ import annotations

import argparse
import datetime
import queue
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "audio" / "recordings"

# Шестнадцать килогерц — то, с чем работает faster-whisper, и ровно та частота,
# к которой audio/pipeline.py всё равно приводит запись.
TARGET_SR = 16000


class MissingAudio(RuntimeError):
    """Звуковые зависимости не установлены."""


def _import_audio():
    try:
        import sounddevice
        import soundfile
    except Exception as error:                                  # noqa: BLE001
        raise MissingAudio(
            "Нет библиотек записи. Установите их:\n"
            "    python -m pip install sounddevice soundfile\n"
            "Подробность: %s" % error
        ) from error
    return sounddevice, soundfile


def input_devices(sd) -> list[tuple[int, dict]]:
    """Входы, у которых есть хотя бы один канал."""
    return [(i, d) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0]


def describe(sd, index: int, device: dict) -> str:
    api = sd.query_hostapis(device["hostapi"])["name"]
    return "%2d  %-42s  %-12s  %d кан., %.0f Гц" % (
        index, device["name"][:42], api[:12],
        device["max_input_channels"], device["default_samplerate"])


def print_devices(sd) -> None:
    devices = input_devices(sd)
    if not devices:
        print("Микрофонов не видно. Проверьте, что устройство включено в системе.")
        return
    try:
        default = sd.default.device[0]
    except Exception:                                           # noqa: BLE001
        default = None
    print("Микрофоны:")
    for index, device in devices:
        mark = " <- по умолчанию" if index == default else ""
        print("  " + describe(sd, index, device) + mark)


def ask_device(sd) -> int | None:
    """Спрашивает номер устройства. Пустой ввод — системный по умолчанию."""
    print_devices(sd)
    try:
        answer = input("\nНомер устройства (Enter — по умолчанию): ").strip()
    except EOFError:
        return None
    if not answer:
        return None
    try:
        index = int(answer)
    except ValueError:
        print("Это не номер. Беру устройство по умолчанию.")
        return None
    if index not in {i for i, _ in input_devices(sd)}:
        print("Устройства %d среди входов нет. Беру устройство по умолчанию." % index)
        return None
    return index


def open_stream(sd, device: int | None, channels: int):
    """Пробует писать сразу в 16 кГц; если драйвер против — берём его частоту.
    Пайплайн всё равно пересчитает, а терять запись из-за частоты глупо."""
    for rate in (TARGET_SR, None):
        try:
            if rate is None:
                rate = int(sd.query_devices(
                    device if device is not None else sd.default.device[0]
                )["default_samplerate"])
            sd.check_input_settings(device=device, channels=channels, samplerate=rate)
            return rate
        except Exception:                                       # noqa: BLE001
            continue
    raise RuntimeError("Устройство не отдаёт звук ни на 16 кГц, ни на своей частоте.")


def level_bar(peak: float, width: int = 20) -> str:
    filled = min(width, int(peak * width))
    return "[" + "#" * filled + "." * (width - filled) + "]"


def record(device: int | None, out_path: Path, channels: int = 1) -> Path:
    sd, sf = _import_audio()
    rate = open_stream(sd, device, channels)
    name = sd.query_devices(device if device is not None else sd.default.device[0])["name"]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    blocks: queue.Queue = queue.Queue()

    def callback(indata, frames, time_info, status):            # noqa: ARG001
        if status:
            print("\nзвук: %s" % status, file=sys.stderr)
        blocks.put(indata.copy())

    print("\nПишу с устройства: %s" % name)
    print("Частота %d Гц, каналов %d" % (rate, channels))
    print("Файл: %s" % out_path)
    print("Остановить — Ctrl+C\n")

    started = datetime.datetime.now()
    quiet_seconds = 0.0
    warned = False
    drawn_at = 0.0
    peak_window = 0.0

    with sf.SoundFile(out_path, mode="w", samplerate=rate,
                      channels=channels, subtype="PCM_16") as handle:
        with sd.InputStream(samplerate=rate, device=device, channels=channels,
                            dtype="float32", callback=callback, blocksize=0):
            try:
                while True:
                    block = blocks.get()
                    handle.write(block)
                    peak = float(abs(block).max()) if block.size else 0.0
                    peak_window = max(peak_window, peak)
                    seconds = (datetime.datetime.now() - started).total_seconds()
                    # Немой микрофон на защите — обычное дело, поэтому про
                    # тишину говорим вслух, а не оставляем ровную полоску.
                    quiet_seconds = quiet_seconds + len(block) / rate if peak < 0.005 else 0.0
                    # Блоки приходят каждые десять миллисекунд; перерисовывать
                    # строку так же часто — залить консоль мусором.
                    if seconds - drawn_at < 0.1:
                        continue
                    drawn_at = seconds
                    note = ""
                    if quiet_seconds > 10:
                        note = "  тишина — микрофон выключен?"
                        warned = True
                    elif warned and quiet_seconds == 0:
                        warned = False
                    print("\r%s запись  %02d:%02d%s" % (
                        level_bar(peak_window), int(seconds // 60),
                        int(seconds % 60), note.ljust(32)), end="", flush=True)
                    peak_window = 0.0
            except KeyboardInterrupt:
                pass

    seconds = (datetime.datetime.now() - started).total_seconds()
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print("\n\nГотово: %s" % out_path)
    print("Длительность %d:%02d, %.1f МБ" % (seconds // 60, seconds % 60, size_mb))
    print("\nДальше — нарезать на разговоры и распознать:")
    print("    python -m audio.pipeline --audio \"%s\" \\" % out_path)
    print("        --shift-id %s --out out/%s.json" % (out_path.stem, out_path.stem))
    print("    python tools/shift_from_audio.py out/%s.json --village \"СНТ Кукуево\""
          % out_path.stem)
    return out_path


def repair(path: Path) -> Path:
    """Переписывает WAV с правильным заголовком. Нужен после аварийной
    остановки: звук на месте, а длина в заголовке осталась нулевой."""
    _, sf = _import_audio()
    data, rate = sf.read(str(path), always_2d=True)
    sf.write(str(path), data, rate, subtype="PCM_16")
    print("Переписал %s: %.1f с, %d Гц" % (path, len(data) / rate, rate))
    return path


def default_name() -> str:
    return "shift-" + datetime.datetime.now().strftime("%Y-%m-%d-%H%M")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="показать микрофоны и выйти")
    parser.add_argument("--device", type=int, default=None, help="номер устройства")
    parser.add_argument("--out", default=None, help="путь к WAV-файлу")
    parser.add_argument("--channels", type=int, default=1, help="каналов записи")
    parser.add_argument("--repair", default=None,
                        help="дописать заголовок у файла после аварийной остановки")
    args = parser.parse_args()

    try:
        sd, _ = _import_audio()
    except MissingAudio as error:
        print(error)
        return 2

    if args.list:
        print_devices(sd)
        return 0

    if args.repair:
        try:
            repair(Path(args.repair))
        except Exception as error:                              # noqa: BLE001
            print("Починить не вышло: %s" % error)
            return 1
        return 0

    device = args.device if args.device is not None else ask_device(sd)
    out_path = Path(args.out) if args.out else OUT_DIR / (default_name() + ".wav")
    try:
        record(device, out_path, args.channels)
    except Exception as error:                                  # noqa: BLE001
        print("\nЗапись не пошла: %s" % error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
