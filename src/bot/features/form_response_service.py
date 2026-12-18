from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from typing import Any


class FormResponseExportError(ValueError):
    """Raised when response data cannot be safely exported."""


def paginate_responses(
    records: Sequence[Mapping[str, Any]],
    page: int,
    page_size: int,
) -> tuple[list[Mapping[str, Any]], int, int]:
    """Return a bounded page, the normalized zero-based page, and page count."""
    if isinstance(page, bool) or not isinstance(page, int):
        raise ValueError("Page must be an integer.")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
        raise ValueError("Page size must be between 1 and 100.")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise TypeError("Response records must be a sequence.")

    valid_records = [record for record in records if isinstance(record, Mapping)]
    page_count = max(1, (len(valid_records) + page_size - 1) // page_size)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * page_size
    return valid_records[start : start + page_size], selected_page, page_count


def _csv_safe(value: Any) -> str:
    """Convert values to text and neutralize spreadsheet formula prefixes."""
    text = "" if value is None else str(value)
    probe = text.lstrip()
    if probe.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def build_form_responses_csv(records: Sequence[Mapping[str, Any]]) -> bytes:
    """Build an Excel-friendly UTF-8 CSV with one row per submitted answer."""
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise TypeError("Response records must be a sequence.")

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(("submitted_at", "user_id", "question", "answer"))

    for record in records:
        if not isinstance(record, Mapping):
            continue
        answers = record.get("answers", [])
        if not isinstance(answers, list):
            continue
        for answer in answers:
            if not isinstance(answer, Mapping):
                continue
            writer.writerow(
                (
                    _csv_safe(record.get("submitted_at")),
                    _csv_safe(record.get("user_id")),
                    _csv_safe(answer.get("question")),
                    _csv_safe(answer.get("answer")),
                )
            )

    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
