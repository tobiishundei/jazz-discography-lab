"""Copy legacy datasets into strict JSON values without changing their content."""
from bs4.element import AttributeValueList
from ..errors import SerializationError
from ..serialization import canonical


def normalize_existing_datasets(data):
    """Accept only JSON types and the known BeautifulSoup list container."""
    active = set()

    def visit(value, path):
        kind = type(value)
        if kind in (str, int, float, bool, type(None)):
            return value
        if kind not in (dict, list, AttributeValueList):
            raise SerializationError(f"Unsupported input type at {path}: {kind.__module__}.{kind.__qualname__}")
        if id(value) in active:
            raise SerializationError(f"Circular input at {path}")
        active.add(id(value))
        try:
            if kind is dict:
                result = {}
                for key, item in value.items():
                    if type(key) is not str:
                        raise SerializationError(f"Non-string key at {path}")
                    result[key] = visit(item, f"{path}[{key!r}]")
                return result
            return [visit(item, f"{path}[{i}]") for i, item in enumerate(value)]
        finally:
            active.remove(id(value))

    result = visit(data, "$")
    canonical(result)
    return result
