from types import SimpleNamespace

from app.orders.serializer import serialize_order


def test_order_keys_are_exact():
    order = SimpleNamespace(id=41, status="paid", total_cents=2599)
    assert serialize_order(order) == {
        "id": 41,
        "status": "paid",
        "total_cents": 2599,
        "loyalty_points": None,
    }
