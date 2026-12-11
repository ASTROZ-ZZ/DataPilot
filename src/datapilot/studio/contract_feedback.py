"""Project model validation errors onto the public tool schema."""

from typing import Any

from pydantic import ValidationError

# Sensitive controls belong to the host. They must never be repaired by a model.
_HOST_FIELDS = {
    "source",
    "source_id",
    "snapshot",
    "snapshot_id",
    "window",
    "date_range",
    "sql",
    "query",
    "permissions",
    "authorization",
    "budget",
    "limits",
    "engine",
    "credentials",
    "api_key",
    "path",
    "limit",
    "timeout",
    "provider",
    "token",
}


def _resolved(node: dict, root: dict) -> dict:
    if ref := node.get("$ref"):
        return root.get("$defs", {}).get(ref.rsplit("/", 1)[-1], {})
    return node


def _schema_path(root: dict, location: tuple) -> tuple[dict, dict, str]:
    schema = parent = root
    safe_path = []
    for segment in location:
        parent = _resolved(schema, root)
        if isinstance(segment, int):
            safe_path.append(f"[{segment}]")
            schema = parent.get("items", {})
        else:
            props = parent.get("properties", {})
            safe = segment in props or segment in _HOST_FIELDS
            safe_path.append(
                ("." if safe_path else "") + (segment if safe else "<unknown>")
            )
            schema = props.get(segment, {})
    return _resolved(schema, root), parent, "".join(safe_path) or "$"


def validation_feedback(exc: ValidationError, schema: dict) -> tuple[list[dict], bool]:
    """Never expose untrusted key names, field values, or exception messages."""
    diagnostics = []
    rejected = False
    for error in exc.errors(
        include_input=False, include_context=False, include_url=False
    ):
        location = error["loc"]
        kind = error["type"]
        rejected |= kind == "extra_forbidden" and any(
            part in _HOST_FIELDS for part in location if isinstance(part, str)
        )
        if len(diagnostics) >= 5:
            continue
        node, parent, path = _schema_path(schema, location)
        properties = parent.get("properties", {})
        info: dict[str, Any] = {"field": path, "type": kind}
        if kind in {"extra_forbidden", "missing", "dict_type", "model_type"}:
            info["allowed"] = list(properties or node.get("properties", {}))
        if kind == "missing":
            info["required"] = parent.get("required", [])
        choices = node.get("anyOf", [node])
        types = [choice["type"] for choice in choices if "type" in choice]
        values = [value for choice in choices for value in choice.get("enum", [])]
        if types:
            info["expected"] = "/".join(types)
        if values:
            info["values"] = values
        if kind in {"too_short", "too_long"} and node.get("type") == "array":
            info.update(
                {key: node[key] for key in ("minItems", "maxItems") if key in node}
            )
        diagnostics.append(info)
    return diagnostics, rejected
