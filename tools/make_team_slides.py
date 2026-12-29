# -*- coding: utf-8 -*-
"""Три слайда для команды: как работает звуковой слой SkyNet Signal.

    python tools/make_team_slides.py

Кладёт presentation/team-slides.pdf. Это не презентация для заказчика, а
шпаргалка своим: что за модели, что они едят, как помогает второй микрофон и
на каком железе это вообще поедет.

Страница намеренно А5 в высоту, а не альбомный слайд: файл открывают с
телефона, и вертикальная страница с крупным шрифтом читается без масштаба.
Числа взяты из docs/ml-platform.md, правятся там же.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "presentation" / "team-slides.pdf"

PAGE = (148 * mm, 210 * mm)                 # A5 в высоту
MARGIN = 10 * mm

INK = HexColor("#111827")
MUTED = HexColor("#6b7280")
LINE = HexColor("#d1d5db")
ACCENT = HexColor("#1d4ed8")
GOOD = HexColor("#047857")
BAD = HexColor("#b91c1c")
BOX = HexColor("#f3f4f6")
BOX_ON = HexColor("#e0e7ff")


def register_fonts() -> tuple[str, str]:
    """DejaVu лежит внутри matplotlib, поэтому кириллица есть всегда."""
    ttf = Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf"
    pdfmetrics.registerFont(TTFont("Body", str(ttf / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("Bold", str(ttf / "DejaVuSans-Bold.ttf")))
    return "Body", "Bold"


BODY, BOLD = "Body", "Bold"


def text(c, x, y, s, size=9, font=BODY, color=INK, align="left"):
    c.setFont(font, size)
    c.setFillColor(color)
    if align == "center":
        c.drawCentredString(x, y, s)
    elif align == "right":
        c.drawRightString(x, y, s)
    else:
        c.drawString(x, y, s)


def wrap(c, x, y, s, width, size=8.5, font=BODY, color=MUTED, leading=11):
    """Простой перенос по словам: абзацы здесь короткие, фабрика не нужна."""
    c.setFont(font, size)
    c.setFillColor(color)
    words, line = s.split(), ""
    for word in words:
        probe = (line + " " + word).strip()
        if c.stringWidth(probe, font, size) > width and line:
            c.drawString(x, y, line)
            y -= leading
            line = word
        else:
            line = probe
    if line:
        c.drawString(x, y, line)
        y -= leading
    return y


def header(c, number: int, title: str, subtitle: str) -> float:
    width = PAGE[0]
    c.setFillColor(HexColor("#0f172a"))
    c.rect(0, PAGE[1] - 22 * mm, width, 22 * mm, stroke=0, fill=1)
    text(c, MARGIN, PAGE[1] - 11 * mm, title, 13, BOLD, HexColor("#ffffff"))
    text(c, MARGIN, PAGE[1] - 17 * mm, subtitle, 8, BODY, HexColor("#94a3b8"))
    text(c, width - MARGIN, PAGE[1] - 11 * mm, "%d/3" % number, 11, BOLD,
         HexColor("#64748b"), align="right")
    return PAGE[1] - 30 * mm


def footer(c, note: str) -> None:
    text(c, MARGIN, 8 * mm, note, 6.5, BODY, MUTED)
    text(c, PAGE[0] - MARGIN, 8 * mm, "SkyNet Signal", 6.5, BODY, MUTED,
         align="right")


def block(c, x, y, w, h, title, body, tone=BOX, badge=""):
    c.setFillColor(tone)
    c.setStrokeColor(LINE)
    c.roundRect(x, y - h, w, h, 2 * mm, stroke=1, fill=1)
    text(c, x + 3 * mm, y - 6 * mm, title, 9.8, BOLD, INK)
    if badge:
        text(c, x + w - 3 * mm, y - 6 * mm, badge, 7.6, BOLD, ACCENT,
             align="right")
    wrap(c, x + 3 * mm, y - 11 * mm, body, w - 6 * mm, 8, BODY, MUTED, 9.6)
    return y - h


def arrow(c, x, y, label=""):
    c.setStrokeColor(ACCENT)
    c.setLineWidth(1.1)
    c.line(x, y, x, y - 4.2 * mm)
    c.setFillColor(ACCENT)
    c.lines([(x - 1.4 * mm, y - 3.1 * mm, x, y - 4.6 * mm),
             (x + 1.4 * mm, y - 3.1 * mm, x, y - 4.6 * mm)])
    if label:
        text(c, x + 3 * mm, y - 3.4 * mm, label, 6.5, BODY, MUTED)
    return y - 4.8 * mm


# --------------------------------------------------------------------------- #
# Слайд 1: конвейер
# --------------------------------------------------------------------------- #

PIPELINE = [
    ("Микрофон", "16 кГц моно. Смена режется на куски по часу, рез — в тишине, "
                 "у каждого куска записано время дня", "вход: звук"),
    ("VAD · Silero", "Где речь, где тишина. Из двенадцати часов смены полезной "
                     "речи два-три часа — остальное отсекается здесь", "20 МБ"),
    ("Диаризация · Sortformer 4spk", "Кто говорит в каждый момент. До четырёх "
                                     "человек, умеет наложение: двое говорят "
                                     "одновременно — оба размечены", "470 МБ"),
    ("Слепки голоса · ECAPA", "Превращает «спикер 2» в «менеджер Орлов». "
                              "Эталон снимается за 15 секунд утром и "
                              "подправляется по ходу дня", "80 МБ"),
    ("Распознавание · GigaAM / whisper", "Текст отдельно по каждому "
                                         "говорящему. Штампы, которыми модель "
                                         "забивает шум, вычёркиваются", "1–2 ГБ"),
    ("Разбор · локальная LLM по скрипту", "Этапы консультации, тип визита, "
                                          "итог, заявка, настроение. Каждый "
                                          "вывод — со ссылкой на номер реплики",
     "на сервере"),
    ("Панель · БД · API", "Разговоры, заявки, слабые места скрипта. Наружу "
                          "только REST и вебхуки", "выход: данные"),
]


def slide_pipeline(c):
    y = header(c, 1, "Как это работает", "от микрофона до строки в панели")
    y = wrap(c, MARGIN, y, "Каждый слой отдаёт следующему не звук, а данные. "
                           "Любой из них заменяется отдельно — это и есть "
                           "главное требование к архитектуре.",
             PAGE[0] - 2 * MARGIN, 8.4, BODY, INK, 10.4) - 2.5 * mm

    width = PAGE[0] - 2 * MARGIN
    for i, (title, body, badge) in enumerate(PIPELINE):
        tone = BOX_ON if i in (2, 3) else BOX
        y = block(c, MARGIN, y, width, 17 * mm, title, body, tone, badge)
        if i < len(PIPELINE) - 1:
            y = arrow(c, MARGIN + 8 * mm, y)

    footer(c, "Всё считается внутри контура: наружу не уходит ни звук, ни текст")


# --------------------------------------------------------------------------- #
# Слайд 2: микрофоны
# --------------------------------------------------------------------------- #

def vagon(c, x, y, w, h):
    """Схема вагончика: стойка, два менеджера, два посетителя, вход."""
    c.setStrokeColor(INK)
    c.setLineWidth(1.0)
    c.setFillColor(HexColor("#ffffff"))
    c.rect(x, y - h, w, h, stroke=1, fill=1)

    top, bottom = y - h * 0.30, y - h * 0.72

    # стойка — узкая полоса между посетителями и менеджерами
    bar = x + w * 0.56
    c.setFillColor(HexColor("#d1d5db"))
    c.rect(bar, y - h + 5 * mm, 2.6 * mm, h - 10 * mm, stroke=0, fill=1)
    text(c, bar + 1.3 * mm, y - h + 1.6 * mm, "стойка", 6, BODY, MUTED,
         align="center")

    def person(px, py, label, color=INK):
        c.setFillColor(color)
        c.circle(px, py, 1.8 * mm, stroke=0, fill=1)
        text(c, px, py - 5.4 * mm, label, 6.6, BODY, color, align="center")

    def mic(px, py, label):
        c.setFillColor(BAD)
        c.rect(px - 1.3 * mm, py - 1.3 * mm, 2.6 * mm, 2.6 * mm, stroke=0, fill=1)
        text(c, px + 2.6 * mm, py - 1.0 * mm, label, 6.2, BOLD, BAD)

    person(x + w * 0.08, (top + bottom) / 2, "вход", MUTED)
    mic(x + w * 0.08, (top + bottom) / 2 + 6.5 * mm, "микрофон")

    person(x + w * 0.36, top, "посетитель 1")
    person(x + w * 0.36, bottom, "посетитель 2")

    person(x + w * 0.70, top, "менеджер A", ACCENT)
    person(x + w * 0.70, bottom, "менеджер B", ACCENT)
    mic(x + w * 0.70 + 5 * mm, top, "петличка")
    mic(x + w * 0.70 + 5 * mm, bottom, "петличка")

    c.setStrokeColor(MUTED)
    c.setDash(1, 2)
    mid = (top + bottom) / 2
    c.line(x + w * 0.08, mid, bar, mid)
    c.setDash()
    text(c, x + w * 0.30, mid + 1.4 * mm, "3 м", 6.4, BODY, MUTED, align="center")


ROWS = [
    ("Ошибка диаризации (DER)", "30–45%", "17–19%"),
    ("Разница уровней между голосами", "4 дБ", "17–23 дБ"),
    ("Голос или эхо комнаты", "эхо", "голос"),
    ("Наложение речи", "теряем реплику", "каждый в своём канале"),
]


def slide_mics(c):
    y = header(c, 2, "Что даёт второй микрофон",
               "почему это важнее выбора модели")
    y = wrap(c, MARGIN, y, "Два менеджера, два посетителя, два разговора "
                           "одновременно. При двух параллельных разговорах "
                           "речь накладывается до трети времени смены.",
             PAGE[0] - 2 * MARGIN, 7.8, BODY, INK, 9.6) - 1 * mm

    vagon(c, MARGIN, y, PAGE[0] - 2 * MARGIN, 50 * mm)
    y -= 56 * mm

    # таблица сравнения
    width = PAGE[0] - 2 * MARGIN
    col = width * 0.42
    text(c, MARGIN + col + 2 * mm, y, "один микрофон", 8.2, BOLD, BAD)
    text(c, MARGIN + col + 30 * mm, y, "петличка на каждом", 8.2, BOLD, GOOD)
    y -= 2 * mm
    c.setStrokeColor(LINE)
    c.line(MARGIN, y, MARGIN + width, y)
    y -= 4.6 * mm
    for name, bad, good in ROWS:
        text(c, MARGIN, y, name, 8, BODY, INK)
        text(c, MARGIN + col + 2 * mm, y, bad, 8, BOLD, BAD)
        text(c, MARGIN + col + 30 * mm, y, good, 8, BOLD, GOOD)
        y -= 6.2 * mm

    y -= 1 * mm
    for mark, line in [
        ("1.", "Критическое расстояние в вагончике — 0,5 м. Дальше микрофон "
               "пишет отражения, а не голос. Петличка на 0,2 м — внутри."),
        ("2.", "Микрофон у стола не спасает: менеджер 0,5 м, посетитель 0,8 м "
               "до него же — разница 4 дБ, разделить нечем."),
        ("3.", "Микрофон на входе даёт другое: пока человек у двери, он звучит "
               "один. Это чистый эталон его голоса, а моделям хватает 2–3 с."),
    ]:
        text(c, MARGIN, y, mark, 8, BOLD, ACCENT)
        y = wrap(c, MARGIN + 5 * mm, y, line, width - 5 * mm, 8, BODY, INK, 9.8)
        y -= 2 * mm

    y -= 2 * mm
    c.setFillColor(HexColor("#ecfdf5"))
    c.setStrokeColor(GOOD)
    c.roundRect(MARGIN, y - 16 * mm, width, 16 * mm, 2 * mm, stroke=1, fill=1)
    wrap(c, MARGIN + 3 * mm, y - 5.8 * mm,
         "Итого: петличка на каждом менеджере решает разведение голосов, "
         "микрофон на входе собирает эталоны. Это дешевле и надёжнее, чем "
         "догонять то же самое моделью.",
         width - 6 * mm, 8, BOLD, GOOD, 9.8)

    footer(c, "Цифры DER — замеры на AMI; оценка для вагончика в docs/ml-platform.md")


# --------------------------------------------------------------------------- #
# Слайд 3: железо
# --------------------------------------------------------------------------- #

HARDWARE = [
    ("Silero VAD", "20 МБ", "CPU", "быстрее реального времени"),
    ("Sortformer 4spk v2", "470 МБ", "< 1,5 ГБ VRAM", "RTF 0,09 при задержке 1 с"),
    ("Sortformer, int4 ONNX", "135 МБ", "CPU, 12 потоков", "RTF 0,04 — без видеокарты"),
    ("ECAPA (слепки голоса)", "80 МБ", "< 0,5 ГБ", "мгновенно"),
    ("GigaAM v2 RNNT", "~1 ГБ", "~1,5 ГБ VRAM", "быстрее реального времени"),
    ("faster-whisper large-v3 int8", "~1,5 ГБ", "~2 ГБ VRAM", "RTF 0,1–0,2"),
]


def slide_hardware(c):
    y = header(c, 3, "Сколько весит и на чём поедет",
               "весь звуковой слой — 4 ГБ из 8")

    width = PAGE[0] - 2 * MARGIN
    text(c, MARGIN, y, "модель", 7, BOLD, MUTED)
    text(c, MARGIN + width * 0.42, y, "вес", 7, BOLD, MUTED)
    text(c, MARGIN + width * 0.58, y, "память", 7, BOLD, MUTED)
    y -= 2 * mm
    c.setStrokeColor(LINE)
    c.line(MARGIN, y, MARGIN + width, y)
    y -= 5 * mm
    for name, size, mem, speed in HARDWARE:
        text(c, MARGIN, y, name, 8.4, BODY, INK)
        text(c, MARGIN + width * 0.42, y, size, 8.4, BOLD, INK)
        text(c, MARGIN + width * 0.58, y, mem, 8.4, BODY, INK)
        y -= 4.6 * mm
        text(c, MARGIN + 2 * mm, y, speed, 7.2, BODY, MUTED)
        y -= 6.2 * mm

    y -= 1 * mm
    c.setFillColor(HexColor("#ecfdf5"))
    c.setStrokeColor(GOOD)
    c.roundRect(MARGIN, y - 23 * mm, width, 23 * mm, 2 * mm, stroke=1, fill=1)
    text(c, MARGIN + 3 * mm, y - 6 * mm, "Влезает", 10, BOLD, GOOD)
    wrap(c, MARGIN + 3 * mm, y - 11.4 * mm,
         "Ноутбук с RTX 4070 (8 ГБ): весь конвейер сразу, около 4 ГБ видеопамяти. "
         "Мини-ПК без видеокарты: та же диаризация в int4 на процессоре, RTF 0,04. "
         "В вагончике достаточно коробки размером с роутер.",
         width - 6 * mm, 8, BODY, INK, 10)
    y -= 26 * mm

    c.setFillColor(HexColor("#fef2f2"))
    c.setStrokeColor(BAD)
    c.roundRect(MARGIN, y - 19 * mm, width, 19 * mm, 2 * mm, stroke=1, fill=1)
    text(c, MARGIN + 3 * mm, y - 6 * mm, "Не влезает", 10, BOLD, BAD)
    wrap(c, MARGIN + 3 * mm, y - 11.4 * mm,
         "Языковая модель разбора: 32B в int4 — это ~20 ГБ, только сервер. "
         "На ноутбуке её место занимает модель на 10B (~6 ГБ).",
         width - 6 * mm, 8, BODY, INK, 10)
    y -= 23 * mm

    y -= 4 * mm
    wrap(c, MARGIN, y, "Потолок Sortformer — ровно четыре голоса. Пятый человек "
                       "у окна выводит модель за границу применимости: такие "
                       "куски надо помечать, а не делать вид, что разбор верен.",
         width, 8, BODY, MUTED, 10)

    footer(c, "RTF 0,09 измерен NVIDIA на RTX 6000 Ada; int4 — замер стороннего автора")


def main() -> int:
    register_fonts()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(OUT), pagesize=PAGE)
    c.setTitle("SkyNet Signal — как работает звуковой слой")
    for draw in (slide_pipeline, slide_mics, slide_hardware):
        draw(c)
        c.showPage()
    c.save()
    print("Готово: %s" % OUT)
    print("Три страницы A5 в высоту — открывается с телефона без масштаба.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
