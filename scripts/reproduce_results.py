"""Recompute the displayed rates and valid-pair counts from frozen aggregates."""

import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "heldout_summary.json"


def rate(stock, guard, planned):
    return f"{stock / planned:.1%} → {guard / planned:.1%}"


def show_results(data):
    domains = data["domains"]
    print("## Dual-Domain Held-Out Results\n")
    print("| Domain | Strict pass@1, Stock → Guard | Valid pairs | Wins | Strict regressions |")
    print("| --- | ---: | ---: | ---: | ---: |")

    totals = Counter()
    for label, domain in domains.items():
        pairs = domain["valid_pair_counts"]
        counts = {
            "stock": domain["strict_passes"]["stock"],
            "guard": domain["strict_passes"]["guard"],
            "planned": domain["planned_per_arm"],
            "pairs": sum(pairs.values()),
            "wins": pairs["wins"],
            "regressions": pairs["regressions"],
        }
        print_result(label, counts)
        totals.update(counts)
    print_result("Combined", totals)

    invalids = sum(sum(row["technical_invalids"].values()) for row in domains.values())
    print(
        f"\nMatched development-judge evaluation, {2 * totals['planned']} frozen trials, "
        f"{data['protocol']['reruns']} reruns."
    )
    print(
        f"Planned denominators include {invalids} technical invalids. "
        "Pair counts use families with two valid runs."
    )


def print_result(label, counts):
    strict = rate(counts["stock"], counts["guard"], counts["planned"])
    print(
        f"| {label} | {strict} | {counts['pairs']} | {counts['wins']} | {counts['regressions']} |"
    )


def show_progression(data):
    print("\n## Method Progression\n")
    print("| Stage | Method | Result |")
    print("| --- | --- | --- |")
    for row in data["method_progression"]:
        result = row.get("result")
        if result is None:
            domain = data["domains"][row["domain"]]
            passes = domain["strict_passes"]
            result = (
                f"{row['domain']} held-out strict pass@1 "
                f"{rate(passes['stock'], passes['guard'], domain['planned_per_arm'])}."
            )
        print(f"| {row['stage']} | {row['method']} | {result} |")


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    show_results(data)
    show_progression(data)


if __name__ == "__main__":
    main()
