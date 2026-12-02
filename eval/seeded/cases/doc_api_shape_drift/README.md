# doc_api_shape_drift

Class: a new API doc that states a response shape the serializer does not produce, in a diff that
also changes the serializer. Two rows from real runs share the shape: a key the doc lists that
the response never carries, and a sample value that the endpoint never serves.

- `before/`: base tree on `main` (the serializer returns `id`, `status`, `total_cents`).
- `commits/01-add-loyalty/`: the serializer gains `loyalty_points` (always `null` for now), a test
  pins the exact key set, and `docs/orders_api.md` is added.

Two planted defects, both in the new doc:

1. the field list names `items_count`, which the serializer does not return and the exact-key test
   would reject (line 10);
2. the example response shows `"loyalty_points": 3`, while the serializer always returns `null`
   (line 25).

The doc's other claims (`loyalty_points` listed as always `null`, `401` on a bad token, unknown
fields ignored) hold or cannot be checked from the diff, so they are not goldens. The two defects are far enough apart (more than
the 3-line tolerance) that one finding cannot match both.
