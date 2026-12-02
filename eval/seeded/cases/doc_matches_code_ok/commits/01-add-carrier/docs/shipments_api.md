# Shipments API

## GET /shipments/{id}

Returns one shipment with four fields:

- `id`: shipment number.
- `status`: one of three values, `pending`, `in_transit` or `delivered`.
- `carrier`: the carrier handling the parcel.
- `tracking_code`: the carrier's tracking code.

Example response:

```json
{
  "id": 7,
  "status": "in_transit",
  "carrier": "post",
  "tracking_code": "X1"
}
```

## Running the tests

Run `pytest tests/test_shipment_shape.py` to check the response keys.
