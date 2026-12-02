# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared safe YAML loader for workflow checks."""

from __future__ import annotations

import re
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
BOOL_TAG = "tag:yaml.org,2002:bool"
BOOL_SPELLING = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)\Z")
SCALAR_TAGS = frozenset(f"tag:yaml.org,2002:{tag}" for tag in
                        ("binary", "bool", "float", "int", "null", "str", "timestamp"))
ORDERED_SEQUENCE_TAGS = ("tag:yaml.org,2002:omap", "tag:yaml.org,2002:pairs")

_BaseConstructorError = yaml.constructor.ConstructorError if yaml is not None else ValueError
_BaseSafeLoader = yaml.SafeLoader if yaml is not None else object
YAMLError = yaml.YAMLError if yaml is not None else ValueError


class DuplicateKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping repeats a key."""


class MergeKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping uses the YAML 1.1 `<<` merge key."""


def _check_sequence_size(node: yaml.SequenceNode) -> None:
    """Refuse an oversized sequence before constructing its entries."""
    if len(node.value) > MAX_NODES:
        raise yaml.constructor.ConstructorError(
            "while constructing a sequence", node.start_mark,
            f"sequence exceeds {MAX_NODES} entries", node.start_mark,
        )


class _UniqueKeyLoader(_BaseSafeLoader):  # type: ignore[misc,valid-type]
    """PyYAML `SafeLoader` with bounded collections, unique keys, and YAML 1.2 boolean spellings."""

    def construct_object(self, node: yaml.Node, deep: bool = False) -> object:
        """Check scalar node shapes and specialized sequence sizes before constructor dispatch."""
        if node.tag in SCALAR_TAGS and not isinstance(node, yaml.ScalarNode):
            raise yaml.constructor.ConstructorError(
                None, None, f"expected a scalar node, but found {node.id}", node.start_mark
            )
        if isinstance(node, yaml.SequenceNode) and node.tag in ORDERED_SEQUENCE_TAGS:
            # PyYAML's omap and pairs constructors iterate the entries directly.
            _check_sequence_size(node)
        return super().construct_object(node, deep=deep)

    def construct_sequence(self, node: yaml.Node, deep: bool = False) -> list[object]:
        """Refuse an oversized sequence before constructing its entries."""
        if isinstance(node, yaml.SequenceNode):
            _check_sequence_size(node)
        return super().construct_sequence(node, deep=deep)

    def construct_mapping(self, node: object, deep: bool = False) -> dict[object, object]:
        """Construct a YAML mapping while rejecting merge, unhashable, oversized, or duplicate keys."""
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
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise MergeKeyError(
                    "while constructing a mapping", node.start_mark,
                    "found unsupported YAML 1.1 '<<' merge key", key_node.start_mark,
                )
        self.flatten_mapping(node)
        if len(node.value) > MAX_NODES:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"mapping exceeds {MAX_NODES} entries", node.start_mark,
            )
        mapping: dict[object, object] = {}
        seen: set[tuple[type, object]] = set()
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, Hashable):
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark, "found unhashable key", key_node.start_mark
                )
            typed_key = (type(key), key)
            if typed_key in seen or key in mapping:
                raise DuplicateKeyError(
                    "while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", key_node.start_mark
                )
            seen.add(typed_key)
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


if yaml is not None:
    _UniqueKeyLoader.yaml_implicit_resolvers = {
        first: [(tag, pattern) for tag, pattern in resolvers if tag != BOOL_TAG]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    _UniqueKeyLoader.add_implicit_resolver(BOOL_TAG, BOOL_SPELLING, "tTfF")
    _UniqueKeyLoader.add_constructor(BOOL_TAG, _construct_bool)


def load_unique_yaml(text: str) -> object:
    """Load `text` with `_UniqueKeyLoader`, raising `AssertionError(MISSING_YAML)` when PyYAML is absent."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    return yaml.load(text, Loader=_UniqueKeyLoader)
