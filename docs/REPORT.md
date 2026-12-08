# Receipt-Grounded Execution Guardrails

## Problem and refuted baselines

Tool workflows can create a submission bundle before the intent to submit is clear, or return a final response after a decision without creating the required letter. A dependency graph went unused in development. Phased planning increased requests by 27.5%, with zero strict passes in both arms. Reversible policy archiving stayed inactive in both domains and increased uncached tokens by 60.6% in payer utilization management (UM).

## Receipt-grounded architecture

The pre-write gate checks explicit source orders against previously observed owner and procedure codes. For persistent bundles, it asks for a matching request in a later response. Confirmation binds to the case, tool, and normalized arguments. A same-turn duplicate cannot confirm a write, an upstream change revokes confirmation, and failed writes require a fresh confirmation.

The turn-end gate checks receipts when the runner proposes a final response. A terminal UM disposition requires a letter of the matching type. A provider prior authorization (PA) disposition of `submit_pa` requires a successful submission or a revised disposition for the same case. Each gate can issue one continuation that names the registered action tool. The audit exports fixed rule names and integer counts.

## Verified dual-domain results

The frozen evaluation ran 20 families per domain in each arm with a matched development judge and zero reruns. It evaluated bundle confirmation in provider PA and letter completion in payer UM. The PA submission gate is covered by the synthetic demo and unit tests.

| Domain | Stock | Guard | Change |
| --- | ---: | ---: | ---: |
| Provider PA | 1/20 (5.0%) | 5/20 (25.0%) | +20.0 pp |
| Payer UM | 1/20 (5.0%) | 4/20 (20.0%) | +15.0 pp |
| Combined | 2/40 (5.0%) | 9/40 (22.5%) | +17.5 pp |

The 33 pairs with two valid results produced 6 wins, 2 passes in both arms, 25 failures in both arms, and 0 strict regressions. Planned denominators retain 9 UM technical invalids. One additional UM guard pass had an invalid stock counterpart.

In PA, bundle writes fell from 16 to 1 and the guard resolved 9 of 15 baseline missing-packet failures. It also deferred two submissions that had failed strict checks at baseline. In UM, letter writes rose from 4 to 8, including approval letters rising from 2 to 4. The results support targeted checks at the tool boundaries where each failure occurs.

The [aggregate data](../data/heldout_summary.json) and [reproduction script](../scripts/reproduce_results.py) reproduce the reported rates offline.
