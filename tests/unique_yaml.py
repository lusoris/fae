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

_BaseConstructorError = yaml.constructor.ConstructorError if yaml is not None else ValueError
_BaseSafeLoader = yaml.SafeLoader if yaml is not None else object
YAMLError = yaml.YAMLError if yaml is not None else ValueError


class DuplicateKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping repeats a key."""


class MergeKeyError(_BaseConstructorError):  # type: ignore[misc,valid-type]
    """Raised by `_UniqueKeyLoader` when a YAML mapping uses the YAML 1.1 `<<` merge key."""


class _UniqueKeyLoader(_BaseSafeLoader):  # type: ignore[misc,valid-type]
    """PyYAML `SafeLoader` subclass that refuses merge keys, duplicate mapping keys, and oversized mappings."""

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
            if typed_key in seen:
                raise DuplicateKeyError(
                    "while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", key_node.start_mark
                )
            seen.add(typed_key)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


if yaml is not None:
    _UniqueKeyLoader.yaml_implicit_resolvers = {
        first: [(tag, pattern) for tag, pattern in resolvers if tag != BOOL_TAG]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    _UniqueKeyLoader.add_implicit_resolver(BOOL_TAG, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)\Z"), "tTfF")


def load_unique_yaml(text: str) -> object:
    """Load `text` with `_UniqueKeyLoader`, raising `AssertionError(MISSING_YAML)` when PyYAML is absent."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    return yaml.load(text, Loader=_UniqueKeyLoader)
