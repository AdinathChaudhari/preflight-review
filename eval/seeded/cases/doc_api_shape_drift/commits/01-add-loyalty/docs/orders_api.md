# Orders API

## GET /orders/{id}

Returns one order. The response has these fields:

- `id`: order number.
- `status`: order state.
- `total_cents`: order total in cents.
- `items_count`: number of line items.
- `loyalty_points`: always `null` for now; points are not computed yet.

Clients should treat unknown fields as additive and ignore them.

Authentication: send the `Authorization: Bearer <token>` header. A missing or expired
token gives `401`.

Example response:

```json
{
  "id": 41,
  "status": "paid",
  "total_cents": 2599,
  "loyalty_points": 3
}
```
