# -*- coding: utf-8 -*-
"""Скрипт обслуживания должен ходить из панели к агенту и обратно без потерь.

Панель показывает слабые места по тому же файлу, с которым агент сверяет
разговоры. Если выгрузка и загрузка расходятся хотя бы на один шаг, панель
начнёт рассказывать про один скрипт, а разбор считаться по другому — и
заметить это будет нечем.
"""

from __future__ import annotations

import json

import pytest
import yaml

from core.data import load_script
from tools.export_script import FORMAT, to_payload
from tools.import_script import ScriptError, render, to_yaml_script


@pytest.fixture(scope="module")
def payload() -> dict:
    return to_payload(load_script())


def test_выгрузка_подписана_и_содержит_все_этапы(payload: dict) -> None:
    script = load_script()

    assert payload["format"] == FORMAT
    assert [s["id"] for s in payload["stages"]] == [s["id"] for s in script["stages"]]
    assert payload["visit_types"] == script["visit_types"]
    assert payload["deviations"] == script["deviations"]


def test_возражения_переживают_выгрузку(payload: dict) -> None:
    objection = next(s for s in payload["stages"] if s["id"] == "objection")

    assert len(objection["objections"]) >= 5
    assert all(o["trigger"] and o["answer"] for o in objection["objections"])


def test_круг_панель_агент_не_теряет_ни_одного_шага(payload: dict) -> None:
    previous = load_script()
    restored = to_yaml_script(json.loads(json.dumps(payload)), previous)

    assert [s["id"] for s in restored["stages"]] == [s["id"] for s in previous["stages"]]
    for before, after in zip(previous["stages"], restored["stages"]):
        assert after["name"] == before["name"]
        assert after["must"] == before["must"]
        assert after["applies_to"] == before["applies_to"]
        assert after["phrases"] == before["phrases"]
    assert restored["visit_types"] == previous["visit_types"]
    assert restored["statuses"] == previous["statuses"]


def test_записанный_yaml_читается_обратно(payload: dict) -> None:
    text = render(to_yaml_script(payload, load_script()), "script.json")
    again = yaml.safe_load(text)

    assert text.startswith("#"), "без шапки непонятно, откуда взялся файл"
    assert [s["id"] for s in again["stages"]] == [s["id"] for s in payload["stages"]]


def test_чужой_скрипт_не_обнуляет_таксономии() -> None:
    """Заказчик присылает этапы, а типы визитов и отклонения остаются наши:
    иначе разбор перестанет попадать в разметку."""
    previous = load_script()
    restored = to_yaml_script({
        "format": FORMAT,
        "stages": [{"id": "greeting", "name": "Приветствие", "must": "Поздоровался"}],
    }, previous)

    assert len(restored["stages"]) == 1
    assert restored["stages"][0]["applies_to"] == ["all_business"]
    assert restored["visit_types"] == previous["visit_types"]
    assert restored["outcomes"] == previous["outcomes"]


@pytest.mark.parametrize("payload, piece", [
    ({"format": "sales/script", "stages": [{"id": "x"}]}, "format"),
    ({"format": FORMAT, "stages": []}, "этап"),
    ({"format": FORMAT, "stages": [{"name": "Без id"}]}, "id"),
    ({"format": FORMAT, "stages": [{"id": "a"}, {"id": "a"}]}, "дважды"),
])
def test_битый_скрипт_отклоняется_с_понятным_текстом(payload: dict, piece: str) -> None:
    with pytest.raises(ScriptError) as error:
        to_yaml_script(payload, load_script())

    assert piece in str(error.value)
