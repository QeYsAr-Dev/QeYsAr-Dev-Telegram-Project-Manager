from __future__ import annotations

import csv
import io

import pytest

from bot.features.form_response_service import (
    build_form_responses_csv,
    paginate_responses,
)


def test_paginate_responses_returns_expected_page_and_count():
    records = [{"user_id": index} for index in range(7)]

    page, selected, total = paginate_responses(records, 1, 3)

    assert [item["user_id"] for item in page] == [3, 4, 5]
    assert selected == 1
    assert total == 3


def test_paginate_responses_clamps_out_of_range_page():
    records = [{"user_id": index} for index in range(4)]

    page, selected, total = paginate_responses(records, 99, 3)

    assert [item["user_id"] for item in page] == [3]
    assert selected == 1
    assert total == 2


def test_paginate_responses_handles_empty_records():
    page, selected, total = paginate_responses([], 0, 5)

    assert page == []
    assert selected == 0
    assert total == 1


def test_paginate_responses_ignores_non_mapping_records():
    page, selected, total = paginate_responses([None, {"user_id": 2}], 0, 5)

    assert page == [{"user_id": 2}]
    assert selected == 0
    assert total == 1


@pytest.mark.parametrize("page_size", [0, -1, 101, True])
def test_paginate_responses_rejects_invalid_page_size(page_size):
    with pytest.raises(ValueError):
        paginate_responses([], 0, page_size)


def test_csv_export_uses_utf8_bom_and_one_row_per_answer():
    payload = build_form_responses_csv(
        [
            {
                "user_id": 123,
                "submitted_at": "2026-12-18T12:00:00+00:00",
                "answers": [
                    {"question": "نام", "answer": "علی"},
                    {"question": "سن", "answer": "17"},
                ],
            }
        ]
    )

    assert payload.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(payload.decode("utf-8-sig"))))
    assert rows[0] == ["submitted_at", "user_id", "question", "answer"]
    assert rows[1][1:] == ["123", "نام", "علی"]
    assert rows[2][1:] == ["123", "سن", "17"]


def test_csv_export_neutralizes_spreadsheet_formulas():
    payload = build_form_responses_csv(
        [{"user_id": 1, "answers": [{"question": "q", "answer": "=WEBSERVICE(A1)"}]}]
    )

    rows = list(csv.reader(io.StringIO(payload.decode("utf-8-sig"))))
    assert rows[1][3] == "'=WEBSERVICE(A1)"


def test_csv_export_skips_malformed_answer_items():
    payload = build_form_responses_csv(
        [{"user_id": 1, "answers": [None, {"question": "q", "answer": "a"}]}]
    )
    rows = list(csv.reader(io.StringIO(payload.decode("utf-8-sig"))))
    assert len(rows) == 2
