"""Response shape for GET /orders/{id}."""


def serialize_order(order):
    return {
        "id": order.id,
        "status": order.status,
        "total_cents": order.total_cents,
        "loyalty_points": None,  # not computed yet; always null
    }
