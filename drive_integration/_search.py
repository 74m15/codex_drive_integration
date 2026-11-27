from collections.abc import Mapping
from datetime import datetime, timezone
from inspect import isawaitable

from ._progress import notify


def search_timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Dates must include a time zone")
    return value.astimezone(timezone.utc)


def _metadata_value(item, field):
    aliases = {"modified_at": ("modifiedTime", "lastModifiedDateTime"),
               "created_at": ("createdTime", "createdDateTime"),
               "mime_type": ("mimeType", "file.mimeType")}
    for key in aliases.get(field, (field,)):
        value = item
        for part in key.split("."):
            value = value.get(part) if isinstance(value, Mapping) else None
        if value is not None:
            if field in ("modified_at", "created_at"):
                return search_timestamp(value)
            if field == "size":
                return int(value)
            return value
    return None


def _condition(field, operator, expected):
    if not isinstance(field, str) or not field:
        raise ValueError("A condition requires a metadata field")
    if not isinstance(operator, str) or operator not in (
        "eq", "ne", "gt", "gte", "lt", "lte", "contains", "starts_with", "ends_with", "exists"
    ):
        raise ValueError(f"Unknown search operator {operator!r}")
    if operator == "exists" and not isinstance(expected, bool):
        raise ValueError("The exists operator requires a boolean")
    if field in ("modified_at", "created_at") and operator != "exists":
        expected = search_timestamp(expected)

    def matches(item):
        value = _metadata_value(item, field)
        if operator == "exists":
            return (value is not None) == expected
        if value is None:
            return False
        try:
            if operator == "eq":
                return value == expected
            if operator == "ne":
                return value != expected
            if operator == "gt":
                return value > expected
            if operator == "gte":
                return value >= expected
            if operator == "lt":
                return value < expected
            if operator == "lte":
                return value <= expected
            if operator == "contains":
                return expected in value
            if operator == "starts_with":
                return value.startswith(expected)
            return value.endswith(expected)
        except (TypeError, AttributeError):
            return False

    return matches


def _expression(expression):
    if not isinstance(expression, Mapping):
        raise ValueError("An expression must be a mapping")
    if set(expression) == {"field", "op", "value"}:
        return _condition(expression["field"], expression["op"], expression["value"])
    if len(expression) != 1:
        raise ValueError("Expected a condition or one of 'and', 'or', 'not'")
    operator, operands = next(iter(expression.items()))
    if operator == "not":
        predicate = _expression(operands)
        return lambda item: not predicate(item)
    if operator not in ("and", "or") or not isinstance(operands, (list, tuple)) or not operands:
        raise ValueError("Expected a non-empty sequence for 'and' or 'or'")
    predicates = [_expression(operand) for operand in operands]
    combine = all if operator == "and" else any
    return lambda item: combine(predicate(item) for predicate in predicates)


_FILTERS = {
    "name": ("name", "eq"),
    "name_prefix": ("name", "starts_with"),
    "name_suffix": ("name", "ends_with"),
    "mime_type": ("mime_type", "eq"),
    "min_size": ("size", "gte"),
    "max_size": ("size", "lte"),
    "modified_after": ("modified_at", "gt"),
    "modified_before": ("modified_at", "lt"),
    "created_after": ("created_at", "gt"),
    "created_before": ("created_at", "lt"),
}


def search_checks(text, parent_id, item_type, recursive, filters, expression, predicate):
    if text is not None and (not isinstance(text, str) or not text.strip()):
        raise ValueError("text must be a non-empty string")
    if parent_id is not None and (not isinstance(parent_id, str) or not parent_id.strip()):
        raise ValueError("parent_id must be a non-empty string")
    if item_type not in (None, "file", "folder"):
        raise ValueError("item_type must be 'file', 'folder', or None")
    if recursive is not None and not isinstance(recursive, bool):
        raise ValueError("recursive must be a boolean")
    if filters is not None and not isinstance(filters, Mapping):
        raise ValueError("filters must be a mapping")
    if predicate is not None and not callable(predicate):
        raise ValueError("predicate must be callable")
    if all(value is None for value in (text, parent_id, item_type, recursive, expression, predicate)) and not filters:
        raise ValueError("search requires at least one search parameter")
    checks = []
    for name, value in (filters or {}).items():
        if name not in _FILTERS:
            raise ValueError(f"Unknown search filter {name!r}")
        checks.append(_condition(*_FILTERS[name], value))
    if expression is not None:
        checks.append(_expression(expression))
    return checks


async def filter_items(items, checks, predicate, on_progress=None):
    completed = 0
    async for item in items:
        if not all(check(item) for check in checks):
            continue
        if predicate is not None:
            matches = predicate(item)
            if isawaitable(matches):
                matches = await matches
            if not matches:
                continue
        completed += 1
        if on_progress is not None:
            await notify(on_progress, "search", completed)
        yield item
    if on_progress is not None:
        await notify(on_progress, "search", completed, completed)
