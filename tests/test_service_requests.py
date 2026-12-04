from __future__ import annotations

import json
import sqlite3

from core.service_requests import extract_service_request, replace_service_requests


def sample_visit():
    return {
        "visit_id": "shift-v01",
        "manager": "Мамедов",
        "started_at": "10:02",
        "turns": [
            {"idx": 0, "speaker": "manager", "text": "Как вас зовут?"},
            {"idx": 1, "speaker": "visitor", "text": "Зовите Михаил."},
            {"idx": 2, "speaker": "manager", "text": "Вы по какому адресу? Улица, участок?"},
            {"idx": 3, "speaker": "visitor", "text": "Еловая, 176-й участок, последний от колодца."},
            {"idx": 4, "speaker": "manager", "text": "Ставлю заявку на выезд, мастер проверит Wi-Fi."},
            {"idx": 5, "speaker": "visitor", "text": "+7 981 704-96-31."},
            {"idx": 6, "speaker": "manager", "text": "Обращение зарегистрировал, номер 4685. Мастер будет в четверг."},
        ],
    }


def test_extracts_customer_and_manager_commitment():
    request = extract_service_request(
        shift={"date": "2026-07-20", "village": "СНТ Бурмалдеевка"},
        visit=sample_visit(),
        analysis={
            "visit_type": "complaint_works_badly",
            "outcome": {"label": "ticket", "evidence": [6]},
        },
    )

    assert request is not None
    assert request.customer_name == "Михаил"
    assert request.address == "Еловая, 176-й участок, последний от колодца"
    assert request.phone == "+7 981 704-96-31"
    assert request.external_number == "4685"
    assert request.kind == "service"
    assert request.request == "Устранить проблемы с интернетом"
    assert request.status == "scheduled"
    assert "Мастер будет в четверг" in request.promise
    assert request.evidence_turns == (1, 3, 5, 6)


def test_ignores_visits_without_a_manager_commitment():
    request = extract_service_request(
        shift={"date": "2026-07-20", "village": "СНТ Бурмалдеевка"},
        visit=sample_visit(),
        analysis={
            "visit_type": "complaint_works_badly",
            "outcome": {"label": "churn_risk", "evidence": [4]},
        },
    )
    assert request is None


def test_extracts_address_when_customer_mentions_it_without_a_question():
    visit = sample_visit()
    visit["turns"] = [
        {"idx": 0, "speaker": "visitor", "text": "Это Ирина с Берёзовой, участок 11."},
        {"idx": 1, "speaker": "manager", "text": "Я перезвоню вам завтра."},
    ]
    request = extract_service_request(
        shift={"date": "2026-07-20", "village": "СНТ Бурмалдеевка"},
        visit=visit,
        analysis={
            "visit_type": "service_request",
            "outcome": {"label": "promised_callback", "evidence": [1]},
        },
    )
    assert request is not None
    assert request.address == "Берёзовой, участок 11"


def test_replaces_sqlite_registry(tmp_path):
    request = extract_service_request(
        shift={"date": "2026-07-20", "village": "СНТ Бурмалдеевка"},
        visit=sample_visit(),
        analysis={
            "visit_type": "complaint_works_badly",
            "outcome": {"label": "ticket", "evidence": [6]},
        },
    )
    database = tmp_path / "requests.sqlite3"
    replace_service_requests(database, [request])

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT customer_name, address, status, evidence_turns "
            "FROM service_requests"
        ).fetchone()

    assert row[:3] == (
        "Михаил",
        "Еловая, 176-й участок, последний от колодца",
        "scheduled",
    )
    assert json.loads(row[3]) == [1, 3, 5, 6]
