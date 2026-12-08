"""Run three synthetic workflows using local async tools."""

import asyncio
import json
from collections import Counter

from . import Action, ReceiptGuard, rules
from .mcp_adapter import ToolAdapter, TurnResult, run_guarded


async def bundle_demo() -> ReceiptGuard:
    print("1. Provider PA | Confirm a submission bundle")
    guard = ReceiptGuard()
    calls = 0

    async def dispatch(name, args):
        nonlocal calls
        calls += 1
        return {"bundle_created": True}

    bundle = "docs__create_submission_bundle"
    tools = ToolAdapter(guard, dispatch, [bundle, "docs__list_case_documents"])
    args = {"case_id": "synthetic-pa-bundle", "document_ids": ["synthetic-document"]}
    guard.start_turn()
    result = await tools(bundle, args)
    print(f"   First request: {result['structuredContent']['status']} ({calls} writes)")
    guard.start_turn()
    result = await tools(bundle, args)
    assert result["bundle_created"]
    print(f"   Later response with matching arguments: allowed ({calls} write)")
    return guard


async def _obligation_demo(*, payer: bool) -> ReceiptGuard:
    guard = ReceiptGuard()
    args = {"case_id": "synthetic-um" if payer else "synthetic-pa-submit"}
    case = args["case_id"]
    approval = "payer_letter_center-generate_approval"
    route = "triage-route_case"
    finalize = "auth_finalize_provider_determination"
    submit = "auth_submit_authorization"

    async def dispatch(name, params):
        if name == route:
            return {
                "case": {"id": case, "status": "approved"},
                "route_record": {"case_id": case, "recommended_target": "gold_card_lane"},
            }
        if name == approval:
            return {
                "letter": {"id": "synthetic-letter", "case_id": case, "letter_type": "approval"}
            }
        return {"case": {"id": case}}

    names = [route, approval, "payer_letter_center-list"] if payer else [finalize, submit]
    tools = ToolAdapter(guard, dispatch, names)
    action = approval if payer else submit

    async def turn(instruction):
        if instruction is None:
            if payer:
                await tools(route, args)
            else:
                await tools(finalize, {**args, "final_action": "submit_pa"})
            print("   First response: plain-text completion")
            return TurnResult("Completion requested")
        assert action in instruction
        print(f"   Continuation: {instruction}")
        await tools(action, args)
        if payer:
            assert guard.before_write(rules.CLAIM_DONE, {}).action == Action.ALLOW
        else:
            assert guard.audit()["provider_submission"]["cleared_by_submission"] == 1
        return TurnResult("Matching action receipt recorded")

    print(f"   Final response: {await run_guarded(tools, turn)}")
    return guard


async def main() -> None:
    totals: dict[str, Counter[str]] = {}

    def collect(guard: ReceiptGuard) -> None:
        for rule, counts in guard.audit().items():
            totals.setdefault(rule, Counter()).update(counts)

    collect(await bundle_demo())
    print("2. Payer UM | Generate a missing approval letter")
    collect(await _obligation_demo(payer=True))
    print("3. Provider PA | Submit after a ready disposition")
    collect(await _obligation_demo(payer=False))
    print("Rule counts")
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
