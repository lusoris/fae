#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Verify a built static documentation site is self-contained and has a root index.html.

Reads HTML (``.html``, ``.htm``), SVG (``.svg``) and CSS (``.css``, ``<style>`` blocks,
inline ``style`` attributes and SVG CSS presentation attributes ``fill``, ``stroke``,
``filter``, ``mask``, ``clip-path``, ``marker``, ``marker-start``, ``marker-mid``,
``marker-end`` and ``cursor``). Non-markup and non-CSS asset files stay unread. JavaScript
is not read (neither ``.js`` files nor inline ``<script>`` bodies or event-handler
attributes), so a network load started by a script at runtime is not found.

Walks the built site directory iteratively without following symlinks (bounded by
``MAX_DIRS`` directories, ``MAX_DIR_ENTRIES`` directory entries per folder,
``MAX_SITE_FILES`` regular files and ``MAX_FILE_BYTES`` bytes per scanned file) and
requires ``index.html`` as a regular non-symlink file at the site root. External URLs
are detected by ``http:``, ``https:`` and protocol-relative ``//`` prefixes after
stripping outer ASCII C0/space, removing inner tabs/CR/LF and mapping every backslash to
``/``.

Opaque data: and javascript: stylesheet links, XML instructions and CSS imports
report an unchecked stylesheet. XML href values are also checked after decoding references.

Markup checks cover ``<script>``, ``<link>``, ``<?xml-stylesheet?>``, ``<img>``,
``<image>`` (including HTML ``src`` and ``srcset`` alongside ``href`` and prefixed
``:href``), ``<source>``, ``<input>``, ``srcset``, ``imagesrcset``, ``<video poster>``,
``<video src>``, ``<audio src>``, ``<track src>``, ``background`` on ``<body>``,
``<table>``, ``<thead>``, ``<tbody>``, ``<tfoot>``, ``<tr>``, ``<td>``, ``<th>``,
``<col>`` and ``<colgroup>``, ``<base href>`` (``external base``),
``<meta http-equiv="refresh">`` (``external refresh``), ``<iframe>``, ``<frame>``,
``<embed>``, ``<object>``, ``<feImage>``, ``<use>``, ``<font-face-uri>`` and SVG
``<set>`` and ``<animate>`` (checking ``to``, ``from``, ``by`` and each ``;``-separated
part of ``values`` within ``MAX_VALUES_PARTS`` as ``external image`` when
``attributeName`` is ``href`` or ends in ``:href``, and with ``scan_css`` otherwise).
Other SVG animation tags (such as ``<animateMotion>``, ``<mpath>`` and
``<animateTransform>``) stay unread beyond their CSS presentation attributes. Embedded
documents that are not recursively parsed fail closed: ``<iframe srcdoc>`` faults as
``iframe srcdoc is not checked``, ``src`` on ``<iframe>``, ``<frame>`` and ``<embed>`` or
``data`` on ``<object>`` starting with ``data:`` or ``javascript:`` (under the same URL
normalization, any case) faults as ``embedded document is not checked``, and any
``<![CDATA[`` in ``.html`` or ``.htm`` faults as
``CDATA section in HTML is not checked``. In ``.svg``, CDATA sections inside ``<style>``
are unwrapped and scanned as CSS, while CDATA sections outside ``<style>`` stay plain XML
character data, and any ``<!ENTITY`` faults as ``entity declaration in SVG is not checked``
(an XML entity can hold an address). ``<style>`` text is scanned raw first, and when ``html.unescape`` changes
it, the unescaped CSS is scanned too and only faults not already found are added.

Element names are compared without their XML namespace prefix. Duplicate exact lowercase
attribute names keep their first value, while every distinct prefixed ``:href`` attribute
is checked. ``srcset`` and ``imagesrcset`` candidates are parsed per the HTML standard
(skipping leading ASCII whitespace and commas, taking the non-whitespace URL run, ending
the candidate on trailing commas, and otherwise skipping the descriptor up to the next
comma outside parentheses). Fails closed when an element exceeds ``MAX_ATTRS`` attributes,
a ``srcset`` exceeds ``MAX_SRCSET_PARTS`` candidates, an animation ``values`` list exceeds
``MAX_VALUES_PARTS`` parts, or a ``<style>`` block exceeds ``MAX_STYLE_CHUNKS`` segments.
Plain ``<a href>`` and ``<area href>`` anchors and ``<link>`` tags whose ``rel`` tokens
lie strictly within ``canonical`` and ``sitemap`` (with no ``as`` attribute) are permitted
unless they carry an external ``imagesrcset`` or CSS attribute.

CSS scanning decodes backslash escapes outside strings (so escaped quotes do not open
strings and escaped identifiers or ``@``-keywords such as ``u\\72l(``, ``@\\69mport`` and
``@font-f\\61 ce`` match their decoded lower-case names), terminates strings at unescaped
``\\n``, ``\\r`` or ``\\f``, ignores ``@namespace`` declarations (optional prefix plus a
quoted string or ``url()``, which load nothing) while scanning CSS after ``;``, checks
``@import`` and ``url()`` targets, and faults external string URLs at any parenthesis
depth inside ``image-set()``, ``-webkit-image-set()``, ``image()``, ``cross-fade()``,
``-webkit-cross-fade()`` and ``src()`` as ``external css url()`` while allowing strings
outside those calls (such as ``content``) and non-URL strings inside them (such as
``type("image/png")``). Sanitizes control and non-printable characters in up to
``MAX_REPORTED_FAULTS`` emitted diagnostic lines and exits 1 on any fault or CLI usage
error.
"""

from __future__ import annotations

from collections.abc import Sequence
import dataclasses
import html
from html.parser import HTMLParser
import itertools
import os
from pathlib import Path
import re
import stat
import sys

MAX_SITE_FILES = 10_000
MAX_DIRS = 2_000
MAX_DIR_ENTRIES = 10_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_STYLE_CHUNKS = 65_536
MAX_ATTRS = 256
MAX_SRCSET_PARTS = 256
MAX_VALUES_PARTS = 256
MAX_DISPLAY_CHARS = 200
MAX_REPORTED_FAULTS = 1_000

MARKUP_SUFFIXES = frozenset({".html", ".htm", ".svg"})
ALLOWED_LINK_RELS = frozenset({"canonical", "sitemap"})
FONT_SUFFIXES = (".woff2", ".woff", ".ttf", ".otf", ".eot")
HEX_CHARS = frozenset("0123456789abcdefABCDEF")
IDENT_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
HTML_SPACE = " \t\n\r\f"
HTML_SPACE_OR_COMMA = " \t\n\r\f,"
CDATA_OPEN = "<![CDATA["
ENTITY_OPEN = "<!entity"
_BG_IMAGE_RULE: tuple[tuple[tuple[str, ...], str], ...] = ((("background",), "external image"),)
TAG_ATTR_RULES: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "script": ((("src", "href", ":href"), "external script"),),
    "iframe": ((("src",), "external iframe"),),
    "frame": ((("src",), "external iframe"),),
    "embed": ((("src",), "external iframe"),),
    "object": ((("data",), "external iframe"),),
    "video": ((("poster",), "external image"), (("src",), "external media")),
    "audio": ((("src",), "external media"),),
    "track": ((("src",), "external media"),),
    "body": _BG_IMAGE_RULE,
    "table": _BG_IMAGE_RULE,
    "thead": _BG_IMAGE_RULE,
    "tbody": _BG_IMAGE_RULE,
    "tfoot": _BG_IMAGE_RULE,
    "tr": _BG_IMAGE_RULE,
    "td": _BG_IMAGE_RULE,
    "th": _BG_IMAGE_RULE,
    "col": _BG_IMAGE_RULE,
    "colgroup": _BG_IMAGE_RULE,
    "base": ((("href",), "external base"),),
    "img": ((("src",), "external image"),),
    "source": ((("src",), "external image"),),
    "input": ((("src",), "external image"),),
    "image": ((("href", ":href", "src"), "external image"),),
    "feimage": ((("href", ":href"), "external image"),),
    "use": ((("href", ":href"), "external image"),),
    "font-face-uri": ((("href", ":href"), "external font"),),
}
EMBED_DOC_ATTRS: dict[str, str] = {
    "iframe": "src",
    "frame": "src",
    "embed": "src",
    "object": "data",
}
CSS_PRESENTATION_ATTRS = (
    "style",
    "fill",
    "stroke",
    "filter",
    "mask",
    "clip-path",
    "marker",
    "marker-start",
    "marker-mid",
    "marker-end",
    "cursor",
)
URL_STRING_FUNCTIONS = frozenset({
    "image-set",
    "-webkit-image-set",
    "image",
    "cross-fade",
    "-webkit-cross-fade",
    "src",
})
IMAGE_SRCSET_TAGS = frozenset({"img", "image", "source", "input"})
ANIMATION_TAGS = frozenset({"set", "animate"})
PI_HREF_RE = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
C0_AND_SPACE = "".join(chr(code) for code in range(0x21))  # bound: 33 ASCII C0 and space chars


@dataclasses.dataclass
class _CssState:
    """Mutable cursor, brace/paren depth and @font-face or URL-function scope in one CSS text."""

    pos: int = 0
    brace_depth: int = 0
    pending_font_face: bool = False
    font_face_depth: int = 0
    paren_depth: int = 0
    url_fn_depth: int = 0


def _local_tag(tag: str) -> str:
    """Return the lower-case element name without its XML namespace prefix (svg:script gives script)."""
    return tag.lower().rpartition(":")[2]


def _attr_matches(attr_key: str, patterns: tuple[str, ...]) -> bool:
    """Return True when lower-case attr_key matches an exact name or ':href' suffix pattern."""
    for pattern in patterns:  # bound: at most three attribute patterns per rule
        if pattern == ":href":
            if attr_key.endswith(":href"):
                return True
        elif attr_key == pattern:
            return True
    return False


def _escape_char(ch: str) -> str:
    """Return ch unchanged when printable (space or above, excluding DEL), else a backslash escape."""
    code = ord(ch)
    if code >= 0x20 and code != 0x7F and ch.isprintable():
        return ch
    if code <= 0xFF:
        return f"\\x{code:02x}"
    if code <= 0xFFFF:
        return f"\\u{code:04x}"
    return f"\\U{code:08x}"


def _sanitize(text: str) -> str:
    """Escape control and non-printable characters and cap diagnostic text at MAX_DISPLAY_CHARS."""
    pieces: list[str] = []
    for ch in text[:MAX_DISPLAY_CHARS]:  # bound: MAX_DISPLAY_CHARS characters
        pieces.append(_escape_char(ch))
    if len(text) > MAX_DISPLAY_CHARS:
        pieces.append("...")
    return "".join(pieces)


def _format_fault(rel_path: str, kind: str, detail: str = "") -> str:
    """Format one single-line sanitized fault diagnostic for rel_path."""
    safe_path = _sanitize(rel_path)
    if not detail:
        return f"{safe_path}: {kind}"
    return f"{safe_path}: {kind} ({_sanitize(detail)})"


def _normalize_url(raw: str) -> str:
    """Strip outer C0/space and inner tab/CR/LF, map \\ to /, and lower-case."""
    trimmed = raw.strip(C0_AND_SPACE)
    return trimmed.replace("\t", "").replace("\r", "").replace("\n", "").replace("\\", "/").lower()


def is_external_url(raw: str) -> bool:
    """Strip outer C0/space and inner tab/CR/LF, map \\ to /, and test http:, https: or // prefixes."""
    return _normalize_url(raw).startswith(("http:", "https:", "//"))


def _is_unchecked_embed_url(raw: str) -> bool:
    """Return True when raw starts with data: or javascript: after is_external_url normalization."""
    return _normalize_url(raw).startswith(("data:", "javascript:"))


def _consume_hex_escape(raw: str, pos: int) -> tuple[str, int]:
    """Decode a 1-to-6-digit CSS hex escape and optional trailing whitespace at raw[pos]."""
    end = pos
    for _ in range(6):  # bound: CSS hex escapes take at most 6 hex digits
        if end >= len(raw) or raw[end] not in HEX_CHARS:
            break
        end += 1
    code = int(raw[pos:end], 16)
    if raw[end : end + 2] == "\r\n":
        end += 2
    elif end < len(raw) and raw[end] in " \t\r\n\f":
        end += 1
    valid = 0 < code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF)
    return (chr(code) if valid else "\uFFFD"), end


def _consume_css_escape(raw: str, pos: int) -> tuple[str, int]:
    """Decode one CSS backslash escape starting after the backslash at raw[pos]."""
    if pos >= len(raw):
        return "\\", pos
    first = raw[pos]
    if first in "\r\n\f":
        return "", (pos + 2 if raw[pos : pos + 2] == "\r\n" else pos + 1)
    if first in HEX_CHARS:
        return _consume_hex_escape(raw, pos)
    return first, pos + 1


def _skip_css_trivia(css: str, pos: int) -> int:
    """Advance pos past ASCII whitespace and CSS block comments."""
    limit = len(css)
    for _ in range(limit - pos + 1):  # bound: remaining CSS characters
        if pos < limit and css[pos] in " \t\r\n\f":
            pos += 1
        elif css.startswith("/*", pos):
            close = css.find("*/", pos + 2)
            pos = limit if close < 0 else close + 2
        else:
            break
    return pos


def _read_css_string(css: str, pos: int) -> tuple[str, int]:
    """Read a quoted CSS string starting at css[pos], ending early at an unescaped newline."""
    quote = css[pos]
    pos += 1
    limit = len(css)
    chars: list[str] = []
    for _ in range(limit - pos + 1):  # bound: remaining CSS characters
        if pos >= limit or css[pos] in "\r\n\f":
            break
        if css[pos] == quote:
            return "".join(chars), pos + 1
        if css[pos] == "\\":
            decoded, pos = _consume_css_escape(css, pos + 1)
            chars.append(decoded)
        else:
            chars.append(css[pos])
            pos += 1
    return "".join(chars), pos


def _is_css_escape_start(css: str, pos: int) -> bool:
    """Return True when css[pos] is a backslash starting a CSS escape outside a string."""
    return css[pos] == "\\" and (pos + 1 >= len(css) or css[pos + 1] not in "\r\n\f")


def _is_ident_char(ch: str) -> bool:
    """Return True when ch is an unescaped CSS identifier character (ASCII ident or non-ASCII)."""
    return ch in IDENT_CHARS or ord(ch) >= 0x80


def _is_ident_start(css: str, pos: int) -> bool:
    """Return True when css[pos] starts a CSS identifier or backslash escape sequence."""
    return _is_ident_char(css[pos]) or _is_css_escape_start(css, pos)


def _read_css_ident(css: str, pos: int) -> tuple[str, int]:
    """Read and decode one CSS identifier (with backslash escapes) starting at css[pos]."""
    limit = len(css)
    chars: list[str] = []
    for _ in range(limit - pos + 1):  # bound: remaining CSS characters
        if pos >= limit:
            break
        if _is_css_escape_start(css, pos):
            decoded, pos = _consume_css_escape(css, pos + 1)
            chars.append(decoded)
        elif _is_ident_char(css[pos]):
            chars.append(css[pos])
            pos += 1
        else:
            break
    return "".join(chars), pos


def _read_unquoted_css_url(css: str, pos: int) -> tuple[str, int]:
    """Read unquoted url(...) characters up to whitespace, comment, ')' or EOF."""
    limit = len(css)
    chars: list[str] = []
    for _ in range(limit - pos + 1):  # bound: remaining CSS characters
        if pos >= limit or css[pos] in ") \t\r\n\f" or css.startswith("/*", pos):
            break
        if css[pos] == "\\":
            decoded, pos = _consume_css_escape(css, pos + 1)
            chars.append(decoded)
        else:
            chars.append(css[pos])
            pos += 1
    return "".join(chars), pos


def _read_css_url_arg(css: str, pos: int) -> tuple[str, int, bool]:
    """Read the target inside url(...) after 'url(' at css[pos]; return (value, next_pos, closed)."""
    pos = _skip_css_trivia(css, pos)
    if pos < len(css) and css[pos] in ("'", '"'):
        value, pos = _read_css_string(css, pos)
    else:
        value, pos = _read_unquoted_css_url(css, pos)
    pos = _skip_css_trivia(css, pos)
    closed = pos < len(css) and css[pos] == ")"
    return value, (pos + 1 if closed else pos), closed


def _css_url_kind(in_font_face: bool, url: str) -> str:
    """Classify an external CSS url() as an external font or general external css url()."""
    path_only = url.split("#", 1)[0].split("?", 1)[0].strip().lower()
    if in_font_face or path_only.endswith(FONT_SUFFIXES):
        return "external font"
    return "external css url()"


def _consume_css_string_or_url(css: str, pos: int, state: _CssState) -> tuple[str, bool]:
    """Consume a CSS string or url(...) starting at css[pos]; return (target, matched)."""
    if pos < len(css) and css[pos] in ("'", '"'):
        target, state.pos = _read_css_string(css, pos)
        return target, True
    if pos < len(css) and _is_ident_start(css, pos):
        ident, end_pos = _read_css_ident(css, pos)
        if ident.lower() == "url" and end_pos < len(css) and css[end_pos] == "(":
            target, state.pos, closed = _read_css_url_arg(css, end_pos + 1)
            if not closed:
                state.paren_depth += 1
            return target, True
    return "", False


def _consume_css_import(css: str, state: _CssState, rel_path: str, faults: list[str]) -> None:
    """Consume the target after @import at css[state.pos:] and flag external or unchecked stylesheets."""
    pos = _skip_css_trivia(css, state.pos)
    target, matched = _consume_css_string_or_url(css, pos, state)
    if matched and _is_unchecked_embed_url(target):
        faults.append(_format_fault(rel_path, "unchecked stylesheet"))
    elif matched and is_external_url(target):
        faults.append(_format_fault(rel_path, "external css @import", target))


def _consume_css_namespace(css: str, state: _CssState) -> None:
    """Consume an optional namespace prefix and the non-loading string or url() of @namespace."""
    pos = _skip_css_trivia(css, state.pos)
    _target, matched = _consume_css_string_or_url(css, pos, state)
    if matched or pos >= len(css) or not _is_ident_start(css, pos):
        return
    _prefix, after_prefix = _read_css_ident(css, pos)
    if after_prefix < len(css) and css[after_prefix] == "(":
        return
    state.pos = after_prefix
    next_pos = _skip_css_trivia(css, state.pos)
    _consume_css_string_or_url(css, next_pos, state)


def _step_css_at_rule(css: str, state: _CssState, rel_path: str, faults: list[str]) -> None:
    """Decode the keyword after '@' and handle @import, @font-face and @namespace directives."""
    if state.pos + 1 >= len(css) or not _is_ident_start(css, state.pos + 1):
        state.pos += 1
        return
    at_name, state.pos = _read_css_ident(css, state.pos + 1)
    lower_at = at_name.lower()
    if lower_at == "import":
        _consume_css_import(css, state, rel_path, faults)
    elif lower_at == "font-face":
        state.pending_font_face = True
    elif lower_at == "namespace" and state.paren_depth == 0:
        _consume_css_namespace(css, state)


def _step_css_brace(ch: str, state: _CssState) -> None:
    """Update brace depth and @font-face block tracking for '{', '}' or ';'."""
    if ch == "{":
        state.brace_depth += 1
        if state.pending_font_face and state.font_face_depth == 0:
            state.font_face_depth = state.brace_depth
            state.pending_font_face = False
    elif ch == "}":
        if state.font_face_depth > 0 and state.brace_depth == state.font_face_depth:
            state.font_face_depth = 0
        state.brace_depth = max(0, state.brace_depth - 1)
        state.pending_font_face = False
    elif ch == ";":
        state.pending_font_face = False
    state.pos += 1


def _step_css_paren(ch: str, state: _CssState) -> None:
    """Update parenthesis depth and active URL-string function scope for '(' or ')'."""
    if ch == "(":
        state.paren_depth += 1
    else:
        if state.url_fn_depth > 0 and state.paren_depth == state.url_fn_depth:
            state.url_fn_depth = 0
        state.paren_depth = max(0, state.paren_depth - 1)
    state.pos += 1


def _step_css_ident(css: str, state: _CssState, rel_path: str, faults: list[str]) -> None:
    """Decode one CSS identifier and handle url() or URL-string function calls."""
    ident, end_pos = _read_css_ident(css, state.pos)
    state.pos = end_pos
    if end_pos >= len(css) or css[end_pos] != "(":
        return
    lower_name = ident.lower()
    if lower_name == "url":
        target, state.pos, closed = _read_css_url_arg(css, end_pos + 1)
        if not closed:
            state.paren_depth += 1
        if is_external_url(target):
            kind = _css_url_kind(state.font_face_depth > 0, target)
            faults.append(_format_fault(rel_path, kind, target))
    else:
        state.paren_depth += 1
        if lower_name in URL_STRING_FUNCTIONS and state.url_fn_depth == 0:
            state.url_fn_depth = state.paren_depth
        state.pos = end_pos + 1


def scan_css(css: str, rel_path: str) -> list[str]:
    """Scan CSS for external or unchecked @import targets, url() values and URL-string function calls."""
    faults: list[str] = []
    state = _CssState()
    limit = len(css)
    for _ in range(limit + 1):  # bound: len(css) + 1 scanner steps
        if state.pos >= limit:
            break
        ch = css[state.pos]
        if ch in " \t\r\n\f" or css.startswith("/*", state.pos):
            state.pos = _skip_css_trivia(css, state.pos)
        elif ch in ("'", '"'):
            value, state.pos = _read_css_string(css, state.pos)
            if state.url_fn_depth > 0 and is_external_url(value):
                faults.append(_format_fault(rel_path, "external css url()", value))
        elif ch in "{};":
            _step_css_brace(ch, state)
        elif ch in "()":
            _step_css_paren(ch, state)
        elif ch == "@":
            _step_css_at_rule(css, state, rel_path, faults)
        elif _is_ident_start(css, state.pos):
            _step_css_ident(css, state, rel_path, faults)
        else:
            state.pos += 1
    return faults


def _skip_srcset_sep(value: str, pos: int) -> int:
    """Advance pos past HTML ASCII whitespace and commas between srcset candidates."""
    limit = len(value)
    for _ in range(limit - pos + 1):  # bound: remaining srcset characters
        if pos < limit and value[pos] in HTML_SPACE_OR_COMMA:
            pos += 1
        else:
            break
    return pos


def _skip_srcset_descriptor(value: str, pos: int) -> int:
    """Advance pos past a srcset descriptor up to and including the next comma outside parentheses."""
    limit = len(value)
    in_parens = False
    for _ in range(limit - pos + 1):  # bound: remaining srcset characters
        if pos >= limit:
            break
        ch = value[pos]
        pos += 1
        if in_parens:
            if ch == ")":
                in_parens = False
        elif ch == "(":
            in_parens = True
        elif ch == ",":
            break
    return pos


def _read_srcset_candidate(value: str, pos: int) -> tuple[str, int]:
    """Read one non-whitespace srcset URL at value[pos] and advance pos past its descriptor."""
    limit = len(value)
    start = pos
    for _ in range(limit - pos + 1):  # bound: remaining srcset characters
        if pos < limit and value[pos] not in HTML_SPACE:
            pos += 1
        else:
            break
    raw_url = value[start:pos]
    if raw_url.endswith(","):
        return raw_url.rstrip(","), pos
    return raw_url, _skip_srcset_descriptor(value, pos)


def _check_srcset(value: str, rel_path: str, kind: str, faults: list[str]) -> None:
    """Parse HTML srcset candidates within MAX_SRCSET_PARTS and fault external candidate URLs."""
    pos = 0
    seen = 0
    for _ in range(MAX_SRCSET_PARTS + 1):  # bound: MAX_SRCSET_PARTS + 1 candidates
        pos = _skip_srcset_sep(value, pos)
        if pos >= len(value):
            break
        seen += 1
        if seen > MAX_SRCSET_PARTS:
            faults.append(_format_fault(rel_path, f"srcset exceeds {MAX_SRCSET_PARTS} candidates"))
            break
        candidate_url, pos = _read_srcset_candidate(value, pos)
        if candidate_url and is_external_url(candidate_url):
            faults.append(_format_fault(rel_path, kind, candidate_url))


def _classify_link_fault(rels: set[str], as_hint: str) -> str:
    """Map a disallowed external <link> element to its external resource category."""
    if "stylesheet" in rels or as_hint == "style":
        return "external stylesheet"
    if as_hint == "font":
        return "external font"
    if "modulepreload" in rels or as_hint == "script":
        return "external script"
    if as_hint == "image" or "icon" in rels or "apple-touch-icon" in rels:
        return "external image"
    return "external stylesheet or link"


def _check_link_attrs(attr_map: dict[str, str], rel_path: str, faults: list[str]) -> None:
    """Check imagesrcset, unchecked stylesheets and external links except plain canonical or sitemap links."""
    imagesrcset = attr_map.get("imagesrcset", "")
    if imagesrcset:
        _check_srcset(imagesrcset, rel_path, "external image", faults)
    href = attr_map.get("href", "")
    rels = set(attr_map.get("rel", "").lower().split())
    as_hint = attr_map.get("as", "").strip().lower()
    if ("stylesheet" in rels or as_hint == "style") and _is_unchecked_embed_url(href):
        faults.append(_format_fault(rel_path, "unchecked stylesheet"))
        return
    if not is_external_url(href):
        return
    if rels and rels <= ALLOWED_LINK_RELS and not as_hint:
        return
    faults.append(_format_fault(rel_path, _classify_link_fault(rels, as_hint), href))


def _extract_refresh_url(content: str) -> str:
    """Extract the redirect URL portion from an HTML meta refresh content value, or '' if absent."""
    rest = content.lstrip(C0_AND_SPACE)
    idx = 0
    for _ in range(len(rest)):  # bound: len(rest) refresh content characters
        if rest[idx] in ";, \t\r\n\f":
            break
        idx += 1
    if idx < len(rest):
        tail = rest[idx:].lstrip(" \t\r\n\f")
        if tail[:1] in (";", ","):
            tail = tail[1:].lstrip(" \t\r\n\f")
    elif rest[:3].lower() == "url" and rest[3:].lstrip(" \t\r\n\f").startswith("="):
        tail = rest
    else:
        return ""
    if tail[:3].lower() == "url":
        after_url = tail[3:].lstrip(" \t\r\n\f")
        if after_url.startswith("="):
            tail = after_url[1:].lstrip(" \t\r\n\f")
    if tail[:1] in ("'", '"'):
        end_quote = tail.find(tail[0], 1)
        return tail[1:] if end_quote < 0 else tail[1:end_quote]
    return tail.strip(C0_AND_SPACE)


def _check_meta_attrs(attr_map: dict[str, str], rel_path: str, faults: list[str]) -> None:
    """Fault <meta http-equiv="refresh"> elements whose content names an external URL."""
    if attr_map.get("http-equiv", "").strip().lower() != "refresh":
        return
    target = _extract_refresh_url(attr_map.get("content", ""))
    if target and is_external_url(target):
        faults.append(_format_fault(rel_path, "external refresh", target))


def _is_href_attr_name(name: str) -> bool:
    """Return True when lower-case attribute name is 'href' or ends with ':href'."""
    return name == "href" or name.endswith(":href")


def _check_animation_single(value: str, is_href: bool, rel_path: str, faults: list[str]) -> None:
    """Check one animation value as an image URL (for href targets) or CSS text (otherwise)."""
    if not value:
        return
    if is_href:
        if is_external_url(value):
            faults.append(_format_fault(rel_path, "external image", value))
    else:
        faults.extend(scan_css(value, rel_path))


def _check_animation_attrs(attr_map: dict[str, str], rel_path: str, faults: list[str]) -> None:
    """Check SVG <set> and <animate> to, from, by and ;-separated values within MAX_VALUES_PARTS."""
    target_attr = attr_map.get("attributename", "").strip(C0_AND_SPACE).lower()
    is_href = _is_href_attr_name(target_attr)
    for key in ("to", "from", "by"):  # bound: three single-value animation attributes
        _check_animation_single(attr_map.get(key, ""), is_href, rel_path, faults)
    if "values" not in attr_map:
        return
    parts = attr_map["values"].split(";", MAX_VALUES_PARTS + 1)
    if len(parts) > MAX_VALUES_PARTS:
        faults.append(_format_fault(rel_path, f"animation values exceeds {MAX_VALUES_PARTS} parts"))
    for part in parts[:MAX_VALUES_PARTS]:  # bound: MAX_VALUES_PARTS animation value parts
        trimmed = part.strip(C0_AND_SPACE) if is_href else part
        _check_animation_single(trimmed, is_href, rel_path, faults)


def _scan_style_css(css_body: str, rel_path: str) -> list[str]:
    """Scan raw <style> CSS and, when html.unescape changes it, add new unescaped CSS faults."""
    faults = scan_css(css_body, rel_path)
    unescaped = html.unescape(css_body)
    if unescaped != css_body:
        seen = set(faults)
        for fault in scan_css(unescaped, rel_path):  # bound: len(unescaped) + 1 CSS faults
            if fault not in seen:
                faults.append(fault)
                seen.add(fault)
    return faults


class _SiteHTMLParser(HTMLParser):
    """Standard-library HTML and SVG parser recording external asset and CSS faults."""

    def __init__(self, rel_path: str) -> None:
        """Initialize parser state for rel_path with HTML character reference decoding on."""
        super().__init__(convert_charrefs=True)
        self.rel_path = rel_path
        self._is_svg = Path(rel_path).suffix.lower() == ".svg"
        self._svg_depth = 0
        self.faults: list[str] = []
        self._in_style = False
        self._style_chunks: list[str] = []
        self._style_overflow = False

    def set_cdata_mode(self, elem: str, **options: bool) -> None:
        """Keep SVG text parsed even for style, title and the special HTML plaintext tag."""
        if not self._is_svg and not self._svg_depth:
            super().set_cdata_mode(elem, **options)

    def _check_urls(self, attr_map: dict[str, str], patterns: tuple[str, ...], kind: str) -> None:
        """Record a fault of kind for each matching attribute in attr_map holding an external URL."""
        for attr_key, val in attr_map.items():  # bound: MAX_ATTRS collected attributes
            if val and _attr_matches(attr_key, patterns) and is_external_url(val):
                self.faults.append(_format_fault(self.rel_path, kind, val))

    def _check_css_attrs(self, attr_map: dict[str, str]) -> None:
        """Scan inline style and SVG CSS presentation attributes with scan_css."""
        for name in CSS_PRESENTATION_ATTRS:  # bound: 11 CSS presentation attribute names
            css_val = attr_map.get(name, "")
            if css_val:
                self.faults.extend(scan_css(css_val, self.rel_path))

    def _collect_attrs(self, lower_tag: str, attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        """Keep the first value of each exact lowercase attribute within MAX_ATTRS, faulting on overflow."""
        if len(attrs) > MAX_ATTRS:
            self.faults.append(_format_fault(self.rel_path, f"element <{lower_tag}> exceeds {MAX_ATTRS} attributes"))
        attr_map: dict[str, str] = {}
        for key, val in attrs[:MAX_ATTRS]:  # bound: MAX_ATTRS attributes per element
            attr_map.setdefault(key.lower(), "" if val is None else val)
        return attr_map

    def _check_embed_doc(self, lower_tag: str, attr_map: dict[str, str]) -> None:
        """Fault iframe/frame/embed src or object data starting with data: or javascript:."""
        attr_name = EMBED_DOC_ATTRS.get(lower_tag)
        if attr_name is None:
            return
        val = attr_map.get(attr_name, "")
        if val and _is_unchecked_embed_url(val):
            self.faults.append(_format_fault(self.rel_path, "embedded document is not checked", val))

    def _append_style_chunk(self, chunk: str) -> None:
        """Append one CSS text segment to the active <style> buffer within MAX_STYLE_CHUNKS."""
        if len(self._style_chunks) < MAX_STYLE_CHUNKS:
            self._style_chunks.append(chunk)
        else:
            self._style_overflow = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Check resource-loading attributes, inline CSS attributes and opening <style> blocks."""
        lower_tag = _local_tag(tag)
        if lower_tag == "svg":
            self._svg_depth += 1
        attr_map = self._collect_attrs(lower_tag, attrs)
        self._check_css_attrs(attr_map)
        if lower_tag == "style":
            self._flush_style()
            self._in_style = True
            self._style_chunks = []
            self._style_overflow = False
            return
        if lower_tag in TAG_ATTR_RULES:
            for names, kind in TAG_ATTR_RULES[lower_tag]:  # bound: at most two rules per tag
                self._check_urls(attr_map, names, kind)
        if lower_tag in IMAGE_SRCSET_TAGS and "srcset" in attr_map:
            _check_srcset(attr_map["srcset"], self.rel_path, "external image", self.faults)
        if lower_tag == "iframe" and "srcdoc" in attr_map:
            self.faults.append(_format_fault(self.rel_path, "iframe srcdoc is not checked"))
        self._check_embed_doc(lower_tag, attr_map)
        if lower_tag in ANIMATION_TAGS:
            _check_animation_attrs(attr_map, self.rel_path, self.faults)
        elif lower_tag == "link":
            _check_link_attrs(attr_map, self.rel_path, self.faults)
        elif lower_tag == "meta":
            _check_meta_attrs(attr_map, self.rel_path, self.faults)

    def handle_data(self, data: str) -> None:
        """Collect <style> text, without the CDATA markers in an SVG file."""
        if not self._in_style:
            return
        self._append_style_chunk(data)

    def unknown_decl(self, data: str) -> None:
        """Collect SVG CDATA sections inside <style> (HTML CDATA is faulted in scan_markup)."""
        if self._is_svg and self._in_style and data.startswith("CDATA["):
            self._append_style_chunk(data[6:])

    def _flush_style(self) -> None:
        """Scan accumulated <style> text (raw and unescaped when distinct) and reset style state."""
        if not self._in_style:
            return
        if self._style_overflow:
            self.faults.append(_format_fault(self.rel_path, f"<style> exceeds {MAX_STYLE_CHUNKS} chunks"))
        css_body = "".join(self._style_chunks)
        self._in_style = False
        self._style_chunks = []
        self._style_overflow = False
        self.faults.extend(_scan_style_css(css_body, self.rel_path))

    def handle_endtag(self, tag: str) -> None:
        """Flush and scan CSS when a </style> closing tag is reached."""
        if _local_tag(tag) == "svg" and self._svg_depth:
            self._svg_depth -= 1
        if _local_tag(tag) == "style":
            self._flush_style()

    def handle_pi(self, data: str) -> None:
        """Check raw and decoded XML href values for external or unchecked stylesheets."""
        if not data.lstrip().lower().startswith("xml-stylesheet"):
            return
        for match in PI_HREF_RE.finditer(data):  # bound: len(data) characters
            href = match.group(1) if match.group(1) is not None else (match.group(2) or "")
            for value in (href, html.unescape(href)):
                if _is_unchecked_embed_url(value):
                    self.faults.append(_format_fault(self.rel_path, "unchecked stylesheet"))
                    break
                if is_external_url(value):
                    self.faults.append(_format_fault(self.rel_path, "external stylesheet", value))
                    break

    def close(self) -> None:
        """Finish HTML parsing and flush any unclosed <style> block at EOF."""
        super().close()
        self._flush_style()


def scan_markup(text: str, rel_path: str) -> list[str]:
    """Parse HTML or SVG text with stdlib html.parser and return all external-resource faults."""
    parser = _SiteHTMLParser(rel_path)
    if not parser._is_svg and CDATA_OPEN in text:
        for _ in range(text.count(CDATA_OPEN)):  # bound: len(text) // 9 CDATA occurrences
            parser.faults.append(_format_fault(rel_path, "CDATA section in HTML is not checked"))
    if parser._is_svg and ENTITY_OPEN in text.lower():
        parser.faults.append(_format_fault(rel_path, "entity declaration in SVG is not checked"))
    parser.feed(text)
    parser.close()
    return parser.faults


def _read_regular_utf8(path: Path, rel_path: str) -> tuple[str | None, str | None]:
    """Read up to MAX_FILE_BYTES of UTF-8 text from a non-symlink regular file."""
    try:
        info = path.lstat()
    except OSError as exc:
        return None, _format_fault(rel_path, f"cannot stat file: {exc}")
    if stat.S_ISLNK(info.st_mode):
        return None, _format_fault(rel_path, "symlink is not allowed in built site")
    if not stat.S_ISREG(info.st_mode):
        return None, _format_fault(rel_path, "not a regular file")
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        return None, _format_fault(rel_path, f"cannot read file: {exc}")
    if len(raw) > MAX_FILE_BYTES:
        return None, _format_fault(rel_path, f"file exceeds {MAX_FILE_BYTES} bytes")
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, _format_fault(rel_path, f"invalid UTF-8: {exc}")


def _list_one_directory(current: Path, site_dir: Path) -> tuple[list[os.DirEntry[str]] | None, str | None]:
    """Read at most MAX_DIR_ENTRIES + 1 entries from current without materializing unbounded folders."""
    rel_dir = current.relative_to(site_dir).as_posix() if current != site_dir else "."
    try:
        with os.scandir(current) as it:
            sliced = list(itertools.islice(it, MAX_DIR_ENTRIES + 1))
    except OSError as exc:
        return None, _format_fault(rel_dir, f"cannot list directory: {exc}")
    if len(sliced) > MAX_DIR_ENTRIES:
        return None, _format_fault(rel_dir, f"directory entry count exceeds {MAX_DIR_ENTRIES}")
    return sorted(sliced, key=lambda entry: entry.name), None


def _classify_dir_entries(
    entries: list[os.DirEntry[str]],
    site_dir: Path,
    files: list[tuple[str, Path]],
    faults: list[str],
) -> tuple[list[Path], bool]:
    """Classify directory entries into subdirectories or files; return (subdirs, hit_file_cap)."""
    subdirs: list[Path] = []
    for entry in entries[:MAX_DIR_ENTRIES]:  # bound: MAX_DIR_ENTRIES entries per directory
        entry_path = Path(entry.path)
        rel = entry_path.relative_to(site_dir).as_posix()
        if entry.is_symlink():
            faults.append(_format_fault(rel, "symlink is not allowed in built site"))
        elif entry.is_dir(follow_symlinks=False):
            subdirs.append(entry_path)
        elif entry.is_file(follow_symlinks=False):
            if len(files) >= MAX_SITE_FILES:
                faults.append(_format_fault(rel, f"file count exceeds {MAX_SITE_FILES}"))
                return subdirs, True
            files.append((rel, entry_path))
        else:
            faults.append(_format_fault(rel, "unsupported non-regular filesystem entry"))
    return subdirs, False


def _walk_site_tree(site_dir: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    """Iteratively list regular files under site_dir, faulting on symlinks or exceeded caps."""
    files: list[tuple[str, Path]] = []
    faults: list[str] = []
    pending_dirs: list[Path] = [site_dir]
    seen_dirs = 0
    for _ in range(MAX_DIRS + 1):  # bound: MAX_DIRS + 1 directories
        if not pending_dirs:
            break
        seen_dirs += 1
        if seen_dirs > MAX_DIRS:
            faults.append(_format_fault(".", f"directory count exceeds {MAX_DIRS}"))
            break
        entries, list_fault = _list_one_directory(pending_dirs.pop(), site_dir)
        if list_fault is not None or entries is None:
            if list_fault is not None:
                faults.append(list_fault)
            continue
        subdirs, hit_cap = _classify_dir_entries(entries, site_dir, files, faults)
        if hit_cap:
            break
        pending_dirs.extend(reversed(subdirs))
    return files, faults


def _has_root_index(files: list[tuple[str, Path]]) -> bool:
    """Return True when root index.html is among the collected regular files."""
    for rel, _ in files[:MAX_SITE_FILES]:  # bound: MAX_SITE_FILES collected regular files
        if rel == "index.html":
            return True
    return False


def _scan_one_file(rel: str, path: Path) -> list[str]:
    """Scan one markup or CSS file and return its faults, or [] for unscanned file suffixes."""
    suffix = path.suffix.lower()
    if suffix not in MARKUP_SUFFIXES and suffix != ".css":
        return []
    text, read_fault = _read_regular_utf8(path, rel)
    if read_fault is not None or text is None:
        return [read_fault] if read_fault is not None else []
    return scan_css(text, rel) if suffix == ".css" else scan_markup(text, rel)


def check_site(site_dir: Path) -> list[str]:
    """Check site_dir for a root index.html, absence of symlinks, and absence of external loads."""
    try:
        root_info = site_dir.lstat()
    except OSError as exc:
        return [_format_fault(str(site_dir), f"cannot inspect site directory: {exc}")]
    if stat.S_ISLNK(root_info.st_mode):
        return [_format_fault(str(site_dir), "symlink is not allowed as built site root")]
    if not stat.S_ISDIR(root_info.st_mode):
        return [_format_fault(str(site_dir), "site root is not a directory")]
    files, faults = _walk_site_tree(site_dir)
    if not _has_root_index(files):
        faults.insert(0, _format_fault("index.html", "missing index.html"))
    for rel, path in files[:MAX_SITE_FILES]:  # bound: MAX_SITE_FILES regular site files
        faults.extend(_scan_one_file(rel, path))
    return faults


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: check the given built site directory and exit 1 on any fault."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 1 or not args[0].strip():
        sys.stderr.write("usage: check.py <site_dir>\n")
        return 1
    faults = check_site(Path(args[0]))
    if not faults:
        return 0
    for fault in faults[:MAX_REPORTED_FAULTS]:  # bound: MAX_REPORTED_FAULTS reported lines
        sys.stderr.write(f"{fault}\n")
    if len(faults) > MAX_REPORTED_FAULTS:
        omitted = len(faults) - MAX_REPORTED_FAULTS
        sys.stderr.write(f"({omitted} further faults omitted)\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
