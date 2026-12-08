# Receipt-Grounded Execution Guardrails: Technical Summary

## 1. Problem & Refuted Baselines

Long-horizon healthcare workflow agents on **$\chi$-Bench (NeurIPS 2026)** operate across 20 MCP clinical applications and 1,279 policy documents under strict binary verification (`pass@1`). Controlled development experiments showed that two common agent interventions failed to improve strict end-to-end completion:

- **Static Planning (C04 / C05):** An optional dependency graph went unused (0 calls); a phased DAG planner was invoked but increased Actor requests by `+27.5%` with `0 → 0` strict pass gain.
- **Reversible Policy Archiving (C06):** Failed to activate in both domains (blocked by conservative whole-word safety filtering in UM policy text) while increasing UM uncached input tokens by `+60.6%`.

Trajectory diagnostics traced core failures instead to **unverified state transitions at tool boundaries**: premature persistent bundle writes in Provider PA, and premature plain-text exits omitting mandatory notice letters in Payer UM.

## 2. Architecture (`observe` / `before_write` / `record_outcome`)

`receipt-guard` wraps the MCP tool and runner loop boundaries using structured receipts from successful calls:

- **Pre-Write Commit Gate:** Validates explicit `source_order_id` ownership and procedure codes against prior chart/order receipts, and intercepts initial persistent `create_submission_bundle` writes until explicit cross-turn confirmation bound to `(case_id, tool, normalized_args)`. Same-turn parallel duplicates cannot self-confirm, upstream form/evidence mutations revoke stale approvals, and failed writes require fresh confirmation.
- **Turn-End Obligation Gate:** Monitors terminal session receipts (`approved`, `partially_approved`, `denied` in UM; optional `submit_pa` in PA) when the runner proposes a final plain-text response. If a required notice letter or submission is missing and the corresponding tool is exposed, the runner issues at most one bounded continuation naming the exact registered tool across all four MCP naming separators (`.`, `__`, `_`, `-`).
- **Zero-PHI Telemetry:** `record_outcome` exports only fixed rule names and integer counters with no patient identifiers, clinical text, or reasoning traces.

## 3. Dual-Domain Frozen Held-Out Results

Evaluated across 40 frozen unseen task families (**80 fresh paired trials**, zero reruns, alternating arm order) under a matched local development-judge protocol (bundle confirmation in Provider PA; turn-end letter completion in Payer UM; PA turn-end submission gate verified via synthetic demo and unit tests):

| Domain | Stock | Guard | Change |
| --- | ---: | ---: | ---: |
| Provider PA (`N=20`) | 1/20 (5.0%) | 5/20 (25.0%) | +20.0 pp |
| Payer UM (`N=20`) | 1/20 (5.0%) | 4/20 (20.0%) | +15.0 pp |
| **Combined (`N=40`)** | **2/40 (5.0%)** | **9/40 (22.5%)** | **+17.5 pp** |

Across the 33 families with two valid runs, Guard achieved **6 wins, 2 retained passes, 25 ties, and 0 strict regressions** (planned denominators retain 9 UM technical invalids; one additional UM Guard pass had an invalid Stock counterpart).

- **Provider PA:** Bundle writes dropped `16 → 1`, resolving `9/15` premature-bundle (`packet_absent`) failures (`0` regressions) and lifting deterministic pass rate `68.4% → 73.5%`, while exposing a write-gating selectivity trade-off (2 baseline-submitting cases that failed strict checks were deferred).
- **Payer UM:** Notice-letter writes doubled `4 → 8` (approval letters `2 → 4`), lifting deterministic pass rate `66.2% → 70.8%` and semantic pass rate `44.2% → 58.5%`, with direct post-continuation approval-letter recovery verified in persistent audit logs.

All headline metrics can be reproduced offline via [data/heldout_summary.json](../data/heldout_summary.json) and [scripts/reproduce_results.py](../scripts/reproduce_results.py).
