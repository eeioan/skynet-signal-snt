# -*- coding: utf-8 -*-
"""Экспортирует реестр заявок из полного датасета панели.

Результат хранится одновременно в SQLite для операционной работы и в JS/JSON
для статической read-only вкладки сайта.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.service_requests import (  # noqa: E402
    ServiceRequest,
    extract_service_request,
    replace_service_requests,
)


def _from_dashboard_row(row: dict) -> ServiceRequest | None:
    return extract_service_request(
        shift={
            "date": row.get("date", ""),
            "village": row.get("village", ""),
            "manager": row.get("manager", ""),
        },
        visit={
            "visit_id": row["visit_id"],
            "manager": row.get("manager", ""),
            "started_at": row.get("started_at", ""),
            "turns": row.get("turns", []),
        },
        analysis={
            "visit_type": row.get("visit_type"),
            "outcome": {
                "label": row.get("outcome"),
                "evidence": row.get("outcome_evidence", []),
            },
        },
    )


def export_service_requests(dataset_path: str | Path, output_dir: str | Path) -> int:
    dataset = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    requests = [
        request
        for row in dataset.get("visits", [])
        if (request := _from_dashboard_row(row)) is not None
    ]
    requests.sort(key=lambda item: (item.date, item.started_at), reverse=True)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    payload = [item.to_dict() for item in requests]
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (output / "requests.json").write_text(text, encoding="utf-8")
    (output / "requests.js").write_text(
        "window.SIGNAL_APPLICATIONS = " + text + ";\n", encoding="utf-8"
    )
    replace_service_requests(output / "requests.sqlite3", requests)
    print("заявок %d -> %s" % (len(requests), output / "requests.sqlite3"))
    return len(requests)


def main() -> None:
    export_service_requests(
        ROOT / "site" / "data" / "dataset.json", ROOT / "site" / "data"
    )


if __name__ == "__main__":
    main()
