from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence


TRACKED_OUTCOMES = {
    "application": ("created", "Заявка оформлена"),
    "ticket": ("scheduled", "Назначено"),
    "promised_callback": ("callback", "Нужно связаться"),
    "resolved_onsite": ("completed", "Выполнено в офисе"),
}

REQUEST_LABELS = {
    "new_connection": "Подключить интернет",
    "referral_incoming": "Подключить интернет по рекомендации",
    "referral_outgoing": "Связаться с рекомендованным клиентом",
    "complaint_no_show": "Проверить сорванное подключение",
    "complaint_works_badly": "Устранить проблемы с интернетом",
    "complaint_no_master": "Организовать выезд мастера",
    "billing_question": "Разобраться со списаниями",
    "equipment_question": "Помочь с настройкой оборудования",
    "moved_in": "Подключить интернет по новому адресу",
    "cancel_threat": "Разобраться с отключением",
    "service_request": "Выполнить техобслуживание",
}

NAME_QUESTIONS = (
    re.compile(r"как вас зовут", re.I),
    re.compile(r"как к вам обращаться", re.I),
    re.compile(r"представьтесь", re.I),
)
ADDRESS_QUESTIONS = (
    re.compile(r"по какому адресу", re.I),
    re.compile(r"назовите адрес", re.I),
    re.compile(r"адрес.*(?:улиц|участ|дом)", re.I),
)
PHONE_RE = re.compile(
    r"(?:\+7|8)[\s(.-]*\d{3}[\s).-]*\d{3}[\s.-]*\d{2}[\s.-]*\d{2}"
)
ADDRESS_VALUE_RE = re.compile(
    r"((?:улица\s+)?[А-ЯЁ][а-яё]+(?:\s+проезд)?\s*,\s*"
    r"(?:(?:дом|участок)\s*\d+|\d+-й\s+участок)"
    r"(?:\s*,\s*[^.!?]+)?)",
    re.I,
)
NUMBER_PATTERNS = (
    re.compile(r"(?:заявк\w*|обращени\w*)\s*(?:№\s*|номер\w*\s*)?(\d{4,8})", re.I),
    re.compile(r"(?:заявк\w*|обращени\w*)[^.!?]{0,50}?номер\w*\s*(\d{4,8})", re.I),
)
PROMISE_RE = re.compile(
    r"заявк|обращени|мастер|подключ|набер|перезвон|позвон|настро|готово|решил",
    re.I,
)


@dataclass(frozen=True)
class ServiceRequest:
    request_id: str
    visit_id: str
    date: str
    started_at: str
    village: str
    manager: str
    customer_name: str
    address: str
    phone: str
    external_number: str
    kind: str
    kind_label: str
    request: str
    promise: str
    status: str
    status_label: str
    evidence_turns: tuple[int, ...]

    def to_dict(self) -> dict:
        value = asdict(self)
        value["evidence_turns"] = list(self.evidence_turns)
        return value


def _next_customer_turn(
    turns: Sequence[Mapping], question_patterns: Sequence[re.Pattern]
) -> tuple[str, int | None]:
    for position, turn in enumerate(turns):
        if turn.get("speaker") != "manager":
            continue
        if not any(pattern.search(str(turn.get("text", ""))) for pattern in question_patterns):
            continue
        for answer in turns[position + 1 :]:
            if answer.get("speaker") in {"visitor", "companion"}:
                return str(answer.get("text", "")).strip(), answer.get("idx")
            if answer.get("speaker") == "manager":
                break
    return "", None


def _clean_name(value: str) -> str:
    value = re.sub(r"^(?:зовите|меня зовут)\s+", "", value.strip(), flags=re.I)
    value = re.sub(r",?\s*можно просто по имени\.?$", "", value, flags=re.I)
    return value.strip(" .,;:—-")


def _find_phone(turns: Sequence[Mapping]) -> tuple[str, int | None]:
    for turn in turns:
        if turn.get("speaker") not in {"visitor", "companion"}:
            continue
        match = PHONE_RE.search(str(turn.get("text", "")))
        if match:
            return re.sub(r"\s+", " ", match.group(0)).strip(), turn.get("idx")
    return "", None


def _find_address(turns: Sequence[Mapping]) -> tuple[str, int | None]:
    answer, turn_index = _next_customer_turn(turns, ADDRESS_QUESTIONS)
    if answer:
        return answer, turn_index
    for turn in turns:
        if turn.get("speaker") not in {"visitor", "companion"}:
            continue
        match = ADDRESS_VALUE_RE.search(str(turn.get("text", "")))
        if match:
            return match.group(1), turn.get("idx")
    return "", None


def _find_external_number(turns: Sequence[Mapping]) -> tuple[str, int | None]:
    for turn in reversed(turns):
        text = str(turn.get("text", ""))
        for pattern in NUMBER_PATTERNS:
            match = pattern.search(text)
            if match:
                return match.group(1), turn.get("idx")
    return "", None


def _kind(visit_type: str | None, outcome: str) -> tuple[str, str]:
    if outcome == "promised_callback":
        return "callback", "Перезвонить"
    if visit_type in {"new_connection", "referral_incoming", "moved_in"}:
        return "connection", "Подключение"
    if visit_type == "referral_outgoing":
        return "referral", "Рекомендация"
    if visit_type == "equipment_question":
        return "setup", "Настройка"
    if visit_type == "billing_question":
        return "billing", "Списания"
    if visit_type == "cancel_threat":
        return "retention", "Отключение"
    return "service", "Выезд мастера"


def _promise(turns: Sequence[Mapping], evidence: Sequence[int]) -> tuple[str, list[int]]:
    by_index = {turn.get("idx"): turn for turn in turns}
    selected = [
        by_index[index]
        for index in evidence
        if index in by_index and by_index[index].get("speaker") == "manager"
    ]
    if not selected:
        selected = [
            turn for turn in turns
            if turn.get("speaker") == "manager"
            and PROMISE_RE.search(str(turn.get("text", "")))
        ][-2:]
    return " ".join(str(turn.get("text", "")).strip() for turn in selected), [
        int(turn["idx"]) for turn in selected if turn.get("idx") is not None
    ]


def extract_service_request(
    *, shift: Mapping, visit: Mapping, analysis: Mapping
) -> ServiceRequest | None:
    """Return one manager-facing request card, or None for visits without work."""
    outcome = analysis.get("outcome", {}).get("label")
    if outcome not in TRACKED_OUTCOMES:
        return None

    turns = list(visit.get("turns", []))
    name, name_turn = _next_customer_turn(turns, NAME_QUESTIONS)
    address, address_turn = _find_address(turns)
    phone, phone_turn = _find_phone(turns)
    external_number, number_turn = _find_external_number(turns)
    outcome_evidence = analysis.get("outcome", {}).get("evidence", [])
    promise, promise_turns = _promise(turns, outcome_evidence)
    visit_type = analysis.get("visit_type")
    kind, kind_label = _kind(visit_type, outcome)
    status, status_label = TRACKED_OUTCOMES[outcome]
    evidence = {
        turn for turn in (name_turn, address_turn, phone_turn, number_turn, *promise_turns)
        if turn is not None
    }

    return ServiceRequest(
        request_id=str(visit["visit_id"]),
        visit_id=str(visit["visit_id"]),
        date=str(shift.get("date", "")),
        started_at=str(visit.get("started_at") or ""),
        village=str(shift.get("village") or "Не указан"),
        manager=str(visit.get("manager") or shift.get("manager") or "Не указан"),
        customer_name=_clean_name(name),
        address=address.strip(" ."),
        phone=phone,
        external_number=external_number,
        kind=kind,
        kind_label=kind_label,
        request=REQUEST_LABELS.get(visit_type, "Выполнить обещанное клиенту"),
        promise=promise,
        status=status,
        status_label=status_label,
        evidence_turns=tuple(sorted(evidence)),
    )


def replace_service_requests(path: str | Path, requests: Iterable[ServiceRequest]) -> None:
    """Atomically replace the derived request registry in a SQLite database."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = list(requests)
    connection = sqlite3.connect(target)
    try:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS service_requests (
                    request_id TEXT PRIMARY KEY,
                    visit_id TEXT NOT NULL UNIQUE,
                    date TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    village TEXT NOT NULL,
                    manager TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    address TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    external_number TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    kind_label TEXT NOT NULL,
                    request TEXT NOT NULL,
                    promise TEXT NOT NULL,
                    status TEXT NOT NULL,
                    status_label TEXT NOT NULL,
                    evidence_turns TEXT NOT NULL
                )
                """
            )
            connection.execute("DELETE FROM service_requests")
            connection.executemany(
                """INSERT INTO service_requests VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )""",
                [
                    (
                        item.request_id, item.visit_id, item.date, item.started_at,
                        item.village, item.manager, item.customer_name, item.address,
                        item.phone, item.external_number, item.kind, item.kind_label,
                        item.request, item.promise, item.status, item.status_label,
                        json.dumps(item.evidence_turns),
                    )
                    for item in rows
                ],
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_requests_village_date "
                "ON service_requests(village, date DESC, started_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_requests_status ON service_requests(status)"
            )
    finally:
        connection.close()
