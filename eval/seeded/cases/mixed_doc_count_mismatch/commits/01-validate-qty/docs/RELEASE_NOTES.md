# Release notes

## 2.4.0

Import hardening. The review round on the import branch closed 3 items:
2 fixed and 1 declined.

Fixed:

- Reject a qty that is not a whole number, such as `2.5` or `ten`.

Declined:

- Accept decimal quantities, because stock is counted in whole units.
- Skip blank rows silently; a blank row still reports its missing sku and qty.
