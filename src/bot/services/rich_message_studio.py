from __future__ import annotations

import contextlib
import html
import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from aiogram.types import (
    CopyTextButton,
    DisabledButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    LoginUrl,
)

DEFAULT_STUDIO_FILE = Path("data/rich_message_studio.json")
MAX_STUDIO_BLOCKS = 30
MAX_STUDIO_BUTTONS = 10
# Keep the owner editor below Telegram's practical inline-keyboard button ceiling.
MAX_OWNER_STUDIO_BUTTONS = 50
MAX_BLOCK_TEXT = 5000
MAX_MESSAGE_CHARS = 32768
MAX_TEXT_RUNS = 100
MAX_LIST_ITEMS = 50
MAX_LIST_DEPTH = 4
MAX_LIST_ITEM_TEXT = 500
MAX_DETAILS_SUMMARY = 120
MAX_DETAILS_BODY = 5000
MAX_TABLE_ROWS = 50
MAX_TABLE_COLUMNS = 20
MAX_TABLE_CELLS = 300
MAX_TABLE_CELL_TEXT = 1000
MAX_TABLE_CAPTION = 200
MAX_MATH_EXPRESSION_CHARS = 2048
ALLOWED_BLOCK_TYPES = frozenset(
    {
        "paragraph", "heading", "quote", "code", "footer", "divider", "link",
        "list", "details", "table", "math",
    }
)
ALLOWED_TEXT_STYLES = frozenset(
    {"bold", "italic", "underline", "strikethrough", "mark", "subscript", "superscript", "spoiler"}
)
TEXT_STYLE_HTML_TAGS = {
    "bold": "b",
    "italic": "i",
    "underline": "u",
    "strikethrough": "s",
    "mark": "mark",
    "subscript": "sub",
    "superscript": "sup",
    "spoiler": "tg-spoiler",
}
ALLOWED_BUTTON_STYLES = frozenset({None, "primary", "success", "danger"})
ALLOWED_STUDIO_BUTTON_TYPES = frozenset(
    {"url", "callback", "login_url", "inline_query", "copy_text"}
)
MAX_CALLBACK_DATA_BYTES = 64
MAX_BUTTON_COPY_TEXT = 256
MAX_INLINE_QUERY_CHARS = 256
ALLOWED_URL_SCHEMES = frozenset({"http", "https", "tg"})
TEMPLATE_CATEGORIES = frozenset(
    {"general", "announce", "marketing", "product", "education", "support", "news", "other"}
)
TEMPLATE_SORTS = frozenset({"newest", "oldest", "name"})
TEMPLATE_EXPORT_FORMAT = "qbutton-template"
TEMPLATE_EXPORT_VERSION = 1
MAX_TEMPLATE_EXPORT_BYTES = 256 * 1024
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class RichMessageStudioError(RuntimeError):
    """Base error for Rich Message Studio storage and editing."""


class RichMessageDraftNotFound(RichMessageStudioError):
    """A draft or template is missing or belongs to another user."""


class RichMessageStudioLimitError(RichMessageStudioError):
    """The active Q Diamond plan does not allow the requested operation."""


def _validate_user_id(user_id: int) -> None:
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("A positive Telegram user ID is required.")


def _validate_title(title: str) -> str:
    if not isinstance(title, str):
        raise TypeError("Title must be text.")
    value = title.strip()
    if not 2 <= len(value) <= 80:
        raise ValueError("Title must contain between 2 and 80 characters.")
    return value


def validate_studio_url(url: str) -> str:
    if not isinstance(url, str):
        raise TypeError("URL must be text.")
    value = url.strip()
    if not value or len(value) > 2048:
        raise ValueError("Only valid HTTP, HTTPS, or Telegram links are supported.")
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
    except ValueError as exc:
        raise ValueError("The destination URL is malformed.") from exc
    if scheme not in ALLOWED_URL_SCHEMES or not parsed.netloc:
        raise ValueError("Only valid HTTP, HTTPS, or Telegram links are supported.")
    if scheme in {"http", "https"} and not hostname:
        raise ValueError("The link must contain a valid host name.")
    return value


def validate_studio_button(button: dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy URL buttons and validate one Telegram inline button action."""
    if not isinstance(button, dict):
        raise TypeError("A message button must be an object.")

    allowed_keys = {
        "text", "type", "url", "callback_data", "switch_inline_query", "copy_text",
        "style", "disabled", "request_write_access",
    }
    if set(button) - allowed_keys:
        raise ValueError("The message button contains unsupported fields.")

    title = button.get("text")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 64:
        raise ValueError("Button title must contain 1–64 characters.")
    title = title.strip()

    button_type = button.get("type", "url")
    if not isinstance(button_type, str) or button_type not in ALLOWED_STUDIO_BUTTON_TYPES:
        raise ValueError("Unsupported message button type.")

    style = button.get("style")
    if style is not None and (
        not isinstance(style, str) or style not in ALLOWED_BUTTON_STYLES
    ):
        raise ValueError("Unsupported button style.")

    expected_payload_key = {
        "url": "url",
        "login_url": "url",
        "callback": "callback_data",
        "inline_query": "switch_inline_query",
        "copy_text": "copy_text",
    }[button_type]
    payload_keys = {"url", "callback_data", "switch_inline_query", "copy_text"}
    unexpected_payloads = payload_keys.intersection(button) - {expected_payload_key}
    if unexpected_payloads:
        raise ValueError("A button must contain exactly one action payload.")
    if "request_write_access" in button and button_type != "login_url":
        raise ValueError("Write-access options are only available for Login URL buttons.")

    disabled = button.get("disabled", False)
    if not isinstance(disabled, bool):
        raise TypeError("Button disabled state must be a boolean.")

    normalized: dict[str, Any] = {
        "text": title,
        "type": button_type,
        "style": style,
        "disabled": disabled,
    }

    if button_type == "url":
        normalized["url"] = validate_studio_url(button.get("url"))
    elif button_type == "login_url":
        url = validate_studio_url(button.get("url"))
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https":
            raise ValueError("Telegram Login URL must use HTTPS.")
        normalized["url"] = url
        request_write_access = button.get("request_write_access", False)
        if not isinstance(request_write_access, bool):
            raise TypeError("Login write-access request must be a boolean.")
        normalized["request_write_access"] = request_write_access
    elif button_type == "callback":
        callback_data = button.get("callback_data")
        if not isinstance(callback_data, str) or not callback_data:
            raise ValueError("Callback data must contain 1–64 UTF-8 bytes.")
        try:
            callback_bytes = callback_data.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Callback data must be valid UTF-8 text.") from exc
        if len(callback_bytes) > MAX_CALLBACK_DATA_BYTES:
            raise ValueError("Callback data cannot exceed 64 UTF-8 bytes.")
        normalized["callback_data"] = callback_data
    elif button_type == "inline_query":
        query = button.get("switch_inline_query", "")
        if not isinstance(query, str) or len(query) > MAX_INLINE_QUERY_CHARS:
            raise ValueError(
                f"Inline query must contain at most {MAX_INLINE_QUERY_CHARS} characters."
            )
        normalized["switch_inline_query"] = query
    elif button_type == "copy_text":
        copy_text = button.get("copy_text")
        if not isinstance(copy_text, str) or not 1 <= len(copy_text) <= MAX_BUTTON_COPY_TEXT:
            raise ValueError(
                f"Copied text must contain 1–{MAX_BUTTON_COPY_TEXT} characters."
            )
        normalized["copy_text"] = copy_text

    return normalized


def validate_studio_run(run: dict[str, Any]) -> dict[str, Any]:
    """Validate one plain-text segment and its selected visual formatting."""
    if not isinstance(run, dict):
        raise TypeError("A formatted text segment must be an object.")
    text = run.get("text")
    if not isinstance(text, str):
        raise TypeError("Formatted segment text must be a string.")
    if not text.strip() or len(text) > MAX_BLOCK_TEXT:
        raise ValueError(f"Formatted segment text must contain 1–{MAX_BLOCK_TEXT} characters.")

    raw_styles = run.get("styles", [])
    if not isinstance(raw_styles, list):
        raise TypeError("Formatted segment styles must be a list.")
    if len(raw_styles) > len(ALLOWED_TEXT_STYLES):
        raise ValueError("Too many formatting styles were selected.")

    styles: list[str] = []
    for style in raw_styles:
        if not isinstance(style, str) or style not in ALLOWED_TEXT_STYLES:
            raise ValueError("Unsupported text formatting style.")
        if style not in styles:
            styles.append(style)
    if "subscript" in styles and "superscript" in styles:
        raise ValueError("Subscript and superscript cannot be applied together.")

    normalized: dict[str, Any] = {"text": text, "styles": styles}
    if "url" in run:
        if set(styles) & {"mark", "subscript", "superscript"}:
            raise ValueError(
                "Inline links can be combined with bold, italic, underline, "
                "strikethrough, and spoiler formatting only."
            )
        normalized["url"] = validate_studio_url(run["url"])
    return normalized


def _validate_list_items(
    raw_items: Any,
    list_style: str,
    *,
    depth: int = 0,
    total: list[int] | None = None,
) -> list[dict[str, Any]]:
    if total is None:
        total = [0]
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("A list must contain at least one item.")
    if depth >= MAX_LIST_DEPTH and any(
        isinstance(item, dict) and item.get("children") for item in raw_items
    ):
        raise ValueError(f"Lists cannot exceed {MAX_LIST_DEPTH} nesting levels.")

    normalized: list[dict[str, Any]] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            raise TypeError("Every list item must be an object.")
        text = raw_item.get("text")
        if not isinstance(text, str):
            raise TypeError("List item text must be a string.")
        text = text.strip()
        if not text or len(text) > MAX_LIST_ITEM_TEXT:
            raise ValueError(
                f"List item text must contain 1–{MAX_LIST_ITEM_TEXT} characters."
            )
        total[0] += 1
        if total[0] > MAX_LIST_ITEMS:
            raise RichMessageStudioLimitError(
                f"A list cannot contain more than {MAX_LIST_ITEMS} items."
            )

        item: dict[str, Any] = {"text": text}
        checked = raw_item.get("checked", False)
        if list_style == "checklist":
            if not isinstance(checked, bool):
                raise TypeError("Checklist state must be a boolean.")
            item["checked"] = checked
        elif "checked" in raw_item:
            raise ValueError("Checkbox state is only supported in checklist blocks.")

        children = raw_item.get("children")
        if children is not None:
            if depth + 1 >= MAX_LIST_DEPTH and children:
                raise ValueError(f"Lists cannot exceed {MAX_LIST_DEPTH} nesting levels.")
            item["children"] = _validate_list_items(
                children, list_style, depth=depth + 1, total=total
            )
        normalized.append(item)
    return normalized


def parse_studio_list_text(raw_text: str, list_style: str) -> list[dict[str, Any]]:
    """Parse one-item-per-line input; two leading spaces create a nested item."""
    if not isinstance(raw_text, str):
        raise TypeError("List content must be text.")
    if list_style not in {"bullet", "ordered", "checklist"}:
        raise ValueError("Unsupported list style.")
    if not raw_text.strip() or len(raw_text) > MAX_MESSAGE_CHARS:
        raise ValueError("List content is empty or too long.")

    root: list[dict[str, Any]] = []
    parent_lists: list[list[dict[str, Any]]] = [root]
    total = 0
    for raw_line in raw_text.splitlines():
        if not raw_line.strip():
            continue
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip())]:
            raise ValueError("Use two spaces, not tabs, to indent nested list items.")
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent % 2:
            raise ValueError("Nested list items must use indentation in pairs of two spaces.")
        depth = indent // 2
        if depth >= MAX_LIST_DEPTH:
            raise ValueError(f"Lists cannot exceed {MAX_LIST_DEPTH} nesting levels.")
        if depth > len(parent_lists) - 1:
            raise ValueError("A nested list item must follow a parent item.")
        parent_lists = parent_lists[: depth + 1]
        text = raw_line[indent:].strip()
        checked = False
        if list_style == "checklist":
            match = re.match(r"^\[([ xX])\]\s*(.+)$", text)
            if match:
                checked = match.group(1).lower() == "x"
                text = match.group(2).strip()
        elif list_style == "ordered":
            text = re.sub(r"^\d+[.)]\s+", "", text)
        else:
            text = re.sub(r"^[-*+]\s+", "", text)
        if not text:
            raise ValueError("List items cannot be empty.")
        total += 1
        if total > MAX_LIST_ITEMS:
            raise RichMessageStudioLimitError(
                f"A list cannot contain more than {MAX_LIST_ITEMS} items."
            )
        item: dict[str, Any] = {"text": text}
        if list_style == "checklist":
            item["checked"] = checked
        item["children"] = []
        parent_lists[-1].append(item)
        parent_lists.append(item["children"])

    def clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in items:
            normalized_item = {key: value for key, value in item.items() if key != "children"}
            if item["children"]:
                normalized_item["children"] = clean(item["children"])
            result.append(normalized_item)
        return result

    return _validate_list_items(clean(root), list_style)


def _empty_studio_table_cell() -> dict[str, Any]:
    return {
        "text": "",
        "is_header": False,
        "colspan": 1,
        "rowspan": 1,
        "align": "left",
        "valign": "middle",
    }


def parse_studio_table_text(value: str) -> dict[str, Any]:
    """Parse a simple plain-text grid: one row per line, cells separated by |."""
    if not isinstance(value, str):
        raise TypeError("Table content must be text.")
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    if not lines:
        raise ValueError("Send at least one table row.")
    parsed_rows = []
    for line in lines:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) > 1 and not parts[0] and line.lstrip().startswith("|"):
            parts = parts[1:]
        if len(parts) > 1 and not parts[-1] and line.rstrip().endswith("|"):
            parts = parts[:-1]
        if not parts:
            raise ValueError("Every table row must contain at least one cell.")
        parsed_rows.append(parts)
    width = len(parsed_rows[0])
    if any(len(row) != width for row in parsed_rows):
        raise ValueError("Every table row must contain the same number of cells.")
    if not 1 <= width <= MAX_TABLE_COLUMNS:
        raise RichMessageStudioLimitError(
            f"A table can contain up to {MAX_TABLE_COLUMNS} columns."
        )
    if len(parsed_rows) > MAX_TABLE_ROWS:
        raise RichMessageStudioLimitError(
            f"A table can contain up to {MAX_TABLE_ROWS} rows."
        )
    return {
        "type": "table",
        "columns": width,
        "rows": [
            [
                {
                    **_empty_studio_table_cell(),
                    "text": text,
                    "is_header": row_index == 0,
                }
                for text in row
            ]
            for row_index, row in enumerate(parsed_rows)
        ],
        "is_bordered": True,
        "is_striped": False,
        "is_compact": False,
    }


def _validate_studio_table(block: dict[str, Any]) -> dict[str, Any]:
    raw_rows = block.get("rows")
    columns = block.get("columns")
    if isinstance(columns, bool) or not isinstance(columns, int):
        raise TypeError("Table column count must be an integer.")
    if not 1 <= columns <= MAX_TABLE_COLUMNS:
        raise RichMessageStudioLimitError(
            f"A table must contain 1–{MAX_TABLE_COLUMNS} columns."
        )
    if not isinstance(raw_rows, list) or not 1 <= len(raw_rows) <= MAX_TABLE_ROWS:
        raise RichMessageStudioLimitError(
            f"A table must contain 1–{MAX_TABLE_ROWS} rows."
        )
    if len(raw_rows) * columns > MAX_TABLE_CELLS:
        raise RichMessageStudioLimitError(
            f"A table cannot contain more than {MAX_TABLE_CELLS} cells."
        )

    normalized_rows: list[list[dict[str, Any]]] = []
    for row in raw_rows:
        if not isinstance(row, list) or len(row) != columns:
            raise ValueError("Every table row must match the configured column count.")
        normalized_row: list[dict[str, Any]] = []
        for raw_cell in row:
            if not isinstance(raw_cell, dict):
                raise TypeError("Every table cell must be an object.")
            text = raw_cell.get("text", "")
            if not isinstance(text, str):
                raise TypeError("Table cell text must be a string.")
            text = text.strip()
            if len(text) > MAX_TABLE_CELL_TEXT:
                raise ValueError(
                    f"Table cell text cannot exceed {MAX_TABLE_CELL_TEXT} characters."
                )
            is_header = raw_cell.get("is_header", False)
            if not isinstance(is_header, bool):
                raise TypeError("Table header-cell state must be a boolean.")
            colspan = raw_cell.get("colspan", 1)
            rowspan = raw_cell.get("rowspan", 1)
            if isinstance(colspan, bool) or not isinstance(colspan, int):
                raise TypeError("Table column span must be an integer.")
            if isinstance(rowspan, bool) or not isinstance(rowspan, int):
                raise TypeError("Table row span must be an integer.")
            if not 1 <= colspan <= columns or not 1 <= rowspan <= len(raw_rows):
                raise ValueError("Table cell spans are outside the allowed range.")
            align = raw_cell.get("align", "left")
            valign = raw_cell.get("valign", "middle")
            if align not in {"left", "center", "right"}:
                raise ValueError("Table alignment must be left, center, or right.")
            if valign not in {"top", "middle", "bottom"}:
                raise ValueError("Table vertical alignment must be top, middle, or bottom.")
            normalized_row.append(
                {
                    "text": text,
                    "is_header": is_header,
                    "colspan": colspan,
                    "rowspan": rowspan,
                    "align": align,
                    "valign": valign,
                }
            )
        normalized_rows.append(normalized_row)

    # Validate spans against a logical rectangular grid. Covered cells must remain
    # empty placeholders so no user-entered cell data is silently discarded.
    occupied = [[False] * columns for _ in raw_rows]
    for row_index, row in enumerate(normalized_rows):
        for column_index, cell in enumerate(row):
            if occupied[row_index][column_index]:
                if (
                    cell["text"]
                    or cell["is_header"]
                    or cell["colspan"] != 1
                    or cell["rowspan"] != 1
                    or cell["align"] != "left"
                    or cell["valign"] != "middle"
                ):
                    raise ValueError(
                        "A cell covered by a span must be empty and use default formatting."
                    )
                continue
            column_end = column_index + cell["colspan"]
            row_end = row_index + cell["rowspan"]
            if column_end > columns or row_end > len(raw_rows):
                raise ValueError("A table cell span cannot extend beyond the table grid.")
            for covered_row in range(row_index, row_end):
                for covered_column in range(column_index, column_end):
                    if occupied[covered_row][covered_column]:
                        raise ValueError("Table cell spans cannot overlap.")
                    occupied[covered_row][covered_column] = True

    caption = block.get("caption", "")
    if caption is None:
        caption = ""
    if not isinstance(caption, str):
        raise TypeError("Table caption must be text.")
    caption = caption.strip()
    if len(caption) > MAX_TABLE_CAPTION:
        raise ValueError(f"Table caption cannot exceed {MAX_TABLE_CAPTION} characters.")

    settings: dict[str, bool] = {}
    for key, default in (
        ("is_bordered", True),
        ("is_striped", False),
        ("is_compact", False),
    ):
        value = block.get(key, default)
        if not isinstance(value, bool):
            raise TypeError(f"Table setting {key} must be a boolean.")
        settings[key] = value

    result: dict[str, Any] = {
        "type": "table",
        "columns": columns,
        "rows": normalized_rows,
        **settings,
    }
    if caption:
        result["caption"] = caption
    return result


def validate_studio_math_expression(expression: str, mode: str = "block") -> str:
    """Validate plain LaTeX source before embedding it in Telegram Rich HTML."""
    if not isinstance(expression, str):
        raise TypeError("Mathematical expression must be text.")
    value = expression.strip().replace("\r\n", "\n").replace("\r", "\n")
    if not value or len(value) > MAX_MATH_EXPRESSION_CHARS:
        raise ValueError(
            f"A mathematical expression must contain 1–{MAX_MATH_EXPRESSION_CHARS} characters."
        )
    if mode not in {"inline", "block"}:
        raise ValueError("Math mode must be inline or block.")
    if mode == "inline" and "\n" in value:
        raise ValueError("Inline formulas must be entered on a single line.")
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise ValueError("Mathematical expressions cannot contain control characters.")

    depth = 0
    backslashes = 0
    for char in value:
        if char == "\\":
            backslashes += 1
            continue
        escaped = backslashes % 2 == 1
        backslashes = 0
        if not escaped and char == "{":
            depth += 1
        elif not escaped and char == "}":
            depth -= 1
            if depth < 0:
                raise ValueError("Mathematical expression contains an unmatched closing brace.")
    if depth:
        raise ValueError("Mathematical expression contains an unclosed brace.")
    return value


def validate_studio_block(block: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(block, dict):
        raise TypeError("A message block must be an object.")
    block_type = block.get("type")
    if not isinstance(block_type, str) or block_type not in ALLOWED_BLOCK_TYPES:
        raise ValueError("Unsupported message block type.")
    if block_type == "divider":
        return {"type": "divider"}
    if block_type == "list":
        list_style = block.get("list_style")
        if list_style not in {"bullet", "ordered", "checklist"}:
            raise ValueError("Unsupported list style.")
        result: dict[str, Any] = {
            "type": "list",
            "list_style": list_style,
            "items": _validate_list_items(block.get("items"), list_style),
        }
        if list_style == "ordered":
            ordered_type = block.get("ordered_type", "1")
            if ordered_type not in {"1", "a", "A", "i", "I"}:
                raise ValueError("Unsupported ordered-list numbering style.")
            start = block.get("start", 1)
            if isinstance(start, bool) or not isinstance(start, int) or not 1 <= start <= 9999:
                raise ValueError("Ordered-list start must be between 1 and 9999.")
            result["ordered_type"] = ordered_type
            result["start"] = start
        return result

    if block_type == "table":
        return _validate_studio_table(block)

    if block_type == "math":
        mode = block.get("math_mode", "block")
        expression = validate_studio_math_expression(block.get("expression"), mode)
        return {"type": "math", "math_mode": mode, "expression": expression}

    if block_type == "details":
        summary = block.get("summary")
        body = block.get("body")
        is_open = block.get("is_open", False)
        if not isinstance(summary, str):
            raise TypeError("Details summary must be text.")
        summary = summary.strip()
        if not summary or len(summary) > MAX_DETAILS_SUMMARY:
            raise ValueError(
                f"Details summary must contain 1–{MAX_DETAILS_SUMMARY} characters."
            )
        if not isinstance(body, str):
            raise TypeError("Details content must be text.")
        body = body.strip()
        if not body or len(body) > MAX_DETAILS_BODY:
            raise ValueError(f"Details content must contain 1–{MAX_DETAILS_BODY} characters.")
        if not isinstance(is_open, bool):
            raise TypeError("Details initial open state must be a boolean.")
        return {
            "type": "details",
            "summary": summary,
            "body": body,
            "is_open": is_open,
        }

    result: dict[str, Any] = {"type": block_type}
    if block_type in {"paragraph", "heading", "footer"} and "runs" in block:
        raw_runs = block.get("runs")
        if not isinstance(raw_runs, list) or not 1 <= len(raw_runs) <= MAX_TEXT_RUNS:
            raise ValueError(f"A formatted block must contain 1–{MAX_TEXT_RUNS} text segments.")
        runs = [validate_studio_run(run) for run in raw_runs]
        if sum(len(run["text"]) for run in runs) > MAX_BLOCK_TEXT:
            raise ValueError(f"Block text cannot exceed {MAX_BLOCK_TEXT} characters.")
        result["runs"] = runs
    else:
        text = block.get("text")
        if not isinstance(text, str):
            raise TypeError("Block text must be a string.")
        text = text.strip()
        if not text or len(text) > MAX_BLOCK_TEXT:
            raise ValueError(f"Block text must contain 1–{MAX_BLOCK_TEXT} characters.")
        result["text"] = text

    if block_type == "heading":
        level = block.get("level", 3)
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 6:
            raise ValueError("Heading level must be between H1 and H6.")
        result["level"] = level
        heading_text = result.get("text") or "".join(run["text"] for run in result.get("runs", []))
        if len(heading_text) > 160:
            raise ValueError("A heading cannot exceed 160 characters.")

    if block_type == "quote":
        quote_style = block.get("quote_style", "standard")
        if quote_style not in {"standard", "expandable", "pullquote"}:
            raise ValueError("Unsupported quotation style.")
        result["quote_style"] = quote_style
        if "credit" in block:
            credit = block.get("credit")
            if not isinstance(credit, str):
                raise TypeError("Quotation credit must be text.")
            credit = credit.strip()
            if not credit or len(credit) > 120:
                raise ValueError("Quotation credit must contain 1–120 characters.")
            result["credit"] = credit

    if block_type == "link":
        result["url"] = validate_studio_url(block.get("url"))
    return result


def _copy_json(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _bump_revision(draft: dict[str, Any]) -> None:
    revision = draft.get("revision", 1)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise RichMessageStudioError("Draft revision data is invalid.")
    draft["revision"] = revision + 1
    draft["updated_at"] = _now()


def _check_limit(limit: int | None, label: str) -> None:
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise ValueError(f"Invalid {label} limit.")
    if limit == 0:
        raise RichMessageStudioLimitError(f"The active plan does not allow {label}.")


def _template_search_blob(template: dict[str, Any]) -> str:
    """Build a searchable text snapshot without indexing internal IDs or owner data."""
    parts: list[str] = [str(template.get("title", "")), str(template.get("category", "general"))]

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"text", "title", "url", "label"} and isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, (dict, list)):
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(template.get("blocks", []))
    collect(template.get("buttons", []))
    return " ".join(parts).casefold()


class RichMessageStudioStore:
    """Atomic per-user drafts/templates store backed by one versioned JSON file."""

    def __init__(self, path: str | Path = DEFAULT_STUDIO_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            yield

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "drafts": [], "templates": []}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RichMessageStudioError("Unable to read Rich Message Studio storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("drafts"), list)
            or not isinstance(payload.get("templates"), list)
            or any(not isinstance(item, dict) for item in payload["drafts"])
            or any(not isinstance(item, dict) for item in payload["templates"])
        ):
            raise RichMessageStudioError("Invalid Rich Message Studio storage format.")
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise RichMessageStudioError("Unable to save Rich Message Studio data.") from exc

    @staticmethod
    def _owned_record(records: list[dict[str, Any]], record_id: str, owner_id: int):
        return next(
            (
                item
                for item in records
                if isinstance(item, dict)
                and item.get("id") == record_id
                and item.get("owner_id") == owner_id
            ),
            None,
        )

    def list_drafts(self, owner_id: int) -> list[dict[str, Any]]:
        _validate_user_id(owner_id)
        with self._locked():
            records = [
                _copy_json(item)
                for item in self._read()["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            ]
        return sorted(records, key=lambda item: str(item.get("updated_at", "")), reverse=True)

    def get_draft(self, owner_id: int, draft_id: str) -> dict[str, Any] | None:
        _validate_user_id(owner_id)
        with self._locked():
            record = self._owned_record(self._read()["drafts"], draft_id, owner_id)
            return _copy_json(record) if isinstance(record, dict) else None

    def create_draft(
        self,
        owner_id: int,
        title: str,
        language: str,
        *,
        max_drafts: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        _check_limit(max_drafts, "drafts")
        selected_language = language if language in {"fa", "en-US"} else "fa"
        with self._locked():
            payload = self._read()
            owned_count = sum(
                1
                for item in payload["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_drafts is not None and owned_count >= max_drafts:
                raise RichMessageStudioLimitError("You have reached the draft limit for your plan.")
            now = _now()
            draft = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": normalized_title,
                "language": selected_language,
                "blocks": [],
                "buttons": [],
                "published": [],
                "revision": 1,
                "previewed_revision": 0,
                "previewed_updated_at": None,
                "created_at": now,
                "updated_at": now,
            }
            payload["drafts"].append(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_draft_title(self, owner_id: int, draft_id: str, title: str) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            draft["title"] = normalized_title
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_block(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        block: dict[str, Any],
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        normalized = validate_studio_block(block)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            candidate = list(blocks)
            candidate[block_index] = normalized
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")
            draft["blocks"] = candidate
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def move_block(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        direction: str,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        if direction not in {"up", "down"}:
            raise ValueError("Invalid block movement direction.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            target = block_index - 1 if direction == "up" else block_index + 1
            if 0 <= target < len(blocks):
                blocks[block_index], blocks[target] = blocks[target], blocks[block_index]
                draft["blocks"] = blocks
                _bump_revision(draft)
                self._write(payload)
            return _copy_json(draft)

    def delete_block(self, owner_id: int, draft_id: str, block_index: int) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            del blocks[block_index]
            draft["blocks"] = blocks
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def add_block(self, owner_id: int, draft_id: str, block: dict[str, Any]) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized = validate_studio_block(block)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list):
                raise RichMessageStudioError("Draft block data is invalid.")
            if len(blocks) >= MAX_STUDIO_BLOCKS:
                raise RichMessageStudioLimitError("A draft cannot contain more than 40 blocks.")
            candidate = [*blocks, normalized]
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")
            draft["blocks"] = candidate
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def append_text_run(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        text: str,
        styles: list[str],
        *,
        url: str | None = None,
    ) -> dict[str, Any]:
        """Append one formatted or linked segment to a text block."""
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        run_payload: dict[str, Any] = {"text": text, "styles": styles}
        if url is not None:
            run_payload["url"] = url
        new_run = validate_studio_run(run_payload)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")

            current = validate_studio_block(blocks[block_index])
            if current["type"] not in {"paragraph", "heading", "footer"}:
                raise ValueError("Formatted text segments can only be added to text blocks.")

            existing_runs = current.get("runs")
            if not isinstance(existing_runs, list):
                existing_runs = [{"text": current["text"], "styles": []}]
            candidate_runs = [*existing_runs, new_run]
            normalized = validate_studio_block(
                {
                    "type": current["type"],
                    "runs": candidate_runs,
                    **({"level": current["level"]} if current["type"] == "heading" else {}),
                }
            )
            candidate_blocks = list(blocks)
            candidate_blocks[block_index] = normalized
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate_blocks
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")

            draft["blocks"] = candidate_blocks
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_text_run(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        run_index: int,
        run_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Replace one formatted or linked text segment without changing its position."""
        _validate_user_id(owner_id)
        if (
            isinstance(block_index, bool)
            or not isinstance(block_index, int)
            or block_index < 0
            or isinstance(run_index, bool)
            or not isinstance(run_index, int)
            or run_index < 0
        ):
            raise ValueError("Invalid text block or segment index.")
        normalized_run = validate_studio_run(run_payload)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")

            current = validate_studio_block(blocks[block_index])
            runs = current.get("runs")
            if (
                current.get("type") not in {"paragraph", "heading", "footer"}
                or not isinstance(runs, list)
            ):
                raise ValueError("The selected block has no independently editable text segments.")
            if run_index >= len(runs):
                raise RichMessageDraftNotFound("Text segment not found.")

            candidate_runs = list(runs)
            candidate_runs[run_index] = normalized_run
            normalized_block = validate_studio_block(
                {
                    "type": current["type"],
                    "runs": candidate_runs,
                    **({"level": current["level"]} if current["type"] == "heading" else {}),
                }
            )
            candidate_blocks = list(blocks)
            candidate_blocks[block_index] = normalized_block
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate_blocks
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")

            draft["blocks"] = candidate_blocks
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def move_text_run(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        run_index: int,
        direction: str,
    ) -> dict[str, Any]:
        """Move one text segment up or down within its own text block."""
        _validate_user_id(owner_id)
        if (
            isinstance(block_index, bool)
            or not isinstance(block_index, int)
            or block_index < 0
            or isinstance(run_index, bool)
            or not isinstance(run_index, int)
            or run_index < 0
        ):
            raise ValueError("Invalid text block or segment index.")
        if direction not in {"up", "down"}:
            raise ValueError("Invalid text segment movement direction.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")

            current = validate_studio_block(blocks[block_index])
            runs = current.get("runs")
            if (
                current.get("type") not in {"paragraph", "heading", "footer"}
                or not isinstance(runs, list)
            ):
                raise ValueError("The selected block has no independently movable text segments.")
            if run_index >= len(runs):
                raise RichMessageDraftNotFound("Text segment not found.")

            target = run_index - 1 if direction == "up" else run_index + 1
            if 0 <= target < len(runs):
                candidate_runs = list(runs)
                candidate_runs[run_index], candidate_runs[target] = (
                    candidate_runs[target],
                    candidate_runs[run_index],
                )
                normalized_block = validate_studio_block(
                    {
                        "type": current["type"],
                        "runs": candidate_runs,
                        **({"level": current["level"]} if current["type"] == "heading" else {}),
                    }
                )
                candidate_blocks = list(blocks)
                candidate_blocks[block_index] = normalized_block
                draft["blocks"] = candidate_blocks
                _bump_revision(draft)
                self._write(payload)
            return _copy_json(draft)

    def delete_text_run(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        run_index: int,
    ) -> dict[str, Any]:
        """Delete exactly one text segment; a text block must retain one segment."""
        _validate_user_id(owner_id)
        if (
            isinstance(block_index, bool)
            or not isinstance(block_index, int)
            or block_index < 0
            or isinstance(run_index, bool)
            or not isinstance(run_index, int)
            or run_index < 0
        ):
            raise ValueError("Invalid text block or segment index.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")

            current = validate_studio_block(blocks[block_index])
            runs = current.get("runs")
            if (
                current.get("type") not in {"paragraph", "heading", "footer"}
                or not isinstance(runs, list)
            ):
                raise ValueError("The selected block has no independently deletable text segments.")
            if run_index >= len(runs):
                raise RichMessageDraftNotFound("Text segment not found.")
            if len(runs) <= 1:
                raise ValueError(
                    "A text block must keep at least one segment. "
                    "Delete the whole block to remove all its text."
                )

            candidate_runs = list(runs)
            del candidate_runs[run_index]
            normalized_block = validate_studio_block(
                {
                    "type": current["type"],
                    "runs": candidate_runs,
                    **({"level": current["level"]} if current["type"] == "heading" else {}),
                }
            )
            candidate_blocks = list(blocks)
            candidate_blocks[block_index] = normalized_block
            draft["blocks"] = candidate_blocks
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def add_button(
        self,
        owner_id: int,
        draft_id: str,
        title: str,
        url: str | None = None,
        *,
        style: str | None = None,
        max_buttons: int = MAX_STUDIO_BUTTONS,
        button_type: str = "url",
        payload: str | None = None,
        disabled: bool = False,
        request_write_access: bool = False,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(max_buttons, bool) or not isinstance(max_buttons, int) or max_buttons < 1:
            raise ValueError("Invalid button limit.")

        button_data: dict[str, Any] = {
            "text": title,
            "type": button_type,
            "style": style,
            "disabled": disabled,
        }
        if button_type in {"url", "login_url"}:
            button_data["url"] = payload if payload is not None else url
            if button_type == "login_url":
                button_data["request_write_access"] = request_write_access
        elif button_type == "callback":
            button_data["callback_data"] = payload
        elif button_type == "inline_query":
            button_data["switch_inline_query"] = "" if payload is None else payload
        elif button_type == "copy_text":
            button_data["copy_text"] = payload

        normalized = validate_studio_button(button_data)
        with self._locked():
            payload_data = self._read()
            draft = self._owned_record(payload_data["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list):
                raise RichMessageStudioError("Draft button data is invalid.")
            if len(buttons) >= max_buttons:
                raise RichMessageStudioLimitError(
                    "You have reached the button limit for this plan."
                )
            buttons.append(normalized)
            _bump_revision(draft)
            self._write(payload_data)
            return _copy_json(draft)

    def update_button(
        self,
        owner_id: int,
        draft_id: str,
        button_index: int,
        *,
        title: str | None = None,
        url: str | None = None,
        style: str | None = None,
        update_style: bool = False,
        button_type: str | None = None,
        payload: str | None = None,
        disabled: bool | None = None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        if (
            title is None
            and url is None
            and not update_style
            and button_type is None
            and payload is None
            and disabled is None
        ):
            raise ValueError("At least one button field must be updated.")
        if title is not None and (not isinstance(title, str) or not 1 <= len(title.strip()) <= 64):
            raise ValueError("Button title must contain 1–64 characters.")
        if update_style and style is not None and (
            not isinstance(style, str) or style not in ALLOWED_BUTTON_STYLES
        ):
            raise ValueError("Unsupported button style.")
        if disabled is not None and not isinstance(disabled, bool):
            raise TypeError("Button disabled state must be a boolean.")

        with self._locked():
            payload_data = self._read()
            draft = self._owned_record(payload_data["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            button = validate_studio_button(buttons[button_index])
            if title is not None:
                button["text"] = title.strip()
            if update_style:
                button["style"] = style
            if disabled is not None:
                button["disabled"] = disabled

            if url is not None and button_type is None and payload is None:
                if button["type"] not in {"url", "login_url"}:
                    raise ValueError("This button type does not use a destination URL.")
                button["url"] = url

            if button_type is not None or payload is not None:
                selected_type = button_type or button["type"]
                if selected_type not in ALLOWED_STUDIO_BUTTON_TYPES:
                    raise ValueError("Unsupported message button type.")
                for key in ("url", "callback_data", "switch_inline_query", "copy_text"):
                    button.pop(key, None)
                button["type"] = selected_type
                if selected_type in {"url", "login_url"}:
                    button["url"] = payload if payload is not None else url
                    if selected_type == "login_url":
                        button.setdefault("request_write_access", False)
                    else:
                        button.pop("request_write_access", None)
                elif selected_type == "callback":
                    button["callback_data"] = payload
                    button.pop("request_write_access", None)
                elif selected_type == "inline_query":
                    button["switch_inline_query"] = "" if payload is None else payload
                    button.pop("request_write_access", None)
                elif selected_type == "copy_text":
                    button["copy_text"] = payload
                    button.pop("request_write_access", None)

            normalized = validate_studio_button(button)
            buttons[button_index] = normalized
            draft["buttons"] = buttons
            _bump_revision(draft)
            self._write(payload_data)
            return _copy_json(draft)

    def move_button(
        self,
        owner_id: int,
        draft_id: str,
        button_index: int,
        direction: str,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        if direction not in {"up", "down"}:
            raise ValueError("Invalid button movement direction.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            target = button_index - 1 if direction == "up" else button_index + 1
            if 0 <= target < len(buttons):
                buttons[button_index], buttons[target] = buttons[target], buttons[button_index]
                draft["buttons"] = buttons
                _bump_revision(draft)
                self._write(payload)
            return _copy_json(draft)

    def delete_button(self, owner_id: int, draft_id: str, button_index: int) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            del buttons[button_index]
            draft["buttons"] = buttons
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def delete_draft(self, owner_id: int, draft_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            kept = [
                item
                for item in payload["drafts"]
                if not (item.get("id") == draft_id and item.get("owner_id") == owner_id)
            ]
            changed = len(kept) != len(payload["drafts"])
            if changed:
                payload["drafts"] = kept
                self._write(payload)
            return changed

    def save_template(
        self,
        owner_id: int,
        draft_id: str,
        title: str,
        *,
        max_templates: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        _check_limit(max_templates, "templates")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            count = sum(
                1
                for item in payload["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_templates is not None and count >= max_templates:
                raise RichMessageStudioLimitError(
                    "You have reached the template limit for your plan."
                )
            template = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": normalized_title,
                "language": draft.get("language", "fa"),
                "blocks": _copy_json(draft.get("blocks", [])),
                "buttons": _copy_json(draft.get("buttons", [])),
                "category": "general",
                "favorite": False,
                "created_at": _now(),
            }
            payload["templates"].append(template)
            self._write(payload)
            return _copy_json(template)

    def list_templates(
        self,
        owner_id: int,
        *,
        query: str | None = None,
        category: str | None = None,
        favorites_only: bool = False,
        sort: str = "newest",
    ) -> list[dict[str, Any]]:
        """List the owner's templates with optional search, category, favorite, and sort filters."""
        _validate_user_id(owner_id)
        if query is not None and not isinstance(query, str):
            raise TypeError("Template search query must be text.")
        normalized_query = " ".join(query.split()).casefold() if query else ""
        if len(normalized_query) > 64:
            raise ValueError("Template search query cannot exceed 64 characters.")
        if category is not None and category not in TEMPLATE_CATEGORIES:
            raise ValueError("Unsupported template category.")
        if not isinstance(favorites_only, bool):
            raise TypeError("Favorite filter must be a boolean.")
        if sort not in TEMPLATE_SORTS:
            raise ValueError("Unsupported template sort order.")

        with self._locked():
            records = [
                _copy_json(item)
                for item in self._read()["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            ]

        if category is not None:
            records = [
                item for item in records
                if item.get("category", "general") == category
            ]
        if favorites_only:
            records = [item for item in records if item.get("favorite") is True]
        if normalized_query:
            records = [
                item for item in records
                if normalized_query in _template_search_blob(item)
            ]

        if sort == "name":
            records.sort(key=lambda item: str(item.get("title", "")).casefold())
        elif sort == "oldest":
            records.sort(key=lambda item: str(item.get("created_at", "")))
        else:
            records.sort(
                key=lambda item: str(item.get("created_at", "")),
                reverse=True,
            )
        return records

    def set_template_category(
        self,
        owner_id: int,
        template_id: str,
        category: str,
    ) -> dict[str, Any]:
        """Assign one supported category to an owned template."""
        _validate_user_id(owner_id)
        if not isinstance(category, str) or category not in TEMPLATE_CATEGORIES:
            raise ValueError("Unsupported template category.")
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            template["category"] = category
            template["updated_at"] = _now()
            self._write(payload)
            return _copy_json(template)

    def toggle_template_favorite(
        self,
        owner_id: int,
        template_id: str,
    ) -> dict[str, Any]:
        """Atomically toggle favorite status for one owned template."""
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            template["favorite"] = template.get("favorite") is not True
            template["updated_at"] = _now()
            self._write(payload)
            return _copy_json(template)

    def set_template_favorite(
        self,
        owner_id: int,
        template_id: str,
        favorite: bool,
    ) -> dict[str, Any]:
        """Set favorite status explicitly so retries do not toggle twice."""
        _validate_user_id(owner_id)
        if not isinstance(favorite, bool):
            raise TypeError("Favorite status must be a boolean.")
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            template["favorite"] = favorite
            template["updated_at"] = _now()
            self._write(payload)
            return _copy_json(template)

    def get_template(self, owner_id: int, template_id: str) -> dict[str, Any] | None:
        _validate_user_id(owner_id)
        with self._locked():
            record = self._owned_record(self._read()["templates"], template_id, owner_id)
            return _copy_json(record) if isinstance(record, dict) else None

    def export_template(self, owner_id: int, template_id: str) -> bytes:
        """Export only portable template content, excluding owner and storage identifiers."""
        template = self.get_template(owner_id, template_id)
        if template is None:
            raise RichMessageDraftNotFound("Template not found or access denied.")

        blocks = template.get("blocks", [])
        buttons = template.get("buttons", [])
        if not isinstance(blocks, list) or not isinstance(buttons, list):
            raise RichMessageStudioError("Stored template content is invalid.")

        portable = {
            "format": TEMPLATE_EXPORT_FORMAT,
            "version": TEMPLATE_EXPORT_VERSION,
            "title": _validate_title(template.get("title", "")),
            "language": template.get("language", "fa"),
            "category": template.get("category", "general"),
            "blocks": [validate_studio_block(block) for block in blocks],
            "buttons": [],
        }
        if not isinstance(portable["language"], str) or portable["language"] not in {
            "fa", "en-US"
        }:
            portable["language"] = "fa"
        category_value = portable["category"]
        if not isinstance(category_value, str) or category_value not in TEMPLATE_CATEGORIES:
            portable["category"] = "general"

        for raw_button in buttons:
            portable["buttons"].append(validate_studio_button(raw_button))

        encoded = json.dumps(portable, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_TEMPLATE_EXPORT_BYTES:
            raise RichMessageStudioLimitError("The template export exceeds the file size limit.")
        return encoded

    def import_template(
        self,
        owner_id: int,
        content: bytes | bytearray | str,
        *,
        max_templates: int | None,
        max_buttons: int | None = MAX_OWNER_STUDIO_BUTTONS,
    ) -> dict[str, Any]:
        """Validate and import a portable template as a new, owner-scoped record."""
        _validate_user_id(owner_id)
        _check_limit(max_templates, "templates")
        if max_buttons is not None and (
            isinstance(max_buttons, bool) or not isinstance(max_buttons, int) or max_buttons < 0
        ):
            raise ValueError("Invalid button limit.")
        hard_button_limit = MAX_OWNER_STUDIO_BUTTONS if max_buttons is None else min(
            max_buttons, MAX_OWNER_STUDIO_BUTTONS
        )

        if isinstance(content, str):
            raw = content.encode("utf-8")
        elif isinstance(content, (bytes, bytearray)):
            raw = bytes(content)
        else:
            raise TypeError("Template import content must be bytes or text.")
        if not raw or len(raw) > MAX_TEMPLATE_EXPORT_BYTES:
            raise RichMessageStudioLimitError("The template file is empty or exceeds 256 KB.")
        try:
            decoded = raw.decode("utf-8")
            portable = json.loads(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("The template file is not valid UTF-8 JSON.") from exc

        expected_keys = {"format", "version", "title", "language", "category", "blocks", "buttons"}
        if not isinstance(portable, dict) or set(portable) != expected_keys:
            raise ValueError("The template file has an unsupported structure.")
        if (
            portable.get("format") != TEMPLATE_EXPORT_FORMAT
            or isinstance(portable.get("version"), bool)
            or portable.get("version") != TEMPLATE_EXPORT_VERSION
        ):
            raise ValueError("The template format or version is not supported.")

        title = _validate_title(portable.get("title"))
        language = portable.get("language")
        category = portable.get("category")
        if not isinstance(language, str) or language not in {"fa", "en-US"}:
            raise ValueError("The template language is not supported.")
        if not isinstance(category, str) or category not in TEMPLATE_CATEGORIES:
            raise ValueError("The template category is not supported.")

        raw_blocks = portable.get("blocks")
        raw_buttons = portable.get("buttons")
        if not isinstance(raw_blocks, list) or len(raw_blocks) > MAX_STUDIO_BLOCKS:
            raise ValueError("The template contains an invalid number of content blocks.")
        if not isinstance(raw_buttons, list) or len(raw_buttons) > hard_button_limit:
            raise RichMessageStudioLimitError("The template exceeds your current button allowance.")
        blocks = [validate_studio_block(block) for block in raw_blocks]
        block_payload_size = sum(
            len(json.dumps(block, ensure_ascii=False)) for block in blocks
        )
        if block_payload_size > MAX_MESSAGE_CHARS:
            raise RichMessageStudioLimitError(
                "The template content exceeds the message size limit."
            )

        buttons: list[dict[str, Any]] = []
        buttons: list[dict[str, Any]] = []
        for raw_button in raw_buttons:
            buttons.append(validate_studio_button(raw_button))

        now = _now()
        template = {
            "id": uuid4().hex,
            "owner_id": owner_id,
            "title": title,
            "language": language,
            "blocks": blocks,
            "buttons": buttons,
            "category": category,
            "favorite": False,
            "created_at": now,
            "updated_at": now,
        }
        with self._locked():
            payload = self._read()
            owned_count = sum(
                1
                for item in payload["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_templates is not None and owned_count >= max_templates:
                raise RichMessageStudioLimitError(
                    "You have reached the template limit for your plan."
                )
            payload["templates"].append(template)
            self._write(payload)
        return _copy_json(template)

    def update_template_title(self, owner_id: int, template_id: str, title: str) -> dict[str, Any]:
        """Rename one template owned by the requesting user."""
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            template["title"] = normalized_title
            template["updated_at"] = _now()
            self._write(payload)
            return _copy_json(template)

    def duplicate_template(
        self,
        owner_id: int,
        template_id: str,
        title: str,
        *,
        max_templates: int | None,
    ) -> dict[str, Any]:
        """Create an independent copy of an owned template under a new title."""
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        _check_limit(max_templates, "templates")
        with self._locked():
            payload = self._read()
            source = self._owned_record(payload["templates"], template_id, owner_id)
            if source is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            owned_count = sum(
                1
                for item in payload["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_templates is not None and owned_count >= max_templates:
                raise RichMessageStudioLimitError(
                    "You have reached the template limit for your plan."
                )
            now = _now()
            duplicate = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": normalized_title,
                "language": source.get("language", "fa"),
                "blocks": _copy_json(source.get("blocks", [])),
                "buttons": _copy_json(source.get("buttons", [])),
                "category": source.get("category", "general"),
                "favorite": False,
                "created_at": now,
                "updated_at": now,
                "source_template_id": template_id,
            }
            payload["templates"].append(duplicate)
            self._write(payload)
            return _copy_json(duplicate)

    def create_draft_from_template(
        self,
        owner_id: int,
        template_id: str,
        *,
        max_drafts: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        _check_limit(max_drafts, "drafts")
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            count = sum(
                1
                for item in payload["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_drafts is not None and count >= max_drafts:
                raise RichMessageStudioLimitError("You have reached the draft limit for your plan.")
            now = _now()
            draft = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": template["title"],
                "language": template.get("language", "fa"),
                "blocks": _copy_json(template.get("blocks", [])),
                "buttons": _copy_json(template.get("buttons", [])),
                "published": [],
                "revision": 1,
                "previewed_revision": 0,
                "previewed_updated_at": None,
                "created_at": now,
                "updated_at": now,
                "source_template_id": template_id,
            }
            payload["drafts"].append(draft)
            self._write(payload)
            return _copy_json(draft)

    def delete_template(self, owner_id: int, template_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            kept = [
                item
                for item in payload["templates"]
                if not (item.get("id") == template_id and item.get("owner_id") == owner_id)
            ]
            changed = len(kept) != len(payload["templates"])
            if changed:
                payload["templates"] = kept
                self._write(payload)
            return changed

    def mark_previewed(
        self,
        owner_id: int,
        draft_id: str,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Record a preview only when the stored revision matches the rendered snapshot."""
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            revision = draft.get("revision")
            updated_at = draft.get("updated_at")
            if expected_revision is not None and revision != expected_revision:
                raise RichMessageStudioError(
                    "The draft changed while its preview was being generated. Preview it again."
                )
            if (
                isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 1
                or not isinstance(updated_at, str)
                or not updated_at
            ):
                raise RichMessageStudioError("Draft revision data is invalid.")
            draft["previewed_revision"] = revision
            draft["previewed_updated_at"] = updated_at
            draft["last_previewed_at"] = _now()
            self._write(payload)
            return _copy_json(draft)

    def has_current_preview(self, owner_id: int, draft_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            draft = self._owned_record(self._read()["drafts"], draft_id, owner_id)
            if draft is None:
                return False
            revision = draft.get("revision")
            previewed_revision = draft.get("previewed_revision")
            return (
                isinstance(revision, int)
                and not isinstance(revision, bool)
                and isinstance(previewed_revision, int)
                and not isinstance(previewed_revision, bool)
                and revision >= 1
                and previewed_revision == revision
            )

    def mark_published(
        self,
        owner_id: int,
        draft_id: str,
        *,
        chat_id: int,
        message_id: int,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id >= 0:
            raise ValueError("A negative Telegram channel ID is required.")
        if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
            raise ValueError("A positive Telegram message ID is required.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            published = draft.setdefault("published", [])
            if not isinstance(published, list):
                raise RichMessageStudioError("Draft publication history is invalid.")
            published.append({"chat_id": chat_id, "message_id": message_id, "published_at": _now()})
            draft["published"] = published[-50:]
            draft["updated_at"] = _now()
            self._write(payload)
            return _copy_json(draft)

    def delete_user_data(self, owner_id: int) -> tuple[int, int]:
        """Delete one inactive user's drafts and templates after backup."""
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            old_drafts = len(payload["drafts"])
            old_templates = len(payload["templates"])
            payload["drafts"] = [
                item for item in payload["drafts"] if item.get("owner_id") != owner_id
            ]
            payload["templates"] = [
                item for item in payload["templates"] if item.get("owner_id") != owner_id
            ]
            removed_drafts = old_drafts - len(payload["drafts"])
            removed_templates = old_templates - len(payload["templates"])
            if removed_drafts or removed_templates:
                self._write(payload)
            return removed_drafts, removed_templates


def _render_studio_text(block: dict[str, Any]) -> str:
    """Render plain text or independently formatted segments using Telegram-safe tags."""
    runs = block.get("runs")
    if not isinstance(runs, list):
        return html.escape(block.get("text", ""))

    rendered: list[str] = []
    for raw_run in runs:
        run = validate_studio_run(raw_run)
        segment = html.escape(run["text"])
        for style in reversed(run["styles"]):
            tag = TEXT_STYLE_HTML_TAGS[style]
            segment = f"<{tag}>{segment}</{tag}>"
        if "url" in run:
            url = html.escape(run["url"], quote=True)
            segment = f'<a href="{url}">{segment}</a>'
        rendered.append(segment)
    return "".join(rendered)


def _render_studio_list_items(
    items: list[dict[str, Any]],
    list_style: str,
    *,
    ordered_type: str = "1",
    start: int = 1,
) -> str:
    tag = "ol" if list_style == "ordered" else "ul"
    attributes = ""
    if list_style == "ordered":
        if ordered_type != "1":
            attributes += f' type="{ordered_type}"'
        if start != 1:
            attributes += f' start="{start}"'

    rendered_items: list[str] = []
    for item in items:
        prefix = ""
        if list_style == "checklist":
            checked = " checked" if item.get("checked") is True else ""
            prefix = f'<input type="checkbox"{checked}>'
        content = html.escape(item["text"])
        children = item.get("children", [])
        if children:
            content += _render_studio_list_items(
                children,
                list_style,
                ordered_type=ordered_type,
                start=1,
            )
        rendered_items.append(f"<li>{prefix}{content}</li>")
    return f"<{tag}{attributes}>{''.join(rendered_items)}</{tag}>"


def _render_studio_table(block: dict[str, Any]) -> str:
    """Render a validated table using Telegram's documented Rich HTML attributes."""
    attributes = "".join(
        f" {name}"
        for name, enabled in (
            ("bordered", block["is_bordered"]),
            ("striped", block["is_striped"]),
            ("compact", block["is_compact"]),
        )
        if enabled
    )
    caption = (
        f"<caption>{html.escape(block['caption'])}</caption>"
        if block.get("caption")
        else ""
    )
    row_count = len(block["rows"])
    columns = block["columns"]
    occupied = [[False] * columns for _ in range(row_count)]
    rendered_rows: list[str] = []
    for row_index, row in enumerate(block["rows"]):
        rendered_cells: list[str] = []
        for column_index, cell in enumerate(row):
            if occupied[row_index][column_index]:
                continue
            colspan = cell["colspan"]
            rowspan = cell["rowspan"]
            tag = "th" if cell["is_header"] else "td"
            cell_attributes = [
                f'align="{cell["align"]}"',
                f'valign="{cell["valign"]}"',
            ]
            if colspan > 1:
                cell_attributes.append(f'colspan="{colspan}"')
            if rowspan > 1:
                cell_attributes.append(f'rowspan="{rowspan}"')
            cell_text = html.escape(cell["text"])
            rendered_cells.append(
                f"<{tag} {' '.join(cell_attributes)}>{cell_text}</{tag}>"
            )
            for covered_row in range(row_index, row_index + rowspan):
                for covered_column in range(column_index, column_index + colspan):
                    occupied[covered_row][covered_column] = True
        rendered_rows.append(f"<tr>{''.join(rendered_cells)}</tr>")
    return f"<table{attributes}>{caption}{''.join(rendered_rows)}</table>"


def build_studio_message(draft: dict[str, Any]) -> InputRichMessage:
    """Compile a validated draft to Telegram's native Rich Message HTML format."""
    if not isinstance(draft, dict):
        raise TypeError("Draft must be an object.")
    title = html.escape(_validate_title(draft.get("title", "")))
    language = draft.get("language", "fa")
    blocks = draft.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Add at least one content block before previewing or publishing.")

    parts = [f"<h2>{title}</h2>"]
    for raw_block in blocks:
        block = validate_studio_block(raw_block)
        kind = block["type"]
        rendered_text = _render_studio_text(block)
        if kind == "paragraph":
            parts.append(f"<p>{rendered_text}</p>")
        elif kind == "heading":
            level = block.get("level", 3)
            parts.append(f"<h{level}>{rendered_text}</h{level}>")
        elif kind == "footer":
            parts.append(f"<footer>{rendered_text}</footer>")
        elif kind == "quote":
            quote_style = block.get("quote_style", "standard")
            credit = block.get("credit")
            credit_html = (
                f"<cite>{html.escape(credit)}</cite>" if isinstance(credit, str) else ""
            )
            if quote_style == "expandable":
                parts.append(
                    f"<blockquote expandable><p>{rendered_text}</p>{credit_html}</blockquote>"
                )
            elif quote_style == "pullquote":
                parts.append(f"<aside>{rendered_text}{credit_html}</aside>")
            else:
                parts.append(f"<blockquote><p>{rendered_text}</p>{credit_html}</blockquote>")
        elif kind == "table":
            parts.append(_render_studio_table(block))
        elif kind == "math":
            expression = html.escape(block["expression"])
            if block["math_mode"] == "inline":
                parts.append(f"<p><tg-math>{expression}</tg-math></p>")
            else:
                parts.append(f"<tg-math-block>{expression}</tg-math-block>")
        elif kind == "details":
            summary = html.escape(block["summary"])
            paragraphs = [
                f"<p>{html.escape(paragraph.strip())}</p>"
                for paragraph in re.split(r"\n\s*\n", block["body"])
                if paragraph.strip()
            ]
            open_attribute = " open" if block["is_open"] else ""
            parts.append(
                f"<details{open_attribute}><summary>{summary}</summary>"
                f"{''.join(paragraphs)}</details>"
            )
        elif kind == "code":
            parts.append(f"<pre><code>{rendered_text}</code></pre>")
        elif kind == "divider":
            parts.append("<hr/>")
        elif kind == "list":
            parts.append(
                _render_studio_list_items(
                    block["items"],
                    block["list_style"],
                    ordered_type=block.get("ordered_type", "1"),
                    start=block.get("start", 1),
                )
            )
        elif kind == "link":
            url = html.escape(block["url"], quote=True)
            parts.append(f'<p><a href="{url}">{rendered_text}</a></p>')

    content = "".join(parts)
    if len(content) > MAX_MESSAGE_CHARS:
        raise RichMessageStudioLimitError("The compiled message exceeds Telegram's text limit.")
    return InputRichMessage(html=content, is_rtl=(language == "fa"))


def build_studio_reply_markup(draft: dict[str, Any]) -> InlineKeyboardMarkup | None:
    buttons = draft.get("buttons", [])
    if not isinstance(buttons, list) or not buttons:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for raw_button in buttons:
        button = validate_studio_button(raw_button)
        # Telegram currently accepts only primary/success/danger explicitly.
        # The Studio's Link appearance maps to omitted style (client default).
        style = None if button["style"] == "link" else button["style"]
        action: dict[str, Any]
        if button["disabled"]:
            action = {"disabled": DisabledButton()}
        elif button["type"] == "url":
            action = {"url": button["url"]}
        elif button["type"] == "login_url":
            action = {
                "login_url": LoginUrl(
                    url=button["url"],
                    request_write_access=button.get("request_write_access", False),
                )
            }
        elif button["type"] == "callback":
            action = {"callback_data": button["callback_data"]}
        elif button["type"] == "inline_query":
            action = {"switch_inline_query": button["switch_inline_query"]}
        elif button["type"] == "copy_text":
            action = {"copy_text": CopyTextButton(text=button["copy_text"])}
        else:  # validate_studio_button makes this unreachable.
            raise ValueError("Unsupported message button type.")
        rows.append(
            [InlineKeyboardButton(text=button["text"], style=style, **action)]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)
