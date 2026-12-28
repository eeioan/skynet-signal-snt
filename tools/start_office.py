# -*- coding: utf-8 -*-
"""Запуск мобильного офиса одной командой: панель на локалке плюс запись.

Поднимает site/ на свободном порту, открывает браузер и тут же начинает писать
микрофон. Это рабочий день вагончика целиком: панель открыта на ноутбуке,
микрофон пишет приём, вечером запись уходит в разбор.

Запуск: Запуск.bat (двойным щелчком) или
    python tools/start_office.py
    python tools/start_office.py --device 1 --port 8000
    python tools/start_office.py --village "СНТ Кукуево" --manager Орлов --auto
    python tools/start_office.py --no-record     только панель

С флагом --auto каждый закрытый кусок записи сразу уходит в разбор, и файл для
панели переписывается по ходу смены: к вечеру разбирать уже нечего. Без него
запись просто копится, а команда разбора печатается в конце.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import socket
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import process_shift                                 # noqa: E402
from tools.record_shift import (                                # noqa: E402
    MissingAudio, OUT_DIR, _import_audio, ask_device, record, session_name,
)

SITE = ROOT / "site"
VOICES = ROOT / "config" / "voices"
FIRST_PORT = 8000
PORT_TRIES = 20


def pick_voice(sd, manager: str, chosen: str | None, device: int | None,
               seconds: float = 15.0) -> str | None:
    """Слепок голоса менеджера: взять готовый или снять прямо сейчас.

    От слепка зависят две вещи: порог тишины (по нему режется запись) и то,
    кого в разборе считать менеджером. Пятнадцать секунд перед сменой дешевле,
    чем смена, где роли перепутаны местами.
    """
    from tools import enroll_manager as voices                  # noqa: PLC0415

    if chosen:
        return chosen

    found = sorted(VOICES.glob("*.json")) if VOICES.exists() else []
    if manager:
        same = [p for p in found if p.stem == voices.slugify(manager)]
        if same:
            print("\nСлепок голоса: %s" % same[0].name)
            return str(same[0])
    if found:
        print("\nСлепок голоса: %s (для %s слепка нет)"
              % (found[0].name, manager or "этого менеджера"))
        return str(found[0])

    try:
        answer = input("\nСлепка голоса нет. Снять сейчас, 15 секунд? "
                       "[Enter — да, n — пропустить]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    if answer[:1] in {"n", "н"}:
        print("Без слепка: порог тишины замерю по комнате, роли — по эвристике.")
        return None

    name = manager or ask("Чей голос записываем: ", "")
    if not name:
        print("Без имени слепок не сохранить, пропускаю.")
        return None
    try:
        signal, noise, rate = voices.record_sample(sd, device, seconds, name)
        payload = voices.enroll(signal, rate, name, "microphone", noise)
        path = voices.save(payload)
    except Exception as error:                                  # noqa: BLE001
        print("Слепок снять не вышло: %s" % error)
        return None

    warning = voices.calibration_warning(payload.get("calibration") or {})
    if warning:
        print(warning)
    print("Слепок сохранён: %s" % path)
    return str(path)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    """Обычная раздача файлов, но без лога на каждый запрос: в этом окне
    человек смотрит на уровень микрофона, а не на GET /styles.css."""

    def log_message(self, fmt, *args):                          # noqa: A003
        pass


def free_port(first: int = FIRST_PORT, tries: int = PORT_TRIES) -> int:
    for port in range(first, first + tries):
        with contextlib.closing(socket.socket()) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("Свободного порта в диапазоне %d-%d нет." % (first, first + tries))


def serve(port: int) -> http.server.ThreadingHTTPServer:
    handler = functools.partial(QuietHandler, directory=str(SITE))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def ask(question: str, value: str) -> str:
    """Спрашивает то, что не передали флагом. Пустой ответ допустим: посёлок
    и менеджера можно дописать потом, при разборе."""
    if value:
        return value
    try:
        return input(question).strip()
    except (EOFError, KeyboardInterrupt):
        return ""


class AutoProcessor:
    """Разбор закрытых кусков по ходу смены.

    Разбор куска идёт минутами, а запись ждать не может: поэтому каждый кусок
    уходит в отдельный поток. Замок нужен, чтобы два куска, закрытых подряд,
    не полезли в пайплайн разом и не поделили процессор пополам — микрофон на
    этой же машине, и терять звук из-за разбора нельзя.
    """

    def __init__(self, folder: Path, village: str, manager: str = "",
                 voice: str | None = None, model: str = "small",
                 no_asr: bool = False):
        self.folder = folder
        self.village = village
        self.manager = manager
        self.voice = voice
        self.model = model
        self.no_asr = no_asr
        self.lock = threading.Lock()
        self.threads: list[threading.Thread] = []

    def __call__(self, path, meta) -> None:                     # noqa: ARG002
        thread = threading.Thread(target=self._work, args=(Path(path).name,),
                                  daemon=True)
        self.threads.append(thread)
        thread.start()

    def _work(self, name: str) -> None:
        with self.lock:
            print("\nкусок %s ушёл в разбор, запись продолжается" % name)
            try:
                # Печать разбора глушим: в этом окне человек смотрит на
                # уровень микрофона, а не на лог пайплайна.
                report = process_shift.process(
                    self.folder, self.village, manager=self.manager,
                    voice=self.voice, model=self.model, no_asr=self.no_asr,
                    log=lambda *_: None)
            except process_shift.ShiftError as error:
                print("\nразбор %s: %s" % (name, str(error).splitlines()[0]))
                return
            except Exception as error:                          # noqa: BLE001
                print("\nразбор %s не прошёл: %s" % (name, error))
                return
            print("файл панели обновлён: %s — разговоров %d, реплик %d" % (
                report["path"], report["visits"], report["turns"]))

    def wait(self) -> None:
        alive = [t for t in self.threads if t.is_alive()]
        if alive:
            print("Жду, пока разберётся последний кусок (%d)..." % len(alive))
        for thread in self.threads:
            thread.join()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=None, help="порт панели")
    parser.add_argument("--device", type=int, default=None, help="номер микрофона")
    parser.add_argument("--out", default=None, help="папка смены")
    parser.add_argument("--village", default="", help="посёлок смены")
    parser.add_argument("--manager", default="", help="кто ведёт приём")
    parser.add_argument("--chunk-minutes", type=float, default=60,
                        help="длина куска записи в минутах, 0 — не резать")
    parser.add_argument("--silence-minutes", type=float, default=None,
                        help="сколько минут тишины считать местом для реза")
    parser.add_argument("--auto", action="store_true",
                        help="разбирать каждый закрытый кусок сразу, по ходу смены")
    parser.add_argument("--voice", default=None,
                        help="слепок голоса менеджера: порог тишины и роли в разборе")
    parser.add_argument("--no-asr", action="store_true",
                        help="разбирать без распознавания речи (только с --auto)")
    parser.add_argument("--no-record", action="store_true", help="только панель")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    args = parser.parse_args()

    if not (SITE / "index.html").exists():
        print("Нет site/index.html. Выполните: python tools/export_site_data.py")
        return 2

    try:
        port = args.port or free_port()
        server = serve(port)
    except OSError as error:
        print("Панель не поднялась на порту %s: %s" % (args.port, error))
        return 1
    except RuntimeError as error:
        print(error)
        return 1

    url = "http://localhost:%d/" % port
    print("=" * 62)
    print("  SkyNet Signal — мобильный офис")
    print("=" * 62)
    print("Панель:  %s" % url)
    print("Папка:   %s" % SITE)
    if not args.no_browser:
        webbrowser.open(url)

    code = 0
    if args.no_record:
        print("\nЗапись выключена (--no-record). Панель работает, пока открыто это окно.")
        try:
            input("Нажмите Enter, чтобы закрыть панель. ")
        except (EOFError, KeyboardInterrupt):
            pass
    else:
        try:
            sd, _ = _import_audio()
        except MissingAudio as error:
            print("\n" + str(error))
            print("\nПанель всё равно работает: %s" % url)
            try:
                input("Нажмите Enter, чтобы закрыть её. ")
            except (EOFError, KeyboardInterrupt):
                pass
            server.shutdown()
            return 2

        village = ask("Посёлок (Enter — дописать потом): ", args.village)
        manager = ask("Кто ведёт приём (Enter — пропустить): ", args.manager)
        device = args.device if args.device is not None else ask_device(sd)
        out_dir = Path(args.out) if args.out else OUT_DIR / session_name()

        voice = pick_voice(sd, manager, args.voice, device)

        auto = None
        if args.auto:
            if not village:
                # Посёлок — обязательное поле панели, без него разбор не
                # соберётся. Говорим сразу, а не через час, на первом куске.
                print("\nБез посёлка разбор на ходу не соберётся: "
                      "запускаю запись без --auto.")
            else:
                auto = AutoProcessor(out_dir, village, manager, voice,
                                     no_asr=args.no_asr)
                print("\nРазбор на ходу включён: каждый закрытый кусок уходит "
                      "в разбор, файл панели обновляется по ходу смены.")

        try:
            extra = {}
            if args.silence_minutes is not None:
                extra["silence_minutes"] = args.silence_minutes
            record(device, out_dir, chunk_minutes=args.chunk_minutes,
                   manager=manager, village=village, on_chunk=auto,
                   voice=voice, **extra)
        except Exception as error:                              # noqa: BLE001
            print("\nЗапись не пошла: %s" % error)
            print("Панель работает: %s" % url)
            code = 1

        if auto is not None:
            auto.wait()
        elif code == 0:
            print("\nРазобрать смену и собрать файл для панели:")
            print("    python tools/process_shift.py \"%s\" --village \"%s\"%s"
                  % (out_dir, village or "СНТ Кукуево",
                     " --manager \"%s\"" % manager if manager else ""))

        print("\nПанель ещё открыта: %s" % url)
        try:
            input("Нажмите Enter, чтобы закрыть её. ")
        except (EOFError, KeyboardInterrupt):
            pass

    server.shutdown()
    print("Панель остановлена.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
