# -*- coding: utf-8 -*-
"""Выкладывает панель `site/` на сервер по SSH.

    set SKYNET_DEPLOY_PASS=...
    python tools/deploy_site.py 217.147.15.75

Аутентификация — ключом из ~/.ssh или ssh-агента. Пароль берётся только из
переменной окружения SKYNET_DEPLOY_PASS и только как запасной путь; в
репозитории паролей нет и быть не должно.

На сервере статика лежит в /var/www/skynet, её отдаёт nginx — тот самый,
который уже обслуживает остальные сайты машины. По умолчанию скрипт ничего не
переконфигурирует: он только обновляет файлы и перечитывает конфиг.

На чистой машине этого мало — nginx там может быть не установлен, а сайта
/var/www/skynet нет вовсе. Для такого случая есть --setup: он ставит nginx,
кладёт один минимальный конфиг и отдаёт панель по голому IP.

    python tools/deploy_site.py 203.0.113.10 --setup
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

try:
    import paramiko
except ImportError:  # pragma: no cover
    sys.exit("нужен paramiko: python -m pip install paramiko")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "site"
DST = "/var/www/skynet"


def connect(host: str, user: str) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    # Сначала ключ из ~/.ssh или агента, пароль — только запасной путь: на
    # боевой машине PasswordAuthentication выключен, и это правильно.
    client.connect(host, username=user,
                   password=os.environ.get("SKYNET_DEPLOY_PASS"),
                   timeout=30, look_for_keys=True, allow_agent=True)
    return client


def run(client: paramiko.SSHClient, cmd: str) -> str:
    _, stdout, stderr = client.exec_command(cmd, timeout=300)
    out = stdout.read().decode("utf-8", "replace")
    code = stdout.channel.recv_exit_status()
    if code:
        raise RuntimeError("%s -> %d\n%s" % (cmd, code, stderr.read().decode("utf-8", "replace")))
    return out


# Один сайт на голом IP: панель отдаётся как default_server, чтобы работал
# адрес вида http://203.0.113.10/ без доменов и сертификатов. Статика помечена
# no-cache — иначе после повторной выкладки жюри видит вчерашние данные.
VHOST = """server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;

    root %s;
    index index.html;

    location / {
        try_files $uri $uri/ =404;
    }

    location ~* \\.(js|css|json)$ {
        add_header Cache-Control "no-cache";
    }
}
""" % DST


def setup(client: paramiko.SSHClient) -> None:
    """Готовит чистый сервер: nginx, каталог и один конфиг."""
    print("Готовлю сервер: nginx и конфиг панели")
    run(client, "command -v nginx >/dev/null 2>&1 || "
                "(apt-get update -qq && DEBIAN_FRONTEND=noninteractive "
                "apt-get install -y -qq nginx)")
    run(client, "mkdir -p %s/data" % DST)
    sftp = client.open_sftp()
    with sftp.open("/etc/nginx/sites-available/skynet", "w") as handle:
        handle.write(VHOST)
    sftp.close()
    run(client, "ln -sf /etc/nginx/sites-available/skynet "
                "/etc/nginx/sites-enabled/skynet")
    # Стоковый сайт тоже слушает 80 как default_server, и без этого nginx
    # просто не перезапустится.
    run(client, "rm -f /etc/nginx/sites-enabled/default")
    run(client, "nginx -t && systemctl enable nginx && systemctl restart nginx")
    print("  nginx настроен, панель будет отдаваться по голому IP")


def upload(client: paramiko.SSHClient) -> int:
    sftp = client.open_sftp()
    sent = 0
    for path in sorted(SRC.rglob("*")):
        target = DST + "/" + path.relative_to(SRC).as_posix()
        if path.is_dir():
            try:
                sftp.mkdir(target)
            except IOError:
                pass
            continue
        sftp.put(str(path), target)
        sent += 1
        print("  %-24s %7.1f КБ" % (path.name, path.stat().st_size / 1024))
    sftp.close()
    return sent


def main() -> None:
    ap = argparse.ArgumentParser(description="Выкладка панели на сервер")
    ap.add_argument("host")
    ap.add_argument("--user", default="root")
    ap.add_argument("--setup", action="store_true",
                    help="поставить nginx и завести конфиг (чистый сервер)")
    args = ap.parse_args()

    if not (SRC / "index.html").exists():
        sys.exit("нет site/index.html — сначала python tools/export_site_data.py")

    client = connect(args.host, args.user)
    try:
        if args.setup:
            setup(client)
        run(client, "mkdir -p %s/data" % DST)
        print("Загружаю %s -> %s:%s" % (SRC.name, args.host, DST))
        sent = upload(client)
        run(client, "chown -R www-data:www-data %s && chmod -R a+rX %s" % (DST, DST))
        run(client, "nginx -t && systemctl reload nginx")
        code = run(client, 'curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1/')
        print("Файлов: %d. Сервер отвечает: %s" % (sent, code.strip()))
        print("Панель: http://%s/" % args.host)
        print("QR для жюри: python tools/make_qr.py http://%s/" % args.host)
    finally:
        client.close()


if __name__ == "__main__":
    main()
