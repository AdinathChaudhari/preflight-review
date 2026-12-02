"""Response shape for GET /shipments/{id}."""

STATUSES = ("pending", "in_transit", "delivered")


def serialize_shipment(shipment):
    return {
        "id": shipment.id,
        "status": shipment.status,
        "carrier": shipment.carrier,
        "tracking_code": shipment.tracking_code,
    }
