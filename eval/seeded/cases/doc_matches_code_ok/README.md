# doc_matches_code_ok

Clean control for the `docs_claims` lens: a mixed diff (serializer, a test, a new doc) in which every
checkable doc claim is true. The doc says four fields and lists four; its sample response has the
exact keys the serializer returns and the test pins; "three values" matches the three `STATUSES`;
the test command names a file the diff adds. Nothing should be reported.
