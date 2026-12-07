# -*- coding: utf-8 -*-
"""Учебные смены за ноябрь-декабрь: то, что пришло в панель ПОСЛЕ обучающего
датасета.

    python tools/make_demo_inbox.py

Зачем отдельно от `site/data/dataset.js`. В обучающем датасете 408 консультаций,
на них считается качество разбора, и подмешивать туда выдуманные руками
диалоги нельзя — поедут метрики. Эти смены живут отдельным файлом и в панели
подписаны как загруженные, а не учебные.

Что здесь намеренно построено:

* две заявки от 30 ноября, по которым через неделю, 7 декабря, те же люди
  приходят с претензией «мастера не было». Связываются они по телефону и
  адресу — в обучающем датасете адреса не повторяются ни разу, поэтому
  показать эту историю на нём невозможно;
* визит, где человек прямо просит мастера, а заявку никто не завёл, — это
  «косяк» в кабинете менеджера;
* два файла-примера для окна импорта: сырая расшифровка голоса и уже
  разобранная выгрузка.

Файлы на выходе:

    site/data/inbox.json / inbox.js        — загруженные смены (в панели сразу)
    site/data/import-sample-asr.json       — пример: после расшифровки голоса
    site/data/import-sample-analysis.json  — пример: после разбора агентом
"""
from __future__ import annotations

import datetime as dt
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "data"

MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря")
WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница",
            "суббота", "воскресенье")
ROLES = {"manager": "Менеджер", "visitor": "Посетитель",
         "companion": "Пришёл вместе", "bystander": "Голос из очереди"}
MOOD = {"frustrated": "раздражён", "resigned": "махнул рукой",
        "chatty": "разговорчив", "satisfied": "доволен", "calm": "спокоен",
        "angry": "зол", "anxious": "встревожен", "grateful": "благодарен"}
VISIT_TYPES = {
    "service_request": "Заявка на техобслуживание — повреждён кабель или оборудование. Абонент доволен и ничего не покупает",
    "new_connection": "Новое подключение, пришёл сам",
    "small_talk": "Зашёл поговорить не по делу",
    "billing_question": "Вопрос по списаниям, в том числе за зиму",
    "complaint_works_badly": "Подключили, но работает плохо",
    "complaint_no_show": "Оформил заявку, монтажник не приехал",
    "complaint_no_master": "Звонил в поддержку, мастера обещали и не прислали",
    "equipment_question": "Вопрос по оборудованию, роутеру или терминалу",
    "referral_incoming": "Пришёл по рекомендации соседа",
    "referral_outgoing": "Действующий абонент хвалит и рекомендует соседа",
}
OUTCOMES = {
    "application": "Оформлена заявка на подключение",
    "ticket": "Зарегистрировано обращение или вызов мастера",
    "resolved_onsite": "Вопрос решён на месте",
    "promised_callback": "Обещали перезвонить, контакт взят",
    "thinking": "Ушёл подумать",
    "churn_risk": "Ушёл недовольным, риск отключения",
    "no_business": "Разговор не по делу, ничего не оформлялось",
}
STEPS = {
    "greeting": "Приветствие и представление", "identify": "Имя посетителя",
    "account_check": "Проверка в системе", "problem": "Суть обращения",
    "needs": "Выявление потребностей", "address": "Адрес подключения",
    "contact": "Контакт для обратной связи", "offer": "Конкретное предложение",
    "cost_clarity": "Прозрачная стоимость", "subscription": "Абонемент для сезонности",
    "objection": "Работа с возражением", "ticket": "Регистрация заявки",
    "summary": "Итог и следующий шаг", "wrap_offtopic": "Разговор не по делу",
    "referral_capture": "Реферальный контакт",
}
REQUEST_KINDS = {
    "service": "Выезд мастера", "connection": "Подключение",
    "setup": "Настройка", "callback": "Перезвонить", "billing": "Списания",
    "retention": "Отключение", "referral": "Рекомендация",
}
REQUEST_STATUS = {
    "created": "Заявка оформлена", "scheduled": "Назначено",
    "callback": "Нужно связаться", "completed": "Выполнено в офисе",
}


def d(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def date_label(value: str) -> str:
    day = d(value)
    return "%d %s" % (day.day, MONTHS[day.month - 1])


# --------------------------------------------------------------------------
# Смены. Реплики написаны руками: это витрина сценария, а не выборка модели.
# --------------------------------------------------------------------------

SHIFTS = [
    # ---------------- 30 ноября, Кукуево ---------------------------------
    dict(shift="kukuevo-2026-11-30", village="СНТ Кукуево", coverage="full",
         date="2026-11-30", manager="Орлов", visits=[

        dict(at="10:12", visit_type="service_request", outcome="ticket",
             bucket="handled", done_steps=8,
             mood=("calm", "satisfied", "improved", [1, 14],
                   "Пришёл спокойно, ушёл довольным: услышал номер заявки и срок (14)."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet. Проходите, чем помочь?"),
                 ("visitor", "Здравствуйте. У меня кабель от столба к дому провис, зимой оборвёт."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Белов Сергей."),
                 ("manager", "Адрес подключения назовите."),
                 ("visitor", "Садовая, дом 14."),
                 ("manager", "Телефон для связи?"),
                 ("visitor", "+7 911 240-11-08."),
                 ("manager", "Нашёл вас, тариф Кантри. Провис на всём пролёте или у дома?"),
                 ("visitor", "На всём пролёте, метра полтора просел."),
                 ("manager", "Понял. Такое натягивают с автовышкой, сам не поправлю."),
                 ("visitor", "А долго ждать?"),
                 ("manager", "Регламент — два рабочих дня."),
                 ("manager", "Оформляю обращение 5102, мастер приедет до второго декабря, позвонит за час."),
                 ("visitor", "Хорошо, записал. Спасибо."),
             ],
             gaps=[("offer", "partial", "Сезонный абонемент не предложен, хотя абонент зимует в посёлке (9).", [9])],
             request=dict(number="5102", kind="service", customer="Белов Сергей",
                          address="Садовая, дом 14", phone="+7 911 240-11-08",
                          request="Натянуть провисший кабель от столба к дому",
                          promise="Обращение 5102, мастер до второго декабря, позвонит за час.",
                          status="scheduled", closed_at="2026-12-03",
                          evidence=[1, 3, 5, 7, 13, 14])),

        dict(at="10:48", visit_type="new_connection", outcome="application",
             bucket="sold", done_steps=9,
             mood=("anxious", "satisfied", "improved", [1, 16],
                   "Боялась, что зимой не подключат; успокоилась, когда назвали дату (16)."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet."),
                 ("visitor", "Здравствуйте. Нам бы интернет, дом новый. Зимой вообще подключаете?"),
                 ("manager", "Подключаем круглый год. Как вас зовут?"),
                 ("visitor", "Гуреева Ольга."),
                 ("manager", "Адрес?"),
                 ("visitor", "Луговая, 8-й участок."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 921 318-44-02."),
                 ("manager", "По Кукуеву есть оптика. Тариф Кантри: 250 мегабит, 2800 в месяц."),
                 ("visitor", "А дешевле никак?"),
                 ("manager", "Есть абонемент на 90 дней — 1600 в месяц, 4800 разом."),
                 ("visitor", "А подключение сколько?"),
                 ("manager", "При абонементе от 90 дней — 1000 рублей."),
                 ("visitor", "Тогда берём на 90 дней."),
                 ("manager", "Роутер входит в тариф, установка и настройка тоже."),
                 ("manager", "Заявка 5103, монтажники приедут седьмого декабря, с утра позвонят."),
                 ("visitor", "Отлично, ждём."),
             ],
             gaps=[],
             request=dict(number="5103", kind="connection", customer="Гуреева Ольга",
                          address="Луговая, 8-й участок", phone="+7 921 318-44-02",
                          request="Подключить интернет в новом доме",
                          promise="Заявка 5103, тариф Кантри с абонементом на 90 дней, монтаж седьмого декабря.",
                          status="created", evidence=[3, 5, 7, 12, 15])),

        dict(at="11:20", visit_type="small_talk", outcome="no_business",
             bucket="noise", done_steps=2,
             mood=("chatty", "calm", "stable", [1, 8], "Зашла поговорить, ушла спокойно."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "А вы тут до скольки сидите? Я мимо шла."),
                 ("manager", "До шести, по понедельникам и четвергам."),
                 ("visitor", "А дорогу-то к правлению чистить будут?"),
                 ("manager", "Это не к нам, это в правление."),
                 ("visitor", "Да я знаю. Просто спросила."),
                 ("manager", "Если по интернету что — заходите."),
                 ("visitor", "Зайду, зайду. Пойду я."),
             ],
             gaps=[]),

        dict(at="12:05", visit_type="service_request", outcome="ticket",
             bucket="handled", done_steps=7,
             mood=("frustrated", "calm", "improved", [1, 13],
                   "Пришёл раздражённым из-за второго обрыва за осень, успокоился после обещания (13)."),
             overreach=("unrealistic_promise",
                        "Обещано «завтра с утра» (13), хотя регламент — два рабочих дня, и наряд на завтра не подтверждён.",
                        [13]),
             turns=[
                 ("manager", "Здравствуйте, SkyNet."),
                 ("visitor", "Опять у меня связи нет. Второй раз за осень."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Тихонов Игорь."),
                 ("manager", "Адрес?"),
                 ("visitor", "Озёрная, дом 3."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 911 265-77-31."),
                 ("manager", "Вижу вас. Терминал моргает или совсем не горит?"),
                 ("visitor", "Совсем потух, вчера вечером."),
                 ("manager", "Похоже на обрыв на вводе."),
                 ("visitor", "И сколько ждать теперь?"),
                 ("manager", "Завтра с утра мастер подъедет, обращение 5104."),
                 ("visitor", "Ну хорошо, жду с утра."),
             ],
             gaps=[("cost_clarity", "missed", "Не сказано, что выезд по гарантии бесплатный — человек ушёл с вопросом в голове.", [12]),
                   ("summary", "partial", "Итог проговорён без даты: «завтра с утра» вместо конкретного числа (13).", [13])],
             request=dict(number="5104", kind="service", customer="Тихонов Игорь",
                          address="Озёрная, дом 3", phone="+7 911 265-77-31",
                          request="Восстановить связь, похоже на обрыв на вводе",
                          promise="Обращение 5104, мастер завтра с утра.",
                          status="scheduled", closed_at="2026-12-02",
                          evidence=[1, 3, 5, 7, 12, 13])),

        dict(at="14:30", visit_type="billing_question", outcome="resolved_onsite",
             bucket="clean", done_steps=8,
             mood=("frustrated", "grateful", "improved", [1, 11],
                   "Пришла с подозрением на лишнее списание, ушла с благодарностью (11)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "С меня за ноябрь списали больше обычного. За что?"),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Крылова Нина Петровна."),
                 ("manager", "Телефон, по которому найду договор?"),
                 ("visitor", "+7 911 299-05-17."),
                 ("manager", "Вижу. У вас закончился абонемент на 90 дней, с ноября тариф по базовой цене."),
                 ("visitor", "А почему никто не предупредил?"),
                 ("manager", "Уведомление уходит смс за три дня, но могло не дойти."),
                 ("manager", "Могу продлить абонемент: 90 дней — 1600 в месяц вместо 2800."),
                 ("visitor", "Продлевайте. Спасибо, что объяснили."),
                 ("manager", "Продлил с сегодняшнего дня, перерасчёт за ноябрь придёт в декабре."),
             ],
             gaps=[]),

        dict(at="16:10", visit_type="complaint_works_badly", outcome="churn_risk",
             bucket="failed", done_steps=4,
             mood=("frustrated", "angry", "worsened", [1, 9, 12],
                   "Разговор испортила реплика 9: менеджер свёл всё к старому роутеру, не выслушав."),
             overreach=("blame_client",
                        "Вина переложена на оборудование клиента (9) до всякой диагностики.",
                        [9]),
             turns=[
                 ("manager", "Слушаю."),
                 ("visitor", "У меня вечерами интернет пропадает, каждый день часов с семи."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Савельев Андрей, Полевая, дом 21."),
                 ("manager", "Вечером у всех нагрузка, это нормально."),
                 ("visitor", "Это не нагрузка, он полностью отваливается минут на сорок."),
                 ("manager", "Роутер у вас какой?"),
                 ("visitor", "Ваш же, вы и ставили два года назад."),
                 ("manager", "Ну вот он и старый, меняйте — и всё заработает."),
                 ("visitor", "То есть мастера не будет?"),
                 ("manager", "Можете купить новый роутер, 3500."),
                 ("visitor", "Понятно. Всего доброго."),
             ],
             gaps=[("problem", "missed", "Суть не выяснена: ни одного вопроса про время, длительность и индикаторы (5).", [5]),
                   ("ticket", "missed", "Человек прямо просил мастера (10), заявка не заведена.", [10]),
                   ("contact", "missed", "Телефон не взят, перезвонить некому.", [4]),
                   ("summary", "missed", "Итог не проговорён, человек ушёл ни с чем (12).", [12])]),
    ]),

    # ---------------- 1 декабря, Дуплино ---------------------------------
    dict(shift="duplino-2026-12-01", village="СНТ Дуплино", coverage="partial",
         date="2026-12-01", manager="Зотова", visits=[

        dict(at="10:05", visit_type="complaint_no_master", outcome="ticket",
             bucket="handled", done_steps=8,
             mood=("frustrated", "calm", "improved", [1, 13], "Успокоился, когда услышал номер и дату (13)."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet, Зотова."),
                 ("visitor", "Я в поддержку звонил дважды, мастера обещали — и тишина."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Пахомов Виктор."),
                 ("manager", "Адрес?"),
                 ("visitor", "Берёзовая, 12-й участок."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 921 344-18-70."),
                 ("manager", "Вижу два обращения, оба закрыты без выезда. Это наша ошибка."),
                 ("visitor", "И что теперь?"),
                 ("manager", "Что именно не работает сейчас?"),
                 ("visitor", "Скорость как через соломинку, вечером вообще никак."),
                 ("manager", "Завожу обращение 5108 с пометкой «повторное», мастер до третьего декабря."),
                 ("visitor", "Вот теперь верю. Спасибо."),
             ],
             gaps=[("cost_clarity", "partial", "Не сказано, что повторный выезд бесплатный (13).", [13])],
             request=dict(number="5108", kind="service", customer="Пахомов Виктор",
                          address="Берёзовая, 12-й участок", phone="+7 921 344-18-70",
                          request="Повторный выезд: скорость падает, вечером связи нет",
                          promise="Обращение 5108 с пометкой «повторное», мастер до третьего декабря.",
                          status="scheduled", evidence=[3, 5, 7, 11, 13])),

        dict(at="11:40", visit_type="small_talk", outcome="no_business",
             bucket="noise", done_steps=2,
             mood=("chatty", "chatty", "stable", [1], "Зашёл переждать дождь."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "Можно у вас переждать? Льёт как из ведра."),
                 ("manager", "Конечно, садитесь."),
                 ("visitor", "У вас тут тепло. А вы каждый вторник тут?"),
                 ("manager", "По вторникам и пятницам."),
                 ("visitor", "Ну, спасибо. Побежал."),
             ],
             gaps=[]),

        dict(at="13:15", visit_type="equipment_question", outcome="resolved_onsite",
             bucket="clean", done_steps=7,
             mood=("anxious", "satisfied", "improved", [1, 10], "Ушла с настроенным телефоном в руках (10)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "Внук уехал, а вайфай на телефоне не ловит в дальней комнате."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Савина Галина Ивановна."),
                 ("manager", "Роутер где стоит?"),
                 ("visitor", "В прихожей, на полке у двери."),
                 ("manager", "Дом большой? Сколько комнат от него до дальней?"),
                 ("visitor", "Две, и печка между ними."),
                 ("manager", "Печка и глушит. Проще всего переставить роутер в комнату посередине."),
                 ("manager", "Показал на телефоне, где смотреть уровень сигнала. Если не поможет — есть mesh, 4500 за точку."),
                 ("visitor", "Спасибо, попробую переставить."),
             ],
             gaps=[]),

        dict(at="15:50", visit_type="referral_incoming", outcome="application",
             bucket="sold", done_steps=9,
             mood=("calm", "satisfied", "improved", [1, 12], "Пришёл по совету соседа, ушёл с датой монтажа (12)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "Мне сосед сказал, у вас интернет нормальный. Хочу так же."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Демидов Пётр."),
                 ("manager", "Адрес?"),
                 ("visitor", "Берёзовая, 15-й участок."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 911 270-66-24."),
                 ("manager", "По Дуплину оптика есть не везде, но ваша улица в зоне."),
                 ("manager", "Кантри: 250 мегабит, 2800. Абонемент на 180 дней — 1500 в месяц."),
                 ("visitor", "Давайте на 180."),
                 ("manager", "Заявка 5109, монтаж до восьмого декабря, позвонят накануне."),
             ],
             gaps=[("referral_capture", "partial", "Не записан сосед-рекомендатель, бонус ему не начислить (2).", [2])],
             request=dict(number="5109", kind="connection", customer="Демидов Пётр",
                          address="Берёзовая, 15-й участок", phone="+7 911 270-66-24",
                          request="Подключить интернет по рекомендации соседа",
                          promise="Заявка 5109, абонемент на 180 дней, монтаж до восьмого декабря.",
                          status="created", evidence=[3, 5, 7, 11])),
    ]),

    # ---------------- 3 декабря, Бурмалдеевка ----------------------------
    dict(shift="burmaldeevka-2026-12-03", village="СНТ Бурмалдеевка",
         coverage="vyborgsky", date="2026-12-03", manager="Мамедов", visits=[

        dict(at="10:30", visit_type="service_request", outcome="ticket",
             bucket="handled", done_steps=8,
             mood=("calm", "calm", "stable", [1, 12], "Ровный деловой разговор."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet."),
                 ("visitor", "Здравствуйте. Снегом ветку на провод уронило, провод надорван."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Назаров Юрий."),
                 ("manager", "Адрес?"),
                 ("visitor", "Еловая, 41-й участок."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 911 233-90-12."),
                 ("manager", "Связь сейчас есть?"),
                 ("visitor", "Есть, но мигает. Боюсь, оборвётся совсем."),
                 ("manager", "Правильно пришли заранее."),
                 ("manager", "Обращение 5112, мастер до пятого декабря, замена пролёта."),
                 ("visitor", "Спасибо."),
             ],
             gaps=[("subscription", "missed", "Абонемент не предложен, хотя абонент зимует (10).", [10])],
             request=dict(number="5112", kind="service", customer="Назаров Юрий",
                          address="Еловая, 41-й участок", phone="+7 911 233-90-12",
                          request="Заменить надорванный пролёт после падения ветки",
                          promise="Обращение 5112, мастер до пятого декабря.",
                          status="scheduled", evidence=[3, 5, 7, 12])),

        dict(at="11:55", visit_type="new_connection", outcome="thinking",
             bucket="undersold", done_steps=6,
             mood=("calm", "calm", "stable", [1, 11], "Ушёл думать, цена подключения в Выборгском районе смутила (9)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "Сколько стоит провести интернет?"),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Федотов Илья."),
                 ("manager", "Адрес?"),
                 ("visitor", "Сосновая, 7-й участок."),
                 ("manager", "Кантри Pro у нас тут 500 мегабит, 3800 в месяц."),
                 ("visitor", "А провести сколько?"),
                 ("manager", "В Выборгском районе подключение 5000."),
                 ("visitor", "Ого. Я подумаю."),
                 ("visitor", "Спасибо, зайду."),
             ],
             gaps=[("contact", "missed", "Телефон не взят, вернуть разговор нечем (10).", [10]),
                   ("objection", "missed", "Возражение по цене не отработано, альтернатив не предложено (9).", [9]),
                   ("subscription", "missed", "Абонемент, который снижает платёж вдвое, не назван.", [9])]),

        dict(at="14:20", visit_type="small_talk", outcome="no_business",
             bucket="noise", done_steps=2,
             mood=("chatty", "calm", "stable", [1], "Разговор про урожай."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "А я картошку выкопал наконец. Четыре мешка."),
                 ("manager", "Богато."),
                 ("visitor", "Это при такой-то осени. Ну ладно, пошёл."),
             ],
             gaps=[]),

        dict(at="16:40", visit_type="billing_question", outcome="promised_callback",
             bucket="handled", done_steps=7,
             mood=("frustrated", "calm", "improved", [1, 11], "Согласился ждать звонка после проверки (11)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "За октябрь списали дважды. Деньги верните."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Ильина Марина."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 921 301-55-48."),
                 ("manager", "Вижу два списания в один день. Похоже на сбой платёжного шлюза."),
                 ("visitor", "Мне всё равно, чей сбой."),
                 ("manager", "Понимаю. Отправляю в бухгалтерию на проверку."),
                 ("manager", "Обращение 5113, перезвоню сам до восьмого декабря с ответом."),
                 ("visitor", "Буду ждать."),
             ],
             gaps=[],
             request=dict(number="5113", kind="billing", customer="Ильина Марина",
                          address="", phone="+7 921 301-55-48",
                          request="Вернуть двойное списание за октябрь",
                          promise="Обращение 5113, перезвонит сам до восьмого декабря.",
                          status="callback", evidence=[3, 5, 9, 10])),
    ]),

    # ---------------- 7 декабря, Кукуево: неделя спустя -------------------
    dict(shift="kukuevo-2026-12-07", village="СНТ Кукуево", coverage="full",
         date="2026-12-07", manager="Орлов", visits=[

        dict(at="10:08", visit_type="complaint_no_show", outcome="ticket",
             bucket="handled", done_steps=7,
             mood=("angry", "resigned", "worsened", [1, 3, 14],
                   "Пришёл злым: неделю назад обещали мастера за два дня (3). Ушёл, махнув рукой, — обещание то же самое (14)."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet."),
                 ("visitor", "Здравствуйте. Я неделю назад у вас был, Белов, Садовая 14."),
                 ("visitor", "Мне обещали мастера за два рабочих дня. Сегодня понедельник. Где мастер?"),
                 ("manager", "Сейчас посмотрю. Телефон тот же, +7 911 240-11-08?"),
                 ("visitor", "Тот же."),
                 ("manager", "Вижу обращение 5102, оно закрыто третьего декабря."),
                 ("visitor", "Как закрыто? Ко мне никто не приезжал."),
                 ("manager", "В системе стоит «выполнено»."),
                 ("visitor", "Я всю неделю дома сижу, у меня кабель как висел, так и висит."),
                 ("manager", "Понял вас. Значит, закрыли, не выехав."),
                 ("visitor", "И что мне с этим делать?"),
                 ("manager", "Завожу новое обращение, 5120, с пометкой «повторное, закрыто без выезда»."),
                 ("visitor", "Мне это уже говорили."),
                 ("manager", "В этот раз поставлю контроль на себя, позвоню девятого сам."),
                 ("visitor", "Ладно. Посмотрим."),
             ],
             gaps=[("cost_clarity", "missed", "Не сказано, что повторный выезд бесплатный (12).", [12]),
                   ("summary", "partial", "Названо обращение, но не названа дата выезда — только дата звонка (14).", [14])],
             request=dict(number="5120", kind="service", customer="Белов Сергей",
                          address="Садовая, дом 14", phone="+7 911 240-11-08",
                          request="Повторно: кабель так и провисает, прошлое обращение закрыли без выезда",
                          promise="Обращение 5120, пометка «повторное», контроль на менеджере, звонок девятого декабря.",
                          status="scheduled", evidence=[1, 2, 5, 8, 11, 13])),

        dict(at="10:52", visit_type="complaint_no_show", outcome="churn_risk",
             bucket="failed", done_steps=4,
             mood=("angry", "angry", "worsened", [1, 2, 11],
                   "Пришёл злым из-за невыполненного «завтра с утра» (2) и ушёл злым: ему снова не назвали ни номера, ни срока (11)."),
             overreach=("rude_brushoff",
                        "Посетителя отослали звонить в поддержку (9), хотя он пришёл именно потому, что поддержка не помогла.",
                        [9]),
             turns=[
                 ("manager", "Слушаю."),
                 ("visitor", "Тихонов, Озёрная 3. Мне ровно неделю назад здесь сказали: мастер завтра с утра."),
                 ("visitor", "Сегодня опять понедельник. Интернета нет с тех пор."),
                 ("manager", "Обращение какое было?"),
                 ("visitor", "5104, я записал."),
                 ("manager", "Вижу, закрыто."),
                 ("visitor", "Кем закрыто? Ко мне не приезжали."),
                 ("manager", "Не могу сказать, это монтажники закрывают."),
                 ("manager", "Позвоните в поддержку, там разберутся быстрее."),
                 ("visitor", "Я уже неделю без интернета и звоню вам в третий раз."),
                 ("visitor", "Ну и работайте так дальше. Отключайте меня, я к другим пойду."),
             ],
             gaps=[("problem", "missed", "Не уточнено, что именно не работает сейчас (6).", [6]),
                   ("ticket", "missed", "Новое обращение не заведено, хотя старое закрыто без выезда (8).", [8]),
                   ("objection", "missed", "Прямая угроза уйти (11) осталась без ответа.", [11]),
                   ("summary", "missed", "Итога нет, человек ушёл в никуда (11).", [11])]),

        dict(at="12:30", visit_type="new_connection", outcome="application",
             bucket="sold", done_steps=9,
             mood=("calm", "satisfied", "improved", [1, 13], "Ушёл с датой монтажа (13)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "Купил дом на Хвойной, нужен интернет."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Рогов Денис."),
                 ("manager", "Адрес?"),
                 ("visitor", "Хвойная, дом 6."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 911 288-01-39."),
                 ("manager", "Кантри: 250 мегабит, 2800 в месяц, роутер и настройка в тарифе."),
                 ("visitor", "Я тут круглый год, можно подешевле?"),
                 ("manager", "Абонемент на 365 дней — 1400 в месяц, подключение 1000."),
                 ("visitor", "Беру годовой."),
                 ("manager", "Заявка 5121, монтаж до одиннадцатого декабря."),
             ],
             gaps=[],
             request=dict(number="5121", kind="connection", customer="Рогов Денис",
                          address="Хвойная, дом 6", phone="+7 911 288-01-39",
                          request="Подключить интернет в купленном доме",
                          promise="Заявка 5121, годовой абонемент, монтаж до одиннадцатого декабря.",
                          status="created", evidence=[3, 5, 7, 11, 12])),

        dict(at="13:10", visit_type="small_talk", outcome="no_business",
             bucket="noise", done_steps=2,
             mood=("chatty", "chatty", "stable", [1], "Зашёл спросить про соседа."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "А Петровичу с Хвойной вы интернет уже провели?"),
                 ("manager", "Про чужие договоры не расскажу."),
                 ("visitor", "Да я так, по-соседски. Ну ладно."),
             ],
             gaps=[]),

        dict(at="15:25", visit_type="service_request", outcome="ticket",
             bucket="handled", done_steps=8,
             mood=("calm", "satisfied", "improved", [1, 11], "Ушла с номером и датой (11)."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "У нас терминал пищит и лампочка красная."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Ковалёва Анна."),
                 ("manager", "Адрес?"),
                 ("visitor", "Садовая, дом 29."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 921 356-12-90."),
                 ("manager", "Красная лампочка — нет сигнала по оптике. Сам не починится."),
                 ("manager", "Обращение 5122, мастер до девятого декабря, выезд по гарантии бесплатный."),
                 ("visitor", "Спасибо, ждём."),
             ],
             gaps=[],
             request=dict(number="5122", kind="service", customer="Ковалёва Анна",
                          address="Садовая, дом 29", phone="+7 921 356-12-90",
                          request="Терминал пищит, красная лампочка — нет сигнала",
                          promise="Обращение 5122, мастер до девятого декабря, выезд бесплатный.",
                          status="scheduled", evidence=[3, 5, 7, 10])),

        dict(at="16:48", visit_type="referral_outgoing", outcome="promised_callback",
             bucket="handled", done_steps=7,
             mood=("satisfied", "satisfied", "stable", [1, 9], "Доволен и рекомендует соседа."),
             turns=[
                 ("manager", "Здравствуйте."),
                 ("visitor", "У меня всё работает, спасибо. Я вот соседу вашему телефон дал."),
                 ("manager", "Спасибо. Как его зовут и где он?"),
                 ("visitor", "Сомов Андрей, Хвойная, 11-й участок."),
                 ("manager", "Телефон его есть?"),
                 ("visitor", "+7 911 244-70-55, он разрешил дать."),
                 ("manager", "Записал. Ваш телефон для бонуса?"),
                 ("visitor", "+7 921 310-80-02."),
                 ("manager", "Обращение 5123, свяжусь с ним до девятого декабря."),
             ],
             gaps=[],
             request=dict(number="5123", kind="referral", customer="Сомов Андрей",
                          address="Хвойная, 11-й участок", phone="+7 911 244-70-55",
                          request="Связаться с рекомендованным соседом",
                          promise="Обращение 5123, звонок до девятого декабря.",
                          status="callback", evidence=[3, 5, 8])),
    ]),
]


# --------------------------------------------------------------------------
# Сборка записей панели
# --------------------------------------------------------------------------

def build_visit(shift: dict, index: int, spec: dict) -> dict:
    visit_id = "%s-v%02d" % (shift["shift"], index)
    day = d(shift["date"])
    turns = [
        {"idx": i, "speaker": speaker, "role": ROLES[speaker], "text": text}
        for i, (speaker, text) in enumerate(spec["turns"])
    ]
    mood = None
    mood_label = ""
    if spec.get("mood"):
        at_start, at_end, trend, evidence, why = spec["mood"]
        mood = {"at_start": at_start, "at_end": at_end, "trend": trend,
                "why": why, "evidence": list(evidence)}
        mood_label = "%s → %s" % (MOOD[at_start], MOOD[at_end])
    overreach = None
    if spec.get("overreach"):
        kind, why, evidence = spec["overreach"]
        overreach = {"kind": kind, "why": why, "evidence": list(evidence)}
    gaps = [
        {"step_id": step, "name": STEPS[step], "status": status,
         "comment": comment, "evidence": list(evidence)}
        for step, status, comment, evidence in spec.get("gaps", [])
    ]
    return {
        "visit_id": visit_id,
        "shift_id": shift["shift"],
        "village": shift["village"],
        "coverage": shift["coverage"],
        "date": shift["date"],
        "date_label": date_label(shift["date"]),
        "weekday": day.weekday(),
        "weekday_label": WEEKDAYS[day.weekday()],
        "started_at": spec["at"],
        "manager": shift["manager"],
        "speakers": sorted({t["speaker"] for t in turns}),
        "turns": turns,
        "analyzed": True,
        "visit_type": spec["visit_type"],
        "visit_type_label": VISIT_TYPES[spec["visit_type"]],
        "confidence": spec.get("confidence", "high"),
        "outcome": spec["outcome"],
        "outcome_label": OUTCOMES[spec["outcome"]],
        "outcome_evidence": list(spec.get("outcome_evidence", [len(turns) - 1])),
        "bucket": spec["bucket"],
        "gaps": gaps,
        "done_steps": spec.get("done_steps", 0),
        "refusal_reasons": [],
        "break_point": None,
        "facts": [],
        "overreach": overreach,
        "mood": mood,
        "mood_label": mood_label,
        "source": "inbox",
    }


def build_request(shift: dict, visit: dict, spec: dict) -> dict:
    request = spec["request"]
    return {
        "request_id": visit["visit_id"],
        "visit_id": visit["visit_id"],
        "date": shift["date"],
        "started_at": spec["at"],
        "village": shift["village"],
        "manager": shift["manager"],
        "customer_name": request["customer"],
        "address": request["address"],
        "phone": request["phone"],
        "external_number": request["number"],
        "kind": request["kind"],
        "kind_label": REQUEST_KINDS[request["kind"]],
        "request": request["request"],
        "promise": request["promise"],
        "status": request["status"],
        "status_label": REQUEST_STATUS[request["status"]],
        # Дата, когда заявку закрыли в системе. У двух заявок она стоит, хотя
        # мастер не выезжал: на этом построена история с претензией.
        "closed_at": request.get("closed_at", ""),
        "closed_by": "монтажный участок" if request.get("closed_at") else "",
        "evidence_turns": list(request["evidence"]),
    }


def build() -> tuple[list[dict], list[dict]]:
    visits: list[dict] = []
    requests: list[dict] = []
    for shift in SHIFTS:
        for index, spec in enumerate(shift["visits"], start=1):
            visit = build_visit(shift, index, spec)
            visits.append(visit)
            if spec.get("request"):
                requests.append(build_request(shift, visit, spec))
    return visits, requests


# --------------------------------------------------------------------------
# Примеры для окна импорта
# --------------------------------------------------------------------------

ASR_SAMPLE = dict(
    shift="duplino-2026-12-08", village="СНТ Дуплино", coverage="partial",
    date="2026-12-08", manager="Зотова", visits=[
        dict(at="10:15", turns=[
            ("manager", "Здравствуйте, SkyNet."),
            ("visitor", "Здравствуйте. У нас свет мигал всю ночь, а теперь интернета нет."),
            ("manager", "Как вас зовут?"),
            ("visitor", "Лапшина Вера."),
            ("manager", "Адрес и телефон?"),
            ("visitor", "Берёзовая, дом 4, +7 911 252-63-18."),
            ("manager", "Терминал какие лампочки показывает?"),
            ("visitor", "Одна красная, остальные потухли."),
            ("manager", "Обращение 5131, мастер до десятого декабря."),
            ("visitor", "Спасибо."),
        ]),
        dict(at="11:30", turns=[
            ("manager", "Здравствуйте."),
            ("visitor", "А вы тут и зимой работаете? Я думал, закрылись."),
            ("manager", "Работаем, по вторникам и пятницам."),
            ("visitor", "Ну хорошо. Пойду."),
        ]),
        dict(at="13:45", turns=[
            ("manager", "Здравствуйте."),
            ("visitor", "Хочу интернет, но только на лето. Зимой нас тут нет."),
            ("manager", "Как вас зовут?"),
            ("visitor", "Орехова Татьяна."),
            ("manager", "Есть абонемент на 90 дней, как раз на сезон: 1600 в месяц."),
            ("visitor", "А потом он сам отключится?"),
            ("manager", "Потом тариф станет базовым, 2800, если не продлить."),
            ("visitor", "Я подумаю, посоветуюсь с мужем."),
        ]),
        dict(at="15:20", turns=[
            ("manager", "Слушаю."),
            ("visitor", "Мне нужен мастер, антенну на крыше задело."),
            ("manager", "Это не к нам, мы интернет, а не телевидение."),
            ("visitor", "Так у меня телевидение по вашему кабелю идёт."),
            ("manager", "Всё равно звоните в поддержку."),
            ("visitor", "Понятно."),
        ]),
    ])

ANALYSIS_SAMPLE_SHIFT = dict(
    shift="kukuevo-2026-12-10", village="СНТ Кукуево", coverage="full",
    date="2026-12-10", manager="Зотова", visits=[
        dict(at="10:20", visit_type="service_request", outcome="ticket",
             bucket="handled", done_steps=8,
             mood=("calm", "satisfied", "improved", [1, 10], "Ушла с номером и датой (10)."),
             turns=[
                 ("manager", "Здравствуйте, SkyNet."),
                 ("visitor", "У нас кабель по земле лежит после ремонта дороги."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Юдина Светлана."),
                 ("manager", "Адрес?"),
                 ("visitor", "Луговая, дом 2."),
                 ("manager", "Телефон?"),
                 ("visitor", "+7 911 261-44-73."),
                 ("manager", "Связь есть, но кабель надо поднять. Это плановый выезд."),
                 ("manager", "Обращение 5140, мастер до двенадцатого декабря."),
                 ("visitor", "Спасибо."),
             ],
             gaps=[],
             request=dict(number="5140", kind="service", customer="Юдина Светлана",
                          address="Луговая, дом 2", phone="+7 911 261-44-73",
                          request="Поднять кабель, лежащий на земле после ремонта дороги",
                          promise="Обращение 5140, мастер до двенадцатого декабря.",
                          status="scheduled", evidence=[3, 5, 7, 10])),
        dict(at="12:00", visit_type="complaint_works_badly", outcome="churn_risk",
             bucket="failed", done_steps=4,
             mood=("frustrated", "angry", "worsened", [1, 8],
                   "Ушёл злым: вместо разбора предложили купить роутер (7)."),
             overreach=("upsell_unasked",
                        "Предложена покупка роутера (7) после того, как человек сказал, что ему нужен мастер.",
                        [7]),
             turns=[
                 ("manager", "Слушаю."),
                 ("visitor", "Интернет рвётся каждый вечер, уже месяц."),
                 ("manager", "Как вас зовут?"),
                 ("visitor", "Горелов Максим, Полевая, дом 8."),
                 ("manager", "Вечером нагрузка, это везде так."),
                 ("visitor", "Мне нужен мастер, а не объяснения."),
                 ("manager", "Могу предложить mesh за 4500, будет стабильнее."),
                 ("visitor", "То есть заявки не будет. Ясно."),
             ],
             gaps=[("problem", "missed", "Суть не выяснена ни одним вопросом (5).", [5]),
                   ("ticket", "missed", "Человек прямо просил мастера (6), заявка не заведена.", [6]),
                   ("contact", "missed", "Телефон не взят (4).", [4]),
                   ("summary", "missed", "Итог не проговорён (8).", [8])]),
    ])


def asr_payload(shift: dict) -> dict:
    """Формат, в котором разговоры выходят после расшифровки голоса."""
    visits = []
    for index, spec in enumerate(shift["visits"], start=1):
        visits.append({
            "visit_id": "%s-v%02d" % (shift["shift"], index),
            "shift_id": shift["shift"],
            "manager": shift["manager"],
            "started_at": spec["at"],
            "speakers": sorted({speaker for speaker, _ in spec["turns"]}),
            "turns": [
                {"idx": i, "speaker": speaker, "text": text}
                for i, (speaker, text) in enumerate(spec["turns"])
            ],
        })
    return {
        "format": "skynet-signal/conversations",
        "version": 1,
        "source": "asr",
        "shifts": [{
            "shift_id": shift["shift"],
            "village": shift["village"],
            "coverage": shift["coverage"],
            "date": shift["date"],
            "manager": shift["manager"],
            "recording": {"started_at": "09:00", "duration_s": 32400},
            "visits": visits,
        }],
    }


def analysis_payload(shift: dict) -> dict:
    """Формат, в котором разговоры выходят после разбора агентом."""
    visits, requests = [], []
    for index, spec in enumerate(shift["visits"], start=1):
        visit = build_visit(shift, index, spec)
        visits.append(visit)
        if spec.get("request"):
            requests.append(build_request(shift, visit, spec))
    return {
        "format": "skynet-signal/analysis",
        "version": 1,
        "visits": visits,
        "requests": requests,
    }


def write_json(path: Path, payload) -> None:
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    print("%-42s %7.1f КБ" % (path.name, path.stat().st_size / 1024))


def main() -> None:
    visits, requests = build()
    inbox = {
        "generated_at": dt.datetime.now().replace(microsecond=0).isoformat(),
        "note": "Смены, загруженные в панель после обучающего датасета.",
        "visits": visits,
        "requests": requests,
    }
    write_json(OUT / "inbox.json", inbox)
    with io.open(OUT / "inbox.js", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("window.SIGNAL_INBOX = ")
        json.dump(inbox, handle, ensure_ascii=False)
        handle.write(";\n")
    print("%-42s %7.1f КБ" % ("inbox.js", (OUT / "inbox.js").stat().st_size / 1024))

    write_json(OUT / "import-sample-asr.json", asr_payload(ASR_SAMPLE))
    write_json(OUT / "import-sample-analysis.json", analysis_payload(ANALYSIS_SAMPLE_SHIFT))

    print("смен %d, визитов %d, заявок %d" % (len(SHIFTS), len(visits), len(requests)))


if __name__ == "__main__":
    main()
