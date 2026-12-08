# Receipt-Grounded Execution Guardrails ($\chi$-Bench)

A lightweight, runtime verification middleware for long-horizon, policy-constrained MCP agents evaluated on **$\chi$-Bench (NeurIPS 2026)** (20 healthcare MCP applications, 1,279 medical policy documents).

Instead of relying on prompt-level planning or context compression, `receipt-guard` intercepts unverified state transitions at two symmetric runtime boundaries using structured tool receipts:

- **Pre-Write Commit Gate (`before_write`):** Checks explicit source-order consistency and defers premature persistent writes (`create_submission_bundle`) until cross-turn confirmation bound to `(case_id, tool, normalized_args)`—isolating same-turn parallel duplicates and cross-case leakage.
- **Turn-End Obligation Gate:** Tracks terminal decisions from successful session receipts (`observe`) and intercepts premature plain-text exits with a bounded single continuation when contract-required follow-up actions (e.g., notice letters or pending submissions) are missing.
- **Protocol-Safe & Auditable (`record_outcome`):** Supports all four MCP tool-name separators (`.`, `__`, `_`, `-`) with dynamic hint rendering and exports zero-PHI, rule-level integer telemetry.

```mermaid
flowchart LR
    R[Workflow Runner] -->|Proposed Write| W[Pre-Write Commit Gate]
    W -->|Recheck / Confirm| R
    W -->|Authorized Write| T[MCP Tool Execution]
    T -->|Structured Receipt| S[Session Fact Store]
    S --> W
    S --> E[Turn-End Obligation Gate]
    R -->|Plain-Text Exit| E
    E -->|Bounded Continuation| R
    E -->|Obligations Met| F[Final Response]
```

## Dual-Domain Held-Out Results

Evaluated on 40 frozen unseen task families (**80 fresh paired trials**, zero reruns, alternating arm order) spanning Provider Prior Authorization (PA) and Payer Utilization Management (UM):

| Domain | Strict pass@1, Stock → Guard | Valid pairs | Wins | Strict regressions |
| --- | ---: | ---: | ---: | ---: |
| Provider PA | 5.0% → 25.0% | 20 | 4 | 0 |
| Payer UM | 5.0% → 20.0% | 13 | 2 | 0 |
| Combined | 5.0% → 22.5% | 33 | 6 | 0 |

- **Provider PA (Pre-Write Gate):** Strict `pass@1` `1/20 → 5/20` (`+20.0 pp`), deterministic check pass rate `68.4% → 73.5%`, bundle writes `16 → 1` (`9/15` `packet_absent` failures fixed, 0 broken), mean uncached input tokens `-9.9%`.
- **Payer UM (Turn-End Gate):** Strict `pass@1` `1/20 → 4/20` (`+15.0 pp`), deterministic check pass rate `66.2% → 70.8%`, notice-letter writes doubled `4 → 8` (approval letters `2 → 4`), semantic pass rate `44.2% → 58.5%`.
- *Protocol note:* Matched local development-judge evaluation; planned denominators retain 9 UM technical invalids, and pair counts reflect families with two valid runs.

## Method Progression

| Stage | Method | Result |
| --- | --- | --- |
| C04/C05 | Dependency graph and phased planning | C04 graph unused. C05 requests +27.5%, strict passes 0 → 0. |
| C06 | Reversible policy archiving | Inactive in both domains. UM uncached tokens +60.6%. |
| C07 | Pre-write bundle confirmation | Provider PA held-out strict pass@1 5.0% → 25.0%. |
| S2 Turn-End | Continue after an unfinished terminal decision | Payer UM held-out strict pass@1 5.0% → 20.0%. |

## Quickstart

Requires Python 3.11+ with zero external runtime dependencies. All commands run completely offline without API keys:

```sh
python -m pip install -e '.[dev]'
pytest
python -m receipt_guard.demo
python scripts/reproduce_results.py
```

## Repository Layout

- [src/receipt_guard/](src/receipt_guard/) — `ReceiptGuard` core (`observe` / `before_write` / `record_outcome`), rules, 4-separator MCP & runner adapters, and offline synthetic demo.
- [tests/](tests/) — 32 standalone unit tests covering order conflicts, parameter-bound confirmation, turn-end recovery, and zero-PHI telemetry.
- [data/heldout_summary.json](data/heldout_summary.json) & [scripts/reproduce_results.py](scripts/reproduce_results.py) — sanitized dual-domain aggregates and offline table reproduction.
- [docs/REPORT.md](docs/REPORT.md) — concise technical summary of design, progression, and results.
