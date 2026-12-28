# -*- coding: utf-8 -*-
"""Запись смены мобильного офиса с микрофона, кусками и с учётом времени.

Это ветка «вагончик пишет микрофон весь день» из окна импорта панели.
Запись не копится одним двенадцатичасовым файлом: она режется на куски по
часу-два, и рез делается в тишине — на паузе между посетителями, а не на
полуслове. Рядом ведётся session.json, где у каждого куска записано, в какую
секунду смены он начался и во сколько по часам. Поэтому любой разговор,
найденный потом в расшифровке, привязывается к реальному времени дня.

Запуск:
    python tools/record_shift.py --list              показать устройства
    python tools/record_shift.py                     спросить вход и писать
    python tools/record_shift.py --device 1 --chunk-minutes 60
    python tools/record_shift.py --chunk-minutes 0   одним файлом, без нарезки

Остановка — Ctrl+C: тогда WAV закрывается правильно. Файл пишется на диск по
ходу записи, поэтому даже после аварийного закрытия окна звук в нём остаётся —
но заголовок WAV не дописан, и часть плееров такой файл не откроет. Разбору
это не мешает (soundfile читает), а привести файл в порядок можно так:

    python tools/record_shift.py --repair audio/recordings/.../chunk-01.wav
"""

from __future__ import annotations

import argparse
import datetime
import json
import queue
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "audio" / "recordings"

# Единицы измерения у настроек ниже разные, и это главный источник путаницы,
# поэтому они названы явно. Пересчёт между ними один:
#     секунды = минуты * 60        минуты = секунды / 60
# В МИНУТАХ задаются длина куска (--chunk-minutes), нужная для реза тишина
# (--silence-minutes) и запас ожидания; в СЕКУНДАХ — только предупреждение о
# немом микрофоне. Внутри класса записи минуты сразу переводятся в секунды
# (chunk_seconds, silence_seconds), чтобы в расчётах не было двух единиц сразу.

# ГЕРЦЫ (отсчётов в секунду). Шестнадцать килогерц — то, с чем работает
# faster-whisper, и ровно та частота, к которой audio/pipeline.py всё равно
# приводит запись. Отсюда же считается всё время записи: секунды = кадры / 16000.
TARGET_SR = 16000

# АМПЛИТУДА, доля от максимума, шкала 0.0-1.0 (0.02 — это примерно -34 dBFS).
# Тише этого блок считается тишиной. Это только запасное значение: зашитый
# порог врёт, потому что «тихо» у петлички на груди и у микрофона ноутбука
# рядом с генератором — разные числа. Порог берётся из калибровки, снятой
# вместе со слепком голоса менеджера (--voice), а если слепка нет, он
# измеряется по самой комнате за первые секунды записи.
SILENCE_PEAK = 0.02

# Границы, в которые зажимается измеренный порог: ниже первой любая запись
# окажется «вечно говорящей», выше второй в тишину провалится обычная речь.
SILENCE_PEAK_MIN = 0.005
SILENCE_PEAK_MAX = 0.2
# Во столько раз порог тишины выше измеренного шума комнаты.
SILENCE_PEAK_FACTOR = 2.5
# СЕКУНДЫ. Сколько слушать комнату, если калибровки со слепком голоса нет.
ROOM_CALIBRATION = 20.0

# СЕКУНДЫ. По какому окну усредняется уровень. Блок с микрофона — это десять
# миллисекунд, и один щелчок клавиатуры в таком блоке даёт пик выше любого
# порога. Если считать по блокам, счётчик тишины сбрасывается от каждого
# стука, и пяти минут тишины не набирается никогда. Медиана по полусекунде
# стуки игнорирует, а речь держит уверенно.
LEVEL_WINDOW = 0.5

# МИНУТЫ. Сколько тишины подряд достаточно, чтобы резать запись на этом месте.
# Пять минут = 300 секунд: это уже не пауза между фразами и не пауза, пока
# менеджер ищет адрес в базе, а настоящее затишье — у окна никого нет. На
# коротком показе столько тишины не наберётся, поэтому значение меняется
# флагом --silence-minutes.
SILENCE_FOR_CUT_MINUTES = 5.0

# МИНУТЫ. Если тишины всё нет, дорезаем принудительно через это время после
# срока куска. 15 минут = 900 секунд: при --chunk-minutes 60 кусок в худшем
# случае выйдет 75-минутным.
CUT_GRACE_MINUTES = 15

# СЕКУНДЫ. Через столько тишины подряд говорим вслух, что микрофон, похоже,
# выключен. 10 секунд = 0,17 минуты — быстрее, чем человек успеет уйти от
# ноутбука, и дольше любой паузы в разговоре.
MUTE_WARNING = 10.0


def smooth_level(window) -> float:
    """Уровень за последние полсекунды: медиана пиков по блокам."""
    if not window:
        return 0.0
    return float(statistics.median(window))


def room_threshold(peaks, factor: float = SILENCE_PEAK_FACTOR) -> float:
    """Порог тишины по измеренному шуму комнаты.

    Берём не средний уровень, а нижнюю десятую часть замеров: это и есть пол
    шума, когда у окна никого нет. Всё, что громче порога, считаем речью.
    """
    if not peaks:
        return SILENCE_PEAK
    ordered = sorted(peaks)
    floor = ordered[max(0, int(len(ordered) * 0.1) - 1)]
    return max(SILENCE_PEAK_MIN, min(SILENCE_PEAK_MAX, floor * factor))


def combine_threshold(from_voice: float | None, from_room: float) -> tuple[float, str]:
    """Какой порог взять: из слепка или по самой комнате.

    Слепок снимается в тишине перед сменой, и у хорошего микрофона порог по
    нему выходит почти нулевым. В смену та же комната громче: генератор,
    очередь под окном, дождь по крыше. Тогда «тишины» по слепку не случится
    никогда, и нарезка выродится в дорезание по запасу. Поэтому берём
    больший из двух: порог обязан быть выше того шума, который слышно сейчас.
    """
    if from_voice is None:
        return from_room, "замер по комнате"
    if from_room > from_voice:
        return from_room, "замер по комнате (громче, чем при калибровке)"
    return from_voice, "калибровка слепка"


def voice_threshold(path) -> tuple[float | None, str]:
    """Порог тишины из слепка голоса менеджера.

    Слепок снимается перед сменой на том же микрофоне и в той же комнате,
    поэтому заодно измеряет и шум, и уровень речи. Калибровать порог отдельно
    незачем: человек и так стоит у микрофона и говорит.
    """
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as error:                                  # noqa: BLE001
        return None, "слепок голоса не прочитан (%s)" % error
    calibration = payload.get("calibration") or {}
    value = calibration.get("silence_peak")
    if value is None:
        noise = calibration.get("noise_peak")
        if noise is None:
            return None, "в слепке голоса нет калибровки"
        value = noise * SILENCE_PEAK_FACTOR
    value = max(SILENCE_PEAK_MIN, min(SILENCE_PEAK_MAX, float(value)))
    name = payload.get("name") or Path(path).stem
    return value, "по калибровке слепка (%s)" % name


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


# --------------------------------------------------------------------------- #
# Устройства
# --------------------------------------------------------------------------- #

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
    print("Микрофоны (USB и Bluetooth видны здесь же, как только подключены):")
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


def device_name(sd, device: int | None) -> str:
    index = device if device is not None else sd.default.device[0]
    return str(sd.query_devices(index)["name"])


def pick_samplerate(sd, device: int | None, channels: int) -> int:
    """Пробует писать сразу в 16 кГц; если драйвер против — берём его частоту.
    Пайплайн всё равно пересчитает, а терять запись из-за частоты глупо."""
    for rate in (TARGET_SR, None):
        try:
            if rate is None:
                index = device if device is not None else sd.default.device[0]
                rate = int(sd.query_devices(index)["default_samplerate"])
            sd.check_input_settings(device=device, channels=channels, samplerate=rate)
            return rate
        except Exception:                                       # noqa: BLE001
            continue
    raise RuntimeError("Устройство не отдаёт звук ни на 16 кГц, ни на своей частоте.")


# --------------------------------------------------------------------------- #
# Нарезка смены на куски
# --------------------------------------------------------------------------- #

class ShiftRecorder:
    """Пишет смену кусками и ведёт session.json.

    Кусок закрывается не по таймеру, а по первой тишине после срока: иначе рез
    приходится на середину фразы, и разговор разваливается на два файла.
    """

    def __init__(self, sf, directory: Path, rate: int, channels: int,
                 chunk_minutes: float, device: str = "", manager: str = "",
                 village: str = "", silence_minutes: float = SILENCE_FOR_CUT_MINUTES,
                 silence_peak: float = SILENCE_PEAK, threshold_source: str = "запасное значение"):
        self.sf = sf
        self.dir = Path(directory)
        self.rate = rate
        self.channels = channels
        self.chunk_seconds = chunk_minutes * 60 if chunk_minutes else 0
        self.silence_seconds = silence_minutes * 60
        self.silence_peak = silence_peak
        self.saved_at = 0.0
        self.started = datetime.datetime.now()
        self.manifest_path = self.dir / "session.json"
        self.meta = {
            "session_id": self.dir.name,
            "started_at": self.started.isoformat(timespec="seconds"),
            "device": device,
            "manager": manager,
            "village": village,
            "samplerate": rate,
            "channels": channels,
            "chunk_minutes": chunk_minutes,
            "silence_minutes": silence_minutes,
            "silence_peak": round(silence_peak, 4),
            "threshold_source": threshold_source,
            "chunks": [],
        }
        self.handle = None
        self.index = 0
        self.chunk_frames = 0
        self.chunk_speech = 0.0
        self.chunk_started = self.started
        self.chunk_offset = 0.0
        self.total_frames = 0
        self._open()
        # Манифест появляется сразу, а не через полминуты: иначе смена,
        # прерванная на первых секундах, не оставляет о себе вообще ничего.
        self.save()

    # -- куски ------------------------------------------------------------- #

    def _open(self) -> None:
        self.index += 1
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / ("chunk-%02d.wav" % self.index)
        self.handle = self.sf.SoundFile(self.path, mode="w", samplerate=self.rate,
                                        channels=self.channels, subtype="PCM_16")
        self.chunk_frames = 0
        self.chunk_speech = 0.0
        self.chunk_started = datetime.datetime.now()
        self.chunk_offset = self.total_frames / self.rate

    def _close(self) -> dict | None:
        if self.handle is None:
            return None
        self.handle.close()
        self.handle = None
        entry = {
            "index": self.index,
            "file": self.path.name,
            # Секунда смены, с которой начался кусок, и реальное время дня:
            # по этой паре любой разговор из расшифровки встаёт на часы.
            "offset_s": round(self.chunk_offset, 2),
            "started_at": self.chunk_started.isoformat(timespec="seconds"),
            "duration_s": round(self.chunk_frames / self.rate, 2),
            "speech_s": round(self.chunk_speech, 2),
        }
        self.meta["chunks"].append(entry)
        self.save()
        return entry

    def save(self) -> None:
        """Манифест переписывается после каждого куска и раз в полминуты по
        ходу записи. Если окно закроют аварийно, учёт времени останется на
        диске — вместе с тем куском, который в этот момент писался: он попадёт
        в open_chunk, и видно, с какой секунды смены и во сколько он начат."""
        self.meta["duration_s"] = round(self.total_frames / self.rate, 2)
        self.meta["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        if self.handle is not None:
            self.meta["open_chunk"] = {
                "index": self.index,
                "file": self.path.name,
                "offset_s": round(self.chunk_offset, 2),
                "started_at": self.chunk_started.isoformat(timespec="seconds"),
                "duration_s": round(self.chunk_frames / self.rate, 2),
                "speech_s": round(self.chunk_speech, 2),
            }
        else:
            self.meta.pop("open_chunk", None)
        self.manifest_path.write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_often(self, elapsed: float, every: float = 30.0) -> None:
        if elapsed - self.saved_at < every:
            return
        self.saved_at = elapsed
        self.save()

    def rotate(self) -> tuple[Path, dict]:
        """Закрывает текущий кусок и открывает следующий."""
        done = self.path
        entry = self._close()
        self._open()
        # Сразу пишем манифест с новым куском: иначе между резами в нём нет
        # ничего про то, что пишется прямо сейчас.
        self.save()
        return done, entry

    def due(self, elapsed: float, quiet: float) -> bool:
        """Пора ли резать: срок вышел и наступила тишина — либо ждать тишины
        больше нечего, и кусок пухнет."""
        if not self.chunk_seconds:
            return False
        chunk_elapsed = elapsed - self.chunk_offset
        if chunk_elapsed < self.chunk_seconds:
            return False
        if quiet >= self.silence_seconds:
            return True
        return chunk_elapsed >= self.chunk_seconds + CUT_GRACE_MINUTES * 60

    # -- запись ------------------------------------------------------------ #

    def write(self, block, speech: bool) -> None:
        self.handle.write(block)
        self.chunk_frames += len(block)
        self.total_frames += len(block)
        if speech:
            self.chunk_speech += len(block) / self.rate

    def finish(self) -> dict:
        self._close()
        return self.meta


def level_bar(peak: float, width: int = 20) -> str:
    filled = min(width, int(peak * width))
    return "[" + "#" * filled + "." * (width - filled) + "]"


def hms(seconds: float) -> str:
    seconds = int(seconds)
    return "%d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def record(device: int | None, out_dir: Path, channels: int = 1,
           chunk_minutes: float = 60, manager: str = "", village: str = "",
           on_chunk=None, silence_minutes: float = SILENCE_FOR_CUT_MINUTES,
           voice: str | None = None) -> dict:
    """Пишет смену до Ctrl+C. Возвращает манифест session.json.

    on_chunk(path, meta) вызывается после закрытия каждого куска — через него
    запись уходит в разбор, не дожидаясь конца смены.

    voice — слепок голоса менеджера: из него берётся порог тишины, снятый на
    этом же микрофоне перед сменой.
    """
    sd, sf = _import_audio()
    rate = pick_samplerate(sd, device, channels)
    name = device_name(sd, device)
    blocks: queue.Queue = queue.Queue()

    def callback(indata, frames, time_info, status):            # noqa: ARG001
        if status:
            print("\nзвук: %s" % status, file=sys.stderr)
        blocks.put(indata.copy())

    from_voice, source = (None, "")
    if voice:
        from_voice, source = voice_threshold(voice)
        if from_voice is None:
            print("Порог тишины из слепка взять не вышло: %s" % source)
    threshold = from_voice if from_voice is not None else SILENCE_PEAK
    if from_voice is None:
        source = "запасное значение, замеряю комнату"

    recorder = ShiftRecorder(sf, out_dir, rate, channels, chunk_minutes,
                             device=name, manager=manager, village=village,
                             silence_minutes=silence_minutes,
                             silence_peak=threshold, threshold_source=source)

    print("\nПишу с устройства: %s" % name)
    print("Частота %d Гц, каналов %d" % (rate, channels))
    if chunk_minutes:
        print("Режу на куски по %g мин — на первой тишине в %g мин после срока"
              % (chunk_minutes, silence_minutes))
        print("Если такой тишины нет, дорезаю силой через %g мин после срока"
              % CUT_GRACE_MINUTES)
    else:
        print("Нарезка выключена: пишу одним файлом")
    print("Порог тишины: %.4f (%s)" % (threshold, source))
    print("Первые %g с слушаю комнату: если она громче, порог поднимется"
          % ROOM_CALIBRATION)
    print("Папка смены: %s" % out_dir)
    print("Остановить — Ctrl+C\n")

    quiet = 0.0
    window: list[float] = []
    held = 0.0
    room: list[float] | None = []
    drawn_at = 0.0
    peak_window = 0.0
    warned = False
    started = datetime.datetime.now()

    try:
        with sd.InputStream(samplerate=rate, device=device, channels=channels,
                            dtype="float32", callback=callback, blocksize=0):
            while True:
                block = blocks.get()
                peak = float(abs(block).max()) if block.size else 0.0
                seconds = len(block) / rate

                # Решение «речь или тишина» принимается не по одному блоку, а
                # по медиане последней полусекунды.
                window.append(peak)
                held += seconds
                while held > LEVEL_WINDOW and len(window) > 1:
                    held -= seconds
                    window.pop(0)
                speech = smooth_level(window) >= recorder.silence_peak

                quiet = 0.0 if speech else quiet + seconds
                recorder.write(block, speech)

                elapsed = recorder.total_frames / rate

                # Пока слушаем комнату, копим пики, а потом ставим порог по
                # полу шума. Срок первого куска к этому моменту ещё не вышел,
                # так что на нарезку запасное значение повлиять не успевает.
                if room is not None:
                    room.append(peak)
                    if elapsed >= ROOM_CALIBRATION:
                        picked, why = combine_threshold(from_voice,
                                                        room_threshold(room))
                        was = recorder.silence_peak
                        room = None
                        recorder.silence_peak = picked
                        recorder.meta["silence_peak"] = round(picked, 4)
                        recorder.meta["threshold_source"] = why
                        recorder.save()
                        if abs(picked - was) > 1e-9:
                            print("\rПорог тишины: %.4f (%s)%s"
                                  % (picked, why, " " * 30))

                recorder.save_often(elapsed)
                if recorder.due(elapsed, quiet):
                    done, entry = recorder.rotate()
                    print("\rкусок закрыт: %s, %s записи%s" % (
                        done.name, hms(entry["duration_s"]), " " * 24))
                    if on_chunk:
                        on_chunk(done, recorder.meta)

                peak_window = max(peak_window, peak)
                now = (datetime.datetime.now() - started).total_seconds()
                # Блоки приходят каждые десять миллисекунд; перерисовывать
                # строку так же часто — залить консоль мусором.
                if now - drawn_at < 0.1:
                    continue
                drawn_at = now
                note = ""
                if quiet > MUTE_WARNING:
                    note = "  тишина — микрофон выключен?"
                    warned = True
                elif warned and not quiet:
                    warned = False
                print("\r%s %s  кусок %d  речи %s%s" % (
                    level_bar(peak_window), hms(elapsed), recorder.index,
                    hms(recorder.chunk_speech), note.ljust(32)), end="", flush=True)
                peak_window = 0.0
    except KeyboardInterrupt:
        pass

    last = recorder.path
    meta = recorder.finish()
    if on_chunk and meta["chunks"]:
        on_chunk(last, meta)

    speech = sum(c["speech_s"] for c in meta["chunks"])
    print("\n\nГотово. Папка смены: %s" % out_dir)
    print("Длительность %s, из них речи %s, кусков %d" % (
        hms(meta.get("duration_s", 0)), hms(speech), len(meta["chunks"])))
    print("Учёт времени: %s" % recorder.manifest_path)
    print("\nДальше — нарезать на разговоры, распознать и собрать файл для панели:")
    print("    python tools/process_shift.py \"%s\" --village \"СНТ Кукуево\"" % out_dir)
    return meta


def repair(path: Path) -> Path:
    """Переписывает WAV с правильным заголовком. Нужен после аварийной
    остановки: звук на месте, а длина в заголовке осталась нулевой."""
    _, sf = _import_audio()
    data, rate = sf.read(str(path), always_2d=True)
    sf.write(str(path), data, rate, subtype="PCM_16")
    print("Переписал %s: %.1f с, %d Гц" % (path, len(data) / rate, rate))
    return path


def session_name() -> str:
    return "shift-" + datetime.datetime.now().strftime("%Y-%m-%d-%H%M")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="показать микрофоны и выйти")
    parser.add_argument("--device", type=int, default=None, help="номер устройства")
    parser.add_argument("--out", default=None, help="папка смены")
    parser.add_argument("--channels", type=int, default=1, help="каналов записи")
    parser.add_argument("--chunk-minutes", type=float, default=60,
                        help="длина куска в минутах, 0 — не резать")
    parser.add_argument("--silence-minutes", type=float,
                        default=SILENCE_FOR_CUT_MINUTES,
                        help="сколько минут тишины считать местом для реза")
    parser.add_argument("--voice", default=None,
                        help="слепок голоса менеджера: оттуда берётся порог тишины")
    parser.add_argument("--manager", default="", help="кто ведёт приём")
    parser.add_argument("--village", default="", help="посёлок смены")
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
    out_dir = Path(args.out) if args.out else OUT_DIR / session_name()
    try:
        record(device, out_dir, args.channels, args.chunk_minutes,
               args.manager, args.village,
               silence_minutes=args.silence_minutes, voice=args.voice)
    except Exception as error:                                  # noqa: BLE001
        print("\nЗапись не пошла: %s" % error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
