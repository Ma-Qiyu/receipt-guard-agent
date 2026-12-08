import asyncio
import json
from types import SimpleNamespace

import pytest

from receipt_guard import ReceiptGuard
from receipt_guard.mcp_adapter import SEPARATORS, ToolAdapter, TurnResult, run_guarded


@pytest.mark.parametrize("separator", SEPARATORS)
def test_tool_names_render_for_rechecks_and_both_obligations(separator):
    def name(namespace, action):
        return f"{namespace}{separator}{action}"

    case_args = {"case_id": "synthetic-case"}
    route = name("triage", "route_case")
    finalize = name("auth", "finalize_provider_determination")
    submit = name("auth", "submit_authorization")
    generate = name("payer_letter_center", "generate_approval")
    inventory = name("payer_letter_center", "list")
    bundle = name("docs", "create_submission_bundle")
    documents = name("docs", "list_case_documents")
    dispatched = []

    async def call(tool, args):
        dispatched.append(tool)
        record = {"id": args["case_id"], "status": "approved"}
        body = {"case": record}
        if tool == route:
            body["route_record"] = {**args, "recommended_target": "gold_card_lane"}
        elif tool == generate:
            body = {"letter": {**args, "letter_type": "approval", "id": "synthetic-letter"}}
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(body))])

    async def scenario():
        guard = ReceiptGuard()
        tools = ToolAdapter(
            guard, call, [route, finalize, submit, generate, inventory, bundle, documents]
        )
        blocked = await tools(bundle, case_args)
        assert blocked["structuredContent"]["read_tool"] == documents
        await tools(route, case_args)
        await tools(finalize, {**case_args, "final_action": "submit_pa"})
        completion = await tools("local-claim_done", {})
        assert completion["structuredContent"]["read_tool"] == inventory
        assert completion["structuredContent"]["action_tool"] == generate
        assert completion["structuredContent"]["write_performed"] is False
        instructions = []

        async def turn(instruction):
            instructions.append(instruction)
            if len(instructions) == 2:
                assert inventory in instruction and generate in instruction
                await tools(generate, case_args)
            if len(instructions) == 3:
                assert finalize in instruction and submit in instruction
                await tools(submit, case_args)
            return TurnResult("finished")

        assert await run_guarded(tools, turn) == "finished"
        assert len(instructions) == 3
        assert dispatched == [route, finalize, generate, submit]

    asyncio.run(scenario())


def test_parallel_bundle_calls_never_repeat_dispatch_or_retry_exception():
    bundle = "docs__create_submission_bundle"
    args = {"case_id": "synthetic-case"}
    dispatched = 0

    async def call(tool, args):
        nonlocal dispatched
        dispatched += 1
        await asyncio.sleep(0)
        raise RuntimeError("Synthetic tool failure")

    async def scenario():
        guard = ReceiptGuard()
        tools = ToolAdapter(guard, call, [bundle])
        first = await asyncio.gather(tools(bundle, args), tools(bundle, args))
        assert all(item["structuredContent"]["status"] == "REQUEST_RECHECK" for item in first)
        guard.start_turn()
        next_result = await asyncio.gather(
            tools(bundle, args), tools(bundle, args), return_exceptions=True
        )
        assert isinstance(next_result[0], RuntimeError)
        assert next_result[1]["structuredContent"]["status"] == "REQUEST_RECHECK"
        guard.start_turn()
        assert (await tools(bundle, args))["structuredContent"]["status"] == "REQUEST_RECHECK"
        assert guard.audit()["provider_bundle"]["tool_error"] == 1

    asyncio.run(scenario())
    assert dispatched == 1


def test_runner_advances_nonfinal_tool_turns_and_bounds_unfulfilled_obligation():
    dispatches = []
    instructions = []
    args = {"case_id": "synthetic-case"}

    async def call(name, args):
        dispatches.append(name)
        return {
            "case": {"id": args["case_id"], "status": "approved"},
            "route_record": {**args, "recommended_target": "gold_card_lane"},
        }

    async def scenario():
        guard = ReceiptGuard()
        route = "triage.route_case"
        generate = "payer_letter_center.generate_approval"
        tools = ToolAdapter(guard, call, [route, generate])

        async def turn(instruction):
            instructions.append(instruction)
            if len(instructions) == 1:
                await tools(route, args)
                return TurnResult("tool ran", final=False)
            return TurnResult("summary")

        assert await run_guarded(tools, turn) == "summary"
        assert guard.turn == 3
        assert instructions[:2] == [None, None]
        assert generate in instructions[2]
        assert dispatches == [route]

    asyncio.run(scenario())
