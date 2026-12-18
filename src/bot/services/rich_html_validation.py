from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

MAX_RICH_HTML_LENGTH = 32_768
MAX_RICH_BLOCKS = 500
MAX_RICH_MEDIA = 50
MAX_RICH_TABLE_COLUMNS = 20
MAX_RICH_NESTING = 16

INLINE_TAGS = frozenset(
    {
        "a",
        "b",
        "strong",
        "i",
        "em",
        "u",
        "ins",
        "s",
        "strike",
        "del",
        "code",
        "mark",
        "sub",
        "sup",
        "tg-spoiler",
        "tg-reference",
        "tg-emoji",
        "tg-time",
        "tg-math",
    }
)
BLOCK_TAGS = frozenset(
    {
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "pre",
        "footer",
        "hr",
        "ul",
        "ol",
        "li",
        "blockquote",
        "aside",
        "cite",
        "details",
        "summary",
        "table",
        "caption",
        "tr",
        "th",
        "td",
        "figure",
        "figcaption",
        "img",
        "video",
        "audio",
        "tg-document",
        "tg-map",
        "tg-collage",
        "tg-slideshow",
        "tg-math-block",
        "tg-button",
        "tg-button-row",
        "input",
        "br",
    }
)
SUPPORTED_TAGS = INLINE_TAGS | BLOCK_TAGS
VOID_TAGS = frozenset({"hr", "br", "img", "input", "tg-map"})
MEDIA_TAGS = frozenset({"img", "video", "audio", "tg-document"})
NAMED_ENTITIES = frozenset(
    {
        "lt",
        "gt",
        "amp",
        "quot",
        "apos",
        "nbsp",
        "hellip",
        "mdash",
        "ndash",
        "lsquo",
        "rsquo",
        "ldquo",
        "rdquo",
    }
)

_ALLOWED_ATTRIBUTES: dict[str, frozenset[str]] = {
    "a": frozenset({"href", "name"}),
    "code": frozenset({"class"}),
    "ol": frozenset({"start", "type", "reversed"}),
    "li": frozenset({"value", "type"}),
    "input": frozenset({"type", "checked"}),
    "blockquote": frozenset({"expandable"}),
    "tg-reference": frozenset({"name"}),
    "tg-emoji": frozenset({"emoji-id"}),
    "img": frozenset({"src", "alt", "tg-spoiler"}),
    "video": frozenset({"src", "tg-spoiler"}),
    "audio": frozenset({"src"}),
    "tg-document": frozenset({"src"}),
    "tg-map": frozenset({"lat", "long", "zoom", "width", "height"}),
    "table": frozenset({"bordered", "striped", "compact"}),
    "td": frozenset({"align", "valign", "colspan", "rowspan"}),
    "th": frozenset({"align", "valign", "colspan", "rowspan"}),
    "details": frozenset({"open"}),
    "tg-time": frozenset({"unix", "format"}),
    "tg-button": frozenset(
        {
            "type",
            "style",
            "url",
            "data",
            "query",
            "text",
            "forward-text",
            "request-write-access",
            "allow-user-chats",
            "allow-bot-chats",
            "allow-group-chats",
            "allow-channel-chats",
        }
    ),
    "tg-button-row": frozenset({"align"}),
}

_BOOLEAN_ATTRIBUTES = frozenset(
    {
        "reversed",
        "checked",
        "expandable",
        "tg-spoiler",
        "bordered",
        "striped",
        "compact",
        "open",
        "request-write-access",
        "allow-user-chats",
        "allow-bot-chats",
        "allow-group-chats",
        "allow-channel-chats",
    }
)
_ALLOWED_BUTTON_TYPES = frozenset(
    {
        "url",
        "callback_data",
        "login_url",
        "switch_inline_query",
        "switch_inline_query_current_chat",
        "switch_inline_query_chosen_chat",
        "copy_text",
        "disabled",
        "web_app",
    }
)
_ALLOWED_BUTTON_STYLES = frozenset({"primary", "success", "danger", "link"})
_ALLOWED_CODE_LANGUAGES = re.compile(r"language-[A-Za-z0-9_+#.-]{1,32}\Z")


class RichHTMLValidationError(ValueError):
    """Raised when rich HTML is outside Telegram's supported HTML subset."""


class _TelegramRichHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []
        self.block_count = 0
        self.media_count = 0
        self.table_row_columns: list[int] = []
        self.button_row_counts: list[int] = []

    def fail(self, message: str) -> None:
        line, column = self.getpos()
        raise RichHTMLValidationError(f"{message} (line {line}, column {column + 1}).")

    def _parent(self) -> str | None:
        return self.stack[-1] if self.stack else None

    def _validate_parent(self, tag: str) -> None:
        parent = self._parent()
        allowed: dict[str, set[str]] = {
            "li": {"ul", "ol"},
            "summary": {"details"},
            "caption": {"table"},
            "tr": {"table"},
            "td": {"tr"},
            "th": {"tr"},
            "figcaption": {"figure", "tg-collage", "tg-slideshow"},
            "cite": {"blockquote", "aside", "figcaption"},
            "tg-button": {"p", "tg-button-row"},
            "input": {"li"},
        }
        if tag in allowed and parent not in allowed[tag]:
            self.fail(f"<{tag}> is not allowed inside <{parent or 'message'}>")
        if parent == "tr" and tag not in {"td", "th"}:
            self.fail("Only <td> and <th> are allowed inside <tr>")
        if parent == "table" and tag not in {"caption", "tr"}:
            self.fail("Only <caption> and <tr> are allowed directly inside <table>")
        if parent in {"ul", "ol"} and tag != "li":
            self.fail(f"Only <li> is allowed directly inside <{parent}>")
        if parent == "tg-button-row" and tag != "tg-button":
            self.fail("Only <tg-button> is allowed inside <tg-button-row>")
        if (
            parent == "details"
            and tag == "summary"
            and any(item == "summary" for item in self.stack)
        ):
            self.fail("A <details> block may contain only one <summary>")
        if parent in {"tg-collage", "tg-slideshow"} and tag not in {
            "img",
            "video",
            "audio",
            "tg-document",
            "figcaption",
        }:
            self.fail(f"Only media and <figcaption> are allowed inside <{parent}>")
        if parent == "figure" and tag not in {
            "img",
            "video",
            "audio",
            "tg-document",
            "tg-map",
            "figcaption",
        }:
            self.fail("Only media and <figcaption> are allowed inside <figure>")
        if parent in {"td", "th"} and tag not in INLINE_TAGS and tag not in {"br"}:
            self.fail("Table cells support inline formatting only")
        if parent == "pre" and tag != "code":
            self.fail("Only a nested <code> tag is allowed inside <pre>")
        if parent == "code":
            self.fail("HTML tags cannot be nested inside <code>")
        if parent in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "footer"} and tag in BLOCK_TAGS - {
            "br",
            "hr",
            "img",
            "tg-button",
            "input",
            "tg-map",
        }:
            self.fail(f"Block tag <{tag}> cannot be nested inside <{parent}>")

    @staticmethod
    def _attrs_dict(attrs: list[tuple[str, str | None]]) -> dict[str, str | None]:
        result: dict[str, str | None] = {}
        for key, value in attrs:
            if key in result:
                raise RichHTMLValidationError(f"Duplicate attribute '{key}' is not allowed.")
            result[key] = value
        return result

    def _validate_attrs(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> dict[str, str | None]:
        try:
            values = self._attrs_dict(attrs)
        except RichHTMLValidationError as exc:
            self.fail(str(exc))
        for key, value in values.items():
            if key.startswith("on") or key not in _ALLOWED_ATTRIBUTES.get(tag, frozenset()):
                self.fail(
                    f"Unsupported attribute '{key}' (Attribute '{key}' is not supported on <{tag}>)"
                )
            if value is None and key not in _BOOLEAN_ATTRIBUTES:
                self.fail(f"Attribute '{key}' requires a value")
        return values

    def _validate_url(self, value: str, *, link: bool = False) -> None:
        if value.startswith("#"):
            if not re.fullmatch(r"#[A-Za-z0-9_.:-]{1,128}", value):
                self.fail("Invalid in-message anchor")
            return
        parsed = urlsplit(value)
        allowed = {"http", "https"}
        if link:
            allowed.update({"mailto", "tel", "tg"})
        if parsed.scheme.lower() not in allowed:
            self.fail(
                "Link URLs and media URLs must use HTTP(S) or supported Telegram link schemes"
            )
        if parsed.scheme.lower() in {"http", "https"} and not parsed.netloc:
            self.fail("A valid network URL is required")
        if parsed.scheme.lower() == "tg" and not value.startswith("tg://user?id="):
            self.fail("Only tg://user?id=... is supported for ordinary links")

    def _validate_tag_specific(self, tag: str, values: dict[str, str | None]) -> None:
        required: dict[str, tuple[str, ...]] = {
            "img": ("src",),
            "video": ("src",),
            "audio": ("src",),
            "tg-document": ("src",),
            "tg-map": ("lat", "long"),
            "tg-emoji": ("emoji-id",),
            "tg-reference": ("name",),
            "tg-time": ("unix",),
            "tg-button": ("type",),
        }
        for name in required.get(tag, ()):
            if not values.get(name):
                self.fail(f"<{tag}> requires the '{name}' attribute")

        if tag == "a":
            if not values.get("href") and not values.get("name"):
                self.fail("<a> requires href or name")
            if values.get("href") and values.get("name"):
                self.fail("<a> cannot combine href and name")
            if values.get("href"):
                self._validate_url(str(values["href"]), link=True)
            if values.get("name") and not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", str(values["name"])
            ):
                self.fail("Invalid anchor name")
        elif tag in {"img", "video", "audio", "tg-document"}:
            source = str(values["src"])
            if tag == "img" and source.startswith("tg://emoji?id="):
                emoji_id = source.split("=", 1)[1]
                if not emoji_id.isdigit():
                    self.fail("Custom emoji media source requires a numeric ID")
            else:
                self._validate_url(source)
        elif tag == "code" and values.get("class"):
            if not _ALLOWED_CODE_LANGUAGES.fullmatch(str(values["class"])):
                self.fail("Code class must use class='language-NAME'")
            if self._parent() != "pre":
                self.fail("A language class is valid only on <code> nested inside <pre>")
        elif tag == "ol":
            if values.get("type") not in {None, "1", "a", "A", "i", "I"}:
                self.fail("<ol type> must be one of 1, a, A, i, or I")
            if values.get("start") and not re.fullmatch(r"-?\d{1,9}", str(values["start"])):
                self.fail("Invalid ordered-list start value")
        elif tag == "li":
            if values.get("type") not in {None, "1", "a", "A", "i", "I"}:
                self.fail("<li type> must be one of 1, a, A, i, or I")
            if values.get("value") and not re.fullmatch(r"-?\d{1,9}", str(values["value"])):
                self.fail("Invalid list-item value")
        elif tag == "input":
            if values.get("type") != "checkbox":
                self.fail("Only checkbox inputs are supported")
        elif tag in {"td", "th"}:
            if values.get("align") not in {None, "left", "center", "right"}:
                self.fail("Table cell align must be left, center, or right")
            if values.get("valign") not in {None, "top", "middle", "bottom"}:
                self.fail("Table cell valign must be top, middle, or bottom")
            for key in ("colspan", "rowspan"):
                if values.get(key) and (
                    not str(values[key]).isdigit() or int(str(values[key])) < 1
                ):
                    self.fail(f"Table cell {key} must be a positive integer")
            current = self.table_row_columns[-1] if self.table_row_columns else 0
            span = int(str(values.get("colspan") or "1"))
            current += span
            if current > MAX_RICH_TABLE_COLUMNS:
                self.fail(f"Tables cannot exceed {MAX_RICH_TABLE_COLUMNS} columns per row")
            if self.table_row_columns:
                self.table_row_columns[-1] = current
        elif tag == "tg-map":
            try:
                lat = float(str(values["lat"]))
                lon = float(str(values["long"]))
            except (TypeError, ValueError):
                self.fail("Map latitude and longitude must be numeric")
            if not -90 <= lat <= 90 or not -180 <= lon <= 180:
                self.fail("Map coordinates are outside valid ranges")
            if values.get("zoom") is not None and (
                not str(values["zoom"]).isdigit() or not 0 <= int(str(values["zoom"])) <= 24
            ):
                self.fail("Map zoom must be between 0 and 24")
            for dimension in ("width", "height"):
                if values.get(dimension) is not None and (
                    not str(values[dimension]).isdigit()
                    or not 0 <= int(str(values[dimension])) <= 10_000
                ):
                    self.fail(f"Map {dimension} must be between 0 and 10000")
            width = int(str(values["width"])) if values.get("width") is not None else None
            height = int(str(values["height"])) if values.get("height") is not None else None
            if width and height and max(width / height, height / width) > 20:
                self.fail("Map width/height ratio cannot exceed 20")
        elif tag == "tg-emoji":
            if not str(values["emoji-id"]).isdigit():
                self.fail("Custom emoji ID must be numeric")
        elif tag == "tg-time":
            if not str(values["unix"]).lstrip("-").isdigit():
                self.fail("tg-time unix must be an integer timestamp")
            date_format = str(values.get("format") or "")
            if date_format and not re.fullmatch(r"(?:r|w?[dD]?[tT]?)", date_format):
                self.fail("tg-time format must match the Telegram date-time format grammar")
        elif tag == "tg-button":
            button_type = str(values["type"])
            if button_type not in _ALLOWED_BUTTON_TYPES:
                self.fail("Unsupported button type for channel publishing")
            if values.get("style") not in {None, *_ALLOWED_BUTTON_STYLES}:
                self.fail("Unsupported button style")
            if button_type in {"url", "login_url"}:
                if not values.get("url"):
                    self.fail(f"Button type {button_type} requires url")
                button_url = str(values["url"])
                self._validate_url(button_url, link=(button_type == "url"))
                if button_type == "login_url" and urlsplit(button_url).scheme.lower() not in {
                    "http",
                    "https",
                }:
                    self.fail("login_url buttons require an HTTP(S) URL")
            if button_type == "callback_data":
                data_value = values.get("data")
                if not data_value:
                    self.fail("callback_data buttons require data")
                if len(str(data_value).encode("utf-8")) > 64:
                    self.fail("callback_data cannot exceed 64 bytes")
            if (
                button_type
                in {
                    "switch_inline_query",
                    "switch_inline_query_current_chat",
                    "switch_inline_query_chosen_chat",
                }
                and values.get("query") is None
            ):
                self.fail(f"{button_type} buttons require query")
            if button_type == "copy_text":
                copy_text = values.get("text")
                if copy_text is None:
                    self.fail("copy_text buttons require text")
                if len(str(copy_text)) > 256:
                    self.fail("copy_text cannot exceed 256 characters")
            if button_type == "web_app":
                self.fail(
                    "web_app buttons are private-chat-only and cannot be used in channel posts"
                )
        elif tag == "tg-button-row":
            if values.get("align") not in {None, "left", "center", "right"}:
                self.fail("Button row align must be left, center, or right")
        elif tag == "tg-reference":
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", str(values["name"])):
                self.fail("Invalid reference name")
        elif tag == "tg-math-block":
            pass

    def _start(self, tag: str, attrs: list[tuple[str, str | None]], *, self_closing: bool) -> None:
        if tag not in SUPPORTED_TAGS:
            self.fail(f"Unsupported HTML tag <{tag}>")
        if len(self.stack) >= MAX_RICH_NESTING:
            self.fail(f"Rich HTML nesting cannot exceed {MAX_RICH_NESTING} levels")
        self._validate_parent(tag)
        values = self._validate_attrs(tag, attrs)
        self._validate_tag_specific(tag, values)

        if tag in BLOCK_TAGS:
            self.block_count += 1
            if self.block_count > MAX_RICH_BLOCKS:
                self.fail(f"Rich messages cannot exceed {MAX_RICH_BLOCKS} blocks")
        if tag in MEDIA_TAGS:
            self.media_count += 1
            if self.media_count > MAX_RICH_MEDIA:
                self.fail(f"Rich messages cannot exceed {MAX_RICH_MEDIA} media blocks")
        if tag == "tr":
            self.table_row_columns.append(0)
        if tag == "tg-button-row":
            self.button_row_counts.append(0)
        elif tag == "tg-button" and self.button_row_counts:
            self.button_row_counts[-1] += 1

        if tag not in VOID_TAGS and not self_closing:
            self.stack.append(tag)
        elif tag == "tr" and self.table_row_columns:
            self.table_row_columns.pop()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            self.fail(f"Void tag <{tag}> must not have a closing tag")
        if not self.stack:
            self.fail(f"Unexpected closing tag </{tag}>")
        if self.stack[-1] != tag:
            self.fail(f"Mismatched closing tag </{tag}> does not match <{self.stack[-1]}>")
        if tag == "tr" and self.table_row_columns:
            self.table_row_columns.pop()
        if tag == "tg-button-row":
            count = self.button_row_counts.pop() if self.button_row_counts else 0
            if count == 0:
                self.fail("A <tg-button-row> must contain at least one button")
            if count > 8:
                self.fail("A <tg-button-row> cannot contain more than 8 buttons")
        self.stack.pop()

    def handle_entityref(self, name: str) -> None:
        if name not in NAMED_ENTITIES:
            self.fail(f"Named HTML entity '&{name};' is not supported by Telegram")

    def handle_charref(self, name: str) -> None:
        try:
            codepoint = int(name[1:], 16) if name.lower().startswith("x") else int(name, 10)
            if codepoint < 0 or codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                raise ValueError
        except ValueError:
            self.fail("Invalid numeric HTML entity")

    def handle_comment(self, data: str) -> None:
        self.fail("HTML comments are not supported in published Rich HTML")

    def handle_decl(self, decl: str) -> None:
        self.fail("HTML declarations and doctypes are not supported")

    def handle_pi(self, data: str) -> None:
        self.fail("Processing instructions are not supported")

    def close(self) -> None:
        super().close()
        if self.stack:
            self.fail(f"Unclosed HTML tag <{self.stack[-1]}>")
        if self.table_row_columns:
            self.fail("Unclosed table row")
        if self.button_row_counts:
            self.fail("Unclosed button row")


def validate_rich_html(html_content: str) -> str:
    "Validate Telegram's supported persistent Rich HTML subset and return it unchanged."
    if not isinstance(html_content, str):
        raise TypeError("Rich HTML content must be a string")
    source = html_content.strip()
    if not source:
        raise RichHTMLValidationError("HTML content cannot be empty")
    if len(source.encode("utf-8")) > MAX_RICH_HTML_LENGTH:
        raise RichHTMLValidationError(
            f"Rich HTML content cannot exceed {MAX_RICH_HTML_LENGTH} UTF-8 bytes"
        )
    parser = _TelegramRichHTMLParser()
    try:
        parser.feed(source)
        parser.close()
    except RichHTMLValidationError:
        raise
    except Exception as exc:  # HTMLParser may raise on malformed input.
        raise RichHTMLValidationError("Malformed rich HTML") from exc
    return source


__all__ = [
    "MAX_RICH_HTML_LENGTH",
    "MAX_RICH_BLOCKS",
    "MAX_RICH_MEDIA",
    "MAX_RICH_TABLE_COLUMNS",
    "MAX_RICH_NESTING",
    "SUPPORTED_TAGS",
    "RichHTMLValidationError",
    "validate_rich_html",
]
