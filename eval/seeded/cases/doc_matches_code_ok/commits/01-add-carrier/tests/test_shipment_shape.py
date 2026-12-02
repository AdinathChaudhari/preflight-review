from types import SimpleNamespace

from app.shipments.serializer import serialize_shipment


def test_shipment_keys_are_exact():
    shipment = SimpleNamespace(id=7, status="in_transit", carrier="post", tracking_code="X1")
    assert serialize_shipment(shipment) == {
        "id": 7,
        "status": "in_transit",
        "carrier": "post",
        "tracking_code": "X1",
    }
