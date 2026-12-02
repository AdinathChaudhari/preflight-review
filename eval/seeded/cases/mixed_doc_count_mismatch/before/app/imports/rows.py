"""Row validation for the CSV stock import."""

REQUIRED = ("sku", "qty")


def validate_row(row):
    """Return the list of problems found in one parsed CSV row."""
    problems = []
    for name in REQUIRED:
        if not row.get(name):
            problems.append(f"missing {name}")
    return problems
