"""Strict YAML loading: duplicate keys, unknown tags and aliases rejected."""
from __future__ import annotations

from typing import Any

import yaml
from yaml.nodes import MappingNode, ScalarNode


class YamlStrictError(ValueError):
    pass


def _check_node(node, seen: set[int]) -> None:
    if id(node) in seen:
        raise YamlStrictError("YAML aliases are not allowed")
    seen.add(id(node))
    tag = getattr(node, "tag", "")
    if tag.startswith("!") or (tag and not tag.startswith("tag:yaml.org,2002:")):
        raise YamlStrictError(f"unsupported YAML tag: {tag}")
    if isinstance(node, MappingNode):
        keys: list[str] = []
        for key_node, value_node in node.value:
            if isinstance(key_node, ScalarNode):
                if key_node.value in keys:
                    raise YamlStrictError(f"duplicate YAML key: {key_node.value!r}")
                keys.append(key_node.value)
            _check_node(key_node, seen)
            _check_node(value_node, seen)
    elif hasattr(node, "value") and isinstance(node.value, list):
        for child in node.value:
            _check_node(child if not isinstance(child, tuple) else child[1], seen)


class _StrictLoader(yaml.SafeLoader):
    pass


def _construct_mapping(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in mapping:
            raise YamlStrictError(f"duplicate YAML key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
                              _construct_mapping)


def load_yaml_strict(text: str) -> Any:
    if not isinstance(text, str):
        raise YamlStrictError("YAML input must be text")
    node = yaml.compose(text)
    if node is None:
        return None
    _check_node(node, set())
    return yaml.load(text, Loader=_StrictLoader)
