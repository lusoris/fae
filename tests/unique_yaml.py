# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Load workflow YAML with bounded depth and collections, unique keys, and an allow-list of tags.

Check event limits and explicit collection tags while composing a single
parse of the document. A collection beyond depth 64 reports its opening line.
Check each collection's size before constructing its entries and comparing
their plain scalar readings. Treat all float NaN keys in a mapping as
duplicates of one another, preserving a lone NaN key. Report repeated keys
as duplicates before checking the shared-hash limit. A ninth distinct key
with one hash reports the shared-hash fault at that key's line.
Render duplicate integer keys in hexadecimal when decimal conversion fails.

Known limits. Anchors, aliases, the explicit non-specific tag `!` and YAML
1.1 merge keys are refused by the default loader. Source inspection retains
explicit tag events, including `!`, for workflow policy diagnostics. It reads
explicitly tagged scalars as text and substitutes the default collection tag
for a mismatched collection tag. The first strict tag error detected during
composition is retained. Strict construction reuses the same composed tree
and replaces the inspected keys only after decoding succeeds.
Plain untagged scalars must agree in tag and value
between the configured PyYAML loader and the YAML 1.2 core schema.
A plain leading-zero integer that PyYAML reads in base 8 but whose decimal
reading passes Python's default digit limit fails this comparison at its
source line, before decimal conversion, whatever the runtime limit; a
disagreeing scalar past 64 characters is shown by its length.
The configured loader preserves YAML 1.2
boolean spellings, resolves signed leading-dot floats with an optional signed
exponent, and treats untagged dates as strings.
Refuse integer and float scalars containing a colon if they exceed 64
characters, before numeric conversion. An int or float scalar
that PyYAML cannot read (no digits, not a number, or more digits than
Python converts) raises a ConstructorError with the scalar's line, the
scalar (its length past 64 characters) and the conversion error's first
clause, never a built-in exception; the conversion error is not chained,
so no printed traceback repeats an oversized scalar; valid numbers decode
as before. The schema used by GitHub Actions is unverified.

YAML 1.2.2 (2021-10-01), section 10.3.2, Tag Resolution:
https://yaml.org/spec/1.2.2/#1032-tag-resolution
"""

from __future__ import annotations

import math
import re
import sys
from collections.abc import Hashable

try:
    from test_pin_oracle import MISSING_YAML
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_pin_oracle import MISSING_YAML  # type: ignore[no-redef]

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

MAX_NODES = 10_000
MAX_DEPTH = 64
MAX_SHOWN_SCALAR = 64
MAX_SHOWN_REASON = 80
MAX_SEXAGESIMAL_CHARS = 64
MAX_SHARED_HASH = 8
TAG_PREFIX = "tag:yaml.org,2002:"
BOOL_TAG = TAG_PREFIX + "bool"
MERGE_TAG = TAG_PREFIX + "merge"
BOOL_SPELLING = re.compile(r"(?:true|True|TRUE|false|False|FALSE)\Z")
CORE_NULLS = frozenset(("", "~", "null", "Null", "NULL"))
CORE_INTS = (
    (re.compile(r"[-+]?[0-9]+"), 10),
    (re.compile(r"0o[0-7]+"), 8),
    (re.compile(r"0x[0-9a-fA-F]+"), 16),
)
CORE_FLOAT = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?")
CORE_FLOAT_SPECIAL = re.compile(r"[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)")
FLOAT_TAG = TAG_PREFIX + "float"
INT_TAG = TAG_PREFIX + "int"
SIGNED_LEADING_DOT = re.compile(r"[-+]\.[0-9]+(?:[eE][-+][0-9]+)?\Z")
_NAN_KEY = object()

_BaseConstructorError = yaml.constructor.ConstructorError if yaml is not None else ValueError
_BaseSafeLoader = yaml.SafeLoader if yaml is not None else object
YAMLError = yaml.YAMLError if yaml is not None else ValueError
if yaml is not None:
    NODE_KINDS = {TAG_PREFIX + tag: yaml.ScalarNode for tag in ("str", "int", "float", "bool", "null")}
    NODE_KINDS.update({TAG_PREFIX + "seq": yaml.SequenceNode, TAG_PREFIX + "map": yaml.MappingNode})
    # YAML 1.1 repository tags (yaml.org/type) that PyYAML's SafeLoader constructs or resolves. Each has short fixed
    # text, so a deferred error for one keeps no %TAG-expanded string; fail-fast mode raises only for other tags.
    REPOSITORY_TAGS = frozenset(
        {tag for tag in _BaseSafeLoader.yaml_constructors if tag and tag.startswith(TAG_PREFIX)}
        | {
            tag
            for resolvers in _BaseSafeLoader.yaml_implicit_resolvers.values()
            for tag, _pattern in resolvers
            if tag.startswith(TAG_PREFIX)
        }
    )
    EVENT_NODE_KINDS = {
        yaml.ScalarEvent: yaml.ScalarNode,
        yaml.SequenceStartEvent: yaml.SequenceNode,
        yaml.MappingStartEvent: yaml.MappingNode,
    }


class DuplicateKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping repeats a key."""


class MergeKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping uses the YAML 1.1 `<<` merge key."""


class YamlSource:
    """Keep the composed tree, explicit tags and decoded keys from one load.

    A plain class, not a dataclass: the dataclass decorator looks the
    defining module up in `sys.modules`, which fails on Python 3.14 when
    the module is executed under another name (`runpy.run_module`).
    """

    __slots__ = ("root", "tags", "keys", "node_count", "strict_tag_error", "plain_scalars")

    def __init__(self) -> None:
        """Start with empty source metadata and no strict tag error."""
        self.root: yaml.Node | None = None
        self.tags: dict[yaml.Node, str] = {}
        self.keys: dict[yaml.Node, Hashable] = {}
        self.node_count = 0
        self.strict_tag_error: YAMLError | None = None
        self.plain_scalars: set[yaml.ScalarNode] = set()


def render_decoded_key(key: object) -> str:
    """Render decoded collections by kind and oversized decimal integers in hexadecimal."""
    kind = type(key)
    if kind is dict:
        return "mapping"
    if kind is list:
        return "sequence"
    if kind not in (str, int, float, bool, type(None)):
        return "unsupported type"
    try:
        return repr(key)
    except ValueError:
        return hex(key)


def _shown_scalar(value: str) -> str:
    """Render a scalar through 64 characters and report only its length above that."""
    return render_decoded_key(value) if len(value) <= MAX_SHOWN_SCALAR else f"of {len(value)} characters"


def _check_sequence_size(node: yaml.SequenceNode) -> None:
    """Refuse an oversized sequence before constructing its entries."""
    if len(node.value) > MAX_NODES:
        raise yaml.constructor.ConstructorError(
            "while constructing a sequence", node.start_mark,
            f"sequence exceeds {MAX_NODES} entries", node.start_mark,
        )


def _digit_limit_error(count: int) -> ValueError:
    """Return the error Python's default digit limit (sys.int_info.default_max_str_digits) raises for count digits."""
    default = sys.int_info.default_max_str_digits
    return ValueError(f"Exceeds the limit ({default} digits) for integer string conversion: value has {count} digits")


def _core_scalar(value: str) -> tuple[str, object]:
    """Resolve a plain scalar using the YAML 1.2 core schema.

    A core decimal integer with more digits than Python's default limit raises that limit's ValueError before int()
    runs, whatever the runtime limit, so a leading-zero scalar that PyYAML reads in base 8 costs no decimal
    conversion past that count (CodeRabbit 4903005613)."""
    if value in CORE_NULLS:
        return TAG_PREFIX + "null", None
    if BOOL_SPELLING.fullmatch(value):
        return BOOL_TAG, value.lower() == "true"
    for pattern, base in CORE_INTS:
        if pattern.fullmatch(value):
            digits = len(value) - value.startswith(("+", "-"))
            if base == 10 and digits > sys.int_info.default_max_str_digits:
                raise _digit_limit_error(digits)
            return TAG_PREFIX + "int", int(value, base)
    if CORE_FLOAT.fullmatch(value):
        return FLOAT_TAG, float(value)
    if CORE_FLOAT_SPECIAL.fullmatch(value):
        return FLOAT_TAG, float(value.replace(".", "", 1))
    return TAG_PREFIX + "str", value


def _agrees_with_core(node: yaml.ScalarNode, actual: object) -> bool:
    """Compare the configured PyYAML tag and scalar value with the core reading."""
    try:
        tag, expected = _core_scalar(node.value)
    except ValueError:
        # PyYAML reads a leading-zero integer in base 8; its core decimal reading raises ValueError past Python's
        # default digit limit, whatever the runtime limit, so that scalar does not agree.
        return False
    if node.tag != tag:
        return False
    if isinstance(actual, float) and isinstance(expected, float) and math.isnan(expected):
        return math.isnan(actual)
    return actual == expected


def _check_tag_kind(tag: str, actual: type[yaml.Node], mark: yaml.Mark) -> None:
    """Refuse a tag outside the allow-list or attached to the wrong node kind."""
    expected = NODE_KINDS.get(tag)
    if expected is None:
        raise yaml.constructor.ConstructorError(None, None, f"unsupported YAML tag {tag!r}", mark)
    if actual is not expected:
        raise yaml.constructor.ConstructorError(
            None, None, f"expected a {expected.id} node, but found {actual.id}", mark
        )


class _UniqueKeyLoader(_BaseSafeLoader):  # type: ignore[misc,valid-type]
    """PyYAML `SafeLoader` with event and collection bounds and strict key and scalar checks."""

    def __init__(
        self, stream: str, source: YamlSource | None = None, *, node_limit: int | None = None,
        defer_unknown_tags: bool = True,
    ) -> None:
        """Bound events by source length and accept an optional composition visit limit.

        defer_unknown_tags applies only with a source: True keeps the first explicit-tag error for
        construct_strict_yaml and composes the rest of the document; False raises the error of a tag outside
        REPOSITORY_TAGS at its event, while errors of repository tags stay deferred."""
        self._event_limit = 4 * len(stream) + 4
        self._event_count = 0
        self._node_limit = node_limit
        self._defer_unknown_tags = defer_unknown_tags
        self._node_visits = 0
        self._depth = 0
        self._plain_scalars = set() if source is None else source.plain_scalars
        self._keys = None if source is None else source.keys
        self._source = source
        super().__init__(stream)

    def scan_yaml_directive_number(self, start_mark: yaml.Mark) -> int:
        """Report version digit conversion failures at the start of the directive."""
        try:
            return super().scan_yaml_directive_number(start_mark)
        except ValueError:
            raise yaml.scanner.ScannerError(
                None, None, "YAML version number exceeds Python's integer digit limit", start_mark,
            ) from None

    def get_event(self) -> yaml.Event | None:
        """Validate each consumed event before composition descends into its children."""
        event = super().get_event()
        if event is None:
            return None
        self._event_count += 1
        if self._event_count > self._event_limit:
            raise YAMLError("YAML parse event limit exceeded")
        if isinstance(event, yaml.AliasEvent):
            raise YAMLError(f"YAML aliases are unsupported at line {event.start_mark.line + 1}")
        if getattr(event, "anchor", None) is not None:
            raise YAMLError(f"YAML anchors are unsupported at line {event.start_mark.line + 1}")
        self._check_explicit_tag(event)
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            self._depth += 1
            if self._depth > MAX_DEPTH:
                raise YAMLError(f"YAML collection depth exceeds {MAX_DEPTH} at line {event.start_mark.line + 1}")
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            self._depth -= 1
        return event

    def _check_explicit_tag(self, event: yaml.Event) -> None:
        """Validate explicit tags; during source inspection retain the first strict error unless it must raise now.

        Without a source the error raises at this event. With defer_unknown_tags False, a tag outside REPOSITORY_TAGS
        also raises here, so composition stops before the next node and keeps no %TAG-expanded text of later nodes;
        the error raised is the one saved at an earlier node when there is one, else this tag's, so the first fault
        matches the default mode's. Other errors with a source wait for construct_strict_yaml as the first error, and
        the event's tag is cleared."""
        tag = getattr(event, "tag", None)
        if tag is None:
            return
        source = self._source
        kind = EVENT_NODE_KINDS[type(event)]
        try:
            if tag == "!":
                raise YAMLError(f"explicit non-specific tag ! is unsupported at line {event.start_mark.line + 1}")
            if source is not None or kind is not yaml.ScalarNode:
                _check_tag_kind(tag, kind, event.start_mark)
        except YAMLError as error:
            if source is None:
                raise
            if not self._defer_unknown_tags and tag not in REPOSITORY_TAGS:
                # Stop at this node, but keep the first fault first: an error saved at an earlier node wins.
                raise source.strict_tag_error or error
            if source.strict_tag_error is None:
                source.strict_tag_error = error
            event.tag = None

    def compose_node(self, parent: yaml.Node | None, index: yaml.Node | int | None) -> yaml.Node:
        """Check the optional visit limit before composing and retain explicit tags for source inspection."""
        limit = self._node_limit
        if limit is not None:
            self._node_visits += 1
            if self._node_visits > limit:
                raise yaml.composer.ComposerError(
                    None, None, f"document exceeds {limit} nodes", self.peek_event().start_mark,
                )
        source = self._source
        tag = getattr(self.peek_event(), "tag", None) if source is not None else None
        node = super().compose_node(parent, index)
        if source is not None:
            source.node_count += 1
            if tag is not None:
                source.tags[node] = tag
        return node

    def compose_scalar_node(self, anchor: str | None) -> yaml.ScalarNode:
        """Mark plain untagged scalars for comparison during construction, excluding merge keys."""
        event = self.peek_event()
        node = super().compose_scalar_node(anchor)
        if event.tag is None and event.implicit[0] and node.tag != MERGE_TAG:
            self._plain_scalars.add(node)
        return node

    def construct_object(self, node: yaml.Node, deep: bool = False) -> object:
        """Inspect explicit scalar text or validate and construct a node."""
        if self._source is not None and isinstance(node, yaml.ScalarNode) and node in self._source.tags:
            return node.value
        _check_tag_kind(node.tag, type(node), node.start_mark)
        actual = super().construct_object(node, deep=deep)
        if isinstance(node, yaml.ScalarNode) and node in self._plain_scalars and not _agrees_with_core(node, actual):
            line = node.start_mark.line + 1
            raise YAMLError(
                f"plain YAML scalar {_shown_scalar(node.value)} disagrees with YAML 1.2 core at line {line}"
            )
        return actual

    def construct_sequence(self, node: yaml.Node, deep: bool = False) -> list[object]:
        """Refuse an oversized sequence before constructing its entries."""
        if isinstance(node, yaml.SequenceNode):
            _check_sequence_size(node)
        return super().construct_sequence(node, deep=deep)

    def construct_mapping(self, node: object, deep: bool = False) -> dict[object, object]:
        """Reject oversized mappings and merge, unhashable, or duplicate keys.

        Report repeated keys as duplicates before checking the shared-hash limit.
        The ninth distinct key with one hash reports the shared-hash fault at that key's line.
        """
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, f"expected a mapping node, but found {getattr(node, 'id', type(node))}",
                getattr(node, "start_mark", None),
            )
        if len(node.value) > MAX_NODES:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"mapping exceeds {MAX_NODES} entries", node.start_mark,
            )
        mapping: dict[object, object] = {}
        seen: set[tuple[type, object]] = set()
        shared: dict[int, int] = {}
        for key_node, value_node in node.value:  # bound: MAX_NODES entries
            if key_node.tag == MERGE_TAG:
                raise MergeKeyError(
                    "while constructing a mapping", node.start_mark,
                    "found unsupported YAML 1.1 '<<' merge key", key_node.start_mark,
                )
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, Hashable):
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark, "found unhashable key", key_node.start_mark
                )
            comparable = _NAN_KEY if isinstance(key, float) and math.isnan(key) else key
            typed_key = (type(key), comparable)
            if typed_key in seen or key in mapping:
                raise DuplicateKeyError(
                    "while constructing a mapping", node.start_mark,
                    f"found duplicate key {render_decoded_key(key)}", key_node.start_mark,
                )
            # The dict probes with the key's own hash, and the count caps each own-hash bucket at eight keys
            # of any type. The set's typed-key hashes follow the own hash within one type, except the one NaN
            # sentinel, so a set bucket holds at most one key more.
            # The duplicate check reports repeats before counting them, and its dict probe sees at most eight
            # keys per own-hash bucket.
            key_hash = hash(key)
            shared[key_hash] = shared.get(key_hash, 0) + 1
            if shared[key_hash] > MAX_SHARED_HASH:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    f"more than {MAX_SHARED_HASH} keys of one mapping share a hash", key_node.start_mark,
                )
            seen.add(typed_key)
            if self._keys is not None:
                self._keys[key_node] = key
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _construct_bool(loader: _UniqueKeyLoader, node: yaml.Node) -> bool:
    """Accept the same boolean spellings for explicit tags and implicit resolution."""
    value = loader.construct_scalar(node)
    if not BOOL_SPELLING.fullmatch(value):
        raise yaml.constructor.ConstructorError(
            None, None, f"invalid YAML 1.2 boolean {value!r}", node.start_mark
        )
    return value.lower() == "true"


def _number_problem(kind: str, value: str, error: Exception) -> str:
    """Name an unreadable number: the scalar (or its length past MAX_SHOWN_SCALAR) and the first clause of the
    conversion error, at most MAX_SHOWN_REASON characters; an IndexError means no digit was left to read."""
    shown = _shown_scalar(value)
    reason = "no digits" if isinstance(error, LookupError) else str(error).split(":", 1)[0][:MAX_SHOWN_REASON]
    return f"invalid YAML {kind} {shown}: {reason}"


def _decimal_digits_past_default(value: str) -> int:
    """Return how many decimal digits PyYAML would pass to int() for value when that count exceeds Python's
    default digit limit (sys.int_info.default_max_str_digits, 4300), else 0.

    PyYAML drops underscores and one sign. A leading 0 with more digits is octal, and 0b and 0x are binary and
    hexadecimal; their conversion is linear and has no digit limit, so only plain ASCII decimal digits count."""
    digits = value.replace("_", "")
    if digits.startswith(("+", "-")):
        digits = digits[1:]
    if not (digits.isascii() and digits.isdigit()) or (len(digits) > 1 and digits.startswith("0")):
        return 0
    return len(digits) if len(digits) > sys.int_info.default_max_str_digits else 0


def _construct_number(loader: _UniqueKeyLoader, node: yaml.Node) -> int | float:
    """Decode an explicit or resolved int or float scalar with SafeLoader's constructor; refuse what it cannot read.

    PyYAML 6.0.4 drops underscores and the sign, indexes the first character left (IndexError when none is left)
    and then calls int() or float() (ValueError when it is not a number or, for int(), when it has more digits than
    sys.get_int_max_str_digits() allows). Either becomes a ConstructorError with _number_problem's text and the
    scalar's line, so every caller gets a YAML error with a mark instead of a built-in exception; the conversion
    error is not chained, so no printed traceback repeats an oversized scalar. Integer and float scalars with
    a colon and more than 64 characters raise ConstructorError at the scalar's line before conversion. When the
    runtime digit limit is off (0) or above Python's default, an integer with more decimal digits than that
    default gets the error the default limit would raise, before int() runs, so the bound on conversion work
    does not depend on the interpreter's setting."""
    integer = node.tag == INT_TAG
    construct = yaml.SafeLoader.construct_yaml_int if integer else yaml.SafeLoader.construct_yaml_float
    kind = "integer" if integer else "float"
    if ":" in node.value and len(node.value) > MAX_SEXAGESIMAL_CHARS:
        raise yaml.constructor.ConstructorError(
            None, None,
            f"invalid YAML {kind} of {len(node.value)} characters: "
            f"sexagesimal number exceeds {MAX_SEXAGESIMAL_CHARS} characters",
            node.start_mark,
        )
    default = sys.int_info.default_max_str_digits
    if integer and not 0 < sys.get_int_max_str_digits() <= default:
        count = _decimal_digits_past_default(node.value)
        if count:
            problem = _number_problem(kind, node.value, _digit_limit_error(count))
            raise yaml.constructor.ConstructorError(None, None, problem, node.start_mark)
    try:
        return construct(loader, node)
    except (ValueError, LookupError, OverflowError) as error:
        problem = _number_problem(kind, node.value, error)
        raise yaml.constructor.ConstructorError(None, None, problem, node.start_mark) from None


if yaml is not None:
    _UniqueKeyLoader.yaml_implicit_resolvers = {
        first: [(tag, pattern) for tag, pattern in resolvers
                if (tag in NODE_KINDS and tag != BOOL_TAG) or tag == MERGE_TAG]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    _UniqueKeyLoader.add_implicit_resolver(BOOL_TAG, BOOL_SPELLING, "tTfF")
    _UniqueKeyLoader.add_implicit_resolver(FLOAT_TAG, SIGNED_LEADING_DOT, "-+")
    _UniqueKeyLoader.add_constructor(BOOL_TAG, _construct_bool)
    _UniqueKeyLoader.add_constructor(INT_TAG, _construct_number)
    _UniqueKeyLoader.add_constructor(FLOAT_TAG, _construct_number)


def load_unique_yaml(
    text: str, *, source: YamlSource | None = None, node_limit: int | None = None, defer_unknown_tags: bool = True,
) -> object:
    """Decode one document with optional source metadata and an optional total node limit during composition.

    With a source, defer_unknown_tags True (the default) keeps the first explicit-tag error for
    construct_strict_yaml and composes the whole document. False raises the error of a tag outside REPOSITORY_TAGS
    at its event, before later nodes are composed, so %TAG-expanded text of later nodes is never retained; errors of
    repository tags, whose text is short and fixed, stay deferred."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    loader = _UniqueKeyLoader(text, source, node_limit=node_limit, defer_unknown_tags=defer_unknown_tags)
    try:
        root = loader.get_single_node()
        if source is not None:
            source.root = root
        return loader.construct_document(root) if root is not None else None
    finally:
        loader.dispose()


def construct_strict_yaml(source: YamlSource) -> object:
    """Decode the composed tree with strict tags and publish decoded keys on success."""
    if source.strict_tag_error is not None:
        raise source.strict_tag_error
    if source.root is None:
        return None
    loader = _UniqueKeyLoader("")
    loader._plain_scalars = source.plain_scalars
    keys: dict[yaml.Node, Hashable] = {}
    loader._keys = keys
    try:
        document = loader.construct_document(source.root)
    finally:
        loader.dispose()
    source.keys = keys
    return document
