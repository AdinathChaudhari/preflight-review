"""Price helpers for the checkout."""

TAX_RATE = 0.2


def apply_discount(price: float, percent: float) -> float:
    """Return `price` reduced by `percent`, given as 0-100."""
    return price * (1 - percent / 100)


def with_tax(price: float) -> float:
    return round(price * (1 + TAX_RATE), 2)


def checkout_total(price: float, percent: float) -> float:
    return with_tax(apply_discount(price, percent))
