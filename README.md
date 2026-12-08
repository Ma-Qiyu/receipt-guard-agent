# Receipt-Grounded Execution Guardrails

Guard prior authorization and utilization management workflows against premature writes and missing follow-up actions using structured tool receipts.

```mermaid
flowchart LR
    R[Workflow runner] -->|Proposed write| W[Pre-Write Commit Gate]
    W -->|Recheck or confirm| R
    W -->|Authorized write| T[Tool execution]
    T -->|Successful structured receipt| S[Session facts]
    S --> W
    S --> E[Turn-End Obligation Gate]
    R -->|Proposed final response| E
    E -->|Bounded continuation| R
    E -->|Finish| F[Final response]
```

## Quickstart

Use Python 3.11 or newer. In a virtual environment, install the package and development tools with `python -m pip install -e '.[dev]'`. Run all three commands offline from the repository root.

```sh
pytest
python -m receipt_guard.demo
python scripts/reproduce_results.py
```

## Dual-Domain Held-Out Results

| Domain | Strict pass@1, Stock → Guard | Valid pairs | Wins | Strict regressions |
| --- | ---: | ---: | ---: | ---: |
| Provider PA | 5.0% → 25.0% | 20 | 4 | 0 |
| Payer UM | 5.0% → 20.0% | 13 | 2 | 0 |
| Combined | 5.0% → 22.5% | 33 | 6 | 0 |

Matched development-judge evaluation, 80 frozen trials, 0 reruns.
Planned denominators include 9 technical invalids. Pair counts use families with two valid runs.

## Method Progression

| Stage | Method | Result |
| --- | --- | --- |
| C04/C05 | Dependency graph and phased planning | C04 graph unused. C05 requests +27.5%, strict passes 0 → 0. |
| C06 | Reversible policy archiving | Inactive in both domains. UM uncached tokens +60.6%. |
| C07 | Pre-write bundle confirmation | Provider PA held-out strict pass@1 5.0% → 25.0%. |
| S2 Turn-End | Continue after an unfinished terminal decision | Payer UM held-out strict pass@1 5.0% → 20.0%. |

## Repository Layout

- [Core package](src/receipt_guard/) — receipt rules, async MCP and runner adapters, and three synthetic workflows.
- [Tests](tests/) — order conflicts, cross-turn confirmation, completion, and receipt handling.
- [Frozen aggregates](data/heldout_summary.json) and [reproduction script](scripts/reproduce_results.py) — inputs and arithmetic for the tables.
- [Technical report](docs/REPORT.md) — architecture, evaluation, and findings.
