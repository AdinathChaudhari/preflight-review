"""Row validation for the CSV stock import."""

REQUIRED = ("sku", "qty")


def validate_row(row):
    """Return the list of problems found in one parsed CSV row."""
    problems = []
    for name in REQUIRED:
        if not row.get(name):
            problems.append(f"missing {name}")
    qty = row.get("qty", "")
    if qty and not qty.isdigit():
        problems.append("qty must be a whole number")
    return problems
