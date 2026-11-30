"""Lumos local-fork policy: AI experience is not a map land."""

MAP_LABEL_KEYS = frozenset({"kind", "topic", "icon"})


def is_map_label(value: str) -> bool:
    key, separator, _ = value.partition(":")
    return bool(separator) and key.strip().lower() in MAP_LABEL_KEYS


def retain_labels_for_type(fact_type: str, values: list[str]) -> list[str]:
    """Preserve ordinary entities and visibility tags; drop only map labels."""
    if fact_type != "experience":
        return values
    return [value for value in values if not is_map_label(value)]
