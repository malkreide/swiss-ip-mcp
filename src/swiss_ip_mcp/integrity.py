"""Tool-definition hash pinning (audit finding SEC-022).

A "rug pull" is when a server silently changes a tool's behaviour after the
user approved it. To make any change to the exposed tool surface explicit and
reviewable, we pin a SHA-256 fingerprint of every tool definition (name,
description, input schema, annotations) in ``tool_manifest.json``.

``tests/test_server.py`` recomputes the fingerprints and fails if they drift
from the pinned manifest, forcing an intentional regeneration via
``scripts/update_tool_manifest.py`` (and a CHANGELOG note).

All tools also share the immutable ``swiss_ip_`` namespace prefix, so they
cannot be confused with another server's tools.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from typing import Any

TOOL_NAMESPACE_PREFIX = "swiss_ip_"


def _drop_generated_titles(schema: Any, generated: str | None = None) -> Any:
    """Copy of a JSON schema without the titles pydantic derives from names.

    ``mcp`` 2.4 stopped emitting them (``page_size`` -> "Page Size"), which
    changed every hash without any contract change. Only a title that equals the
    derived one is dropped: it repeats the property name and says nothing new. A
    hand-written title is text the model reads and stays pinned.
    """
    if isinstance(schema, list):
        return [_drop_generated_titles(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key == "title" and generated is not None and value == generated:
            continue
        if key == "properties" and isinstance(value, dict):
            # Keys in here are parameter names, not keywords: a parameter that
            # is itself called "title" must survive.
            result[key] = {
                name: _drop_generated_titles(sub, name.title().replace("_", " ").strip()) for name, sub in value.items()
            }
        elif key == "$defs" and isinstance(value, dict):
            result[key] = {name: _drop_generated_titles(sub) for name, sub in value.items()}
        elif key in ("default", "const", "enum", "examples"):
            result[key] = value  # data, not schema
        else:
            result[key] = _drop_generated_titles(value)
    return result


def fingerprint_tool(tool: Any) -> str:
    """Stable SHA-256 over a tool's externally visible definition.

    The description is normalised with ``inspect.cleandoc`` so the fingerprint
    is stable across Python versions: Python 3.13 dedents docstrings at compile
    time, which would otherwise change every hash relative to 3.11/3.12.
    """
    annotations = None
    if getattr(tool, "annotations", None) is not None:
        # by_alias keeps the wire spelling (readOnlyHint, ...): mcp_types 2.x
        # renamed the Python fields to snake_case, and a bare dump would
        # silently change this manifest hash without any contract change.
        annotations = tool.annotations.model_dump(mode="json", by_alias=True)
    payload = {
        "name": tool.name,
        "description": inspect.cleandoc(tool.description or ""),
        "inputSchema": _drop_generated_titles(tool.input_schema, f"{tool.name}Arguments"),
        "annotations": annotations,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


async def compute_manifest(mcp: Any) -> dict[str, str]:
    """Return {tool_name: fingerprint} for all registered tools, sorted."""
    tools = await mcp.list_tools()
    return {t.name: fingerprint_tool(t) for t in sorted(tools, key=lambda t: t.name)}
