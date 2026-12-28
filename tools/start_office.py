# -*- coding: utf-8 -*-
"""Запуск мобильного офиса одной командой: панель на локалке плюс запись.

Поднимает site/ на свободном порту, открывает браузер и тут же начинает писать
микрофон. Это рабочий день вагончика целиком: панель открыта на ноутбуке,
микрофон пишет приём, вечером запись уходит в разбор.

Запуск: Запуск.bat (двойным щелчком) или
    python tools/start_office.py
    python tools/start_office.py --device 1 --port 8000
    python tools/start_office.py --no-record     только панель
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

from tools.record_shift import (                                # noqa: E402
    MissingAudio, OUT_DIR, _import_audio, ask_device, default_name, record,
)

SITE = ROOT / "site"
FIRST_PORT = 8000
PORT_TRIES = 20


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=None, help="порт панели")
    parser.add_argument("--device", type=int, default=None, help="номер микрофона")
    parser.add_argument("--out", default=None, help="путь к WAV-файлу записи")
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

        device = args.device if args.device is not None else ask_device(sd)
        out_path = Path(args.out) if args.out else OUT_DIR / (default_name() + ".wav")
        try:
            record(device, out_path)
        except Exception as error:                              # noqa: BLE001
            print("\nЗапись не пошла: %s" % error)
            print("Панель работает: %s" % url)
            code = 1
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
