# Pact recording

Produce a Pact contract from a test suite that already exercises the provider, then verify against
it on every later run.

```bash
# Record: writes contracts/products.json
pytest examples/pact_record --pact-record

# Verify: compares against what was recorded
pytest examples/pact_record
```

## What gets recorded, and why

`/products/{id}` returns four fields, and each is recorded differently:

| Field | Recorded as | Why |
|-------|-------------|-----|
| `generated_at` | `type` matcher | `pact_probe: true` saw it change between the two requests |
| `id` | exact value `1` | The probe saw it stay `1`, so observation overrode the id heuristic |
| `name` | exact value `"Widget"` | Stable, and its value is worth asserting |
| `display` | exact value `"badge"` | Same — for metadata fields the value *is* the contract |

`id` is the interesting one. The name heuristic would have type-matched it, since it is an integer
key called `id` — but the probe observed it staying `1` across both requests, and observation wins
over guessing. That is correct here: this endpoint returns the id that was asked for, so it is not
volatile at all. Delete `pact_probe: true`, re-record, and `id` picks up a `type` matcher from the
heuristic instead.

Exact values are the default on purpose. A `type` matcher on `display` would assert nothing beyond
"still a string", which is precisely the kind of test that passes while the feature is broken.

## Try breaking it

Change `"Widget"` to `"Gadget"` in `server.py` and re-run without `--pact-record`. Verification
fails, because `name` was recorded as an exact value.

Now add a new field to the response instead. Verification still passes — Pact matches partially, so a
provider that *adds* a field cannot break an existing contract, while one that removes or changes a
contracted field does.

Finally, delete `pact_probe: true`, re-record, and run twice. The second run fails on
`generated_at` — and the failure names the fix:

```
$.generated_at: expected 1756202677.1, got 1756202677.3
      leaf differs in value but not type — likely volatile.
      Add `pact_volatile: ["$.generated_at"]`, or set `pact_probe: true` and re-record.
```

## Recording is deliberately awkward to automate

Recording rewrites the file it would otherwise verify, so that run asserts nothing. The contract is
only trustworthy because a human reads the diff. Two rules enforce it: a missing contract is never
created silently, and recording is refused when `CI` is set:

```bash
CI=true pytest examples/pact_record --pact-record
# ERROR: refusing to record Pact contracts under CI
```
