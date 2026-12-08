from types import SimpleNamespace

import pytest

from receipt_guard import Action, ReceiptGuard, rules

BUNDLE_ARGS = {"case_id": "synthetic-a", "document_ids": ["synthetic-doc"]}
ORDER_ARGS = {
    "patient_id": "synthetic-owner",
    "source_order_id": "synthetic-order",
    "procedure_code": "00001",
}
CASE_ARGS = {"case_id": "synthetic-a"}
APPROVAL = "payer_letter_center.generate_approval"
PAYER_NAMES = {APPROVAL: "generate_approval", rules.LETTER_LIST: "list_letters"}
PA_NAMES = {
    rules.FINALIZE_PROVIDER: "finalize_provider",
    rules.SUBMIT_AUTHORIZATION: "submit",
}


def decide(guard, tool, args, result=None):
    decision = guard.before_write(tool, args)
    guard.record_outcome(decision, result)
    return decision


def order_inventory(*, order_id="synthetic-order", code="00001"):
    return {
        "items": [{"patient_id": ORDER_ARGS["patient_id"], "id": order_id, "procedure_code": code}]
    }


def approval(guard, case=CASE_ARGS["case_id"]):
    guard.observe(
        rules.ROUTE,
        {"case_id": case},
        {
            "case": {"id": case, "status": "approved"},
            "route_record": {"case_id": case, "recommended_target": "gold_card_lane"},
        },
    )


def letter(case="synthetic-a", kind="approval"):
    return {"letter": {"case_id": case, "letter_type": kind, "id": "synthetic-letter"}}


def provider_finalize(guard, disposition="submit_pa", case="synthetic-a", receipt=None):
    guard.observe(
        rules.FINALIZE_PROVIDER,
        {"case_id": case, "final_action": disposition},
        {"case": {"id": case}} if receipt is None else receipt,
    )


@pytest.mark.parametrize(
    ("override", "fields"),
    [
        ({"patient_id": "synthetic-other"}, ("patient_id", "source_order_id")),
        ({"procedure_code": "00002"}, ("source_order_id", "procedure_code")),
    ],
)
def test_observed_source_conflicts(override, fields):
    guard = ReceiptGuard()
    guard.observe(rules.CANDIDATE_ORDERS, ORDER_ARGS, order_inventory())
    decision = decide(guard, rules.CREATE_CASE, {**ORDER_ARGS, **override})
    assert decision.action == Action.REQUEST_RECHECK
    assert decision.fields == fields
    assert decision.read_tool == rules.CANDIDATE_ORDERS
    fixed = decide(guard, rules.CREATE_CASE, ORDER_ARGS, {})
    assert fixed.action == Action.ALLOW
    assert guard.audit()["provider_order"]["changed_args_write"] == 1
    assert guard.audit()["provider_order"]["abandoned"] == 0


def test_order_reads_apply_in_dispatch_order_and_allow_new_orders():
    guard = ReceiptGuard()
    earlier, later = guard.next_call_id(), guard.next_call_id()
    guard.observe(
        rules.CANDIDATE_ORDERS, ORDER_ARGS, order_inventory(code="00002"), source_call_id=later
    )
    guard.observe(rules.CANDIDATE_ORDERS, ORDER_ARGS, order_inventory(), source_call_id=earlier)
    args = {**ORDER_ARGS, "procedure_code": "00002"}
    assert guard.before_write(rules.CREATE_CASE, args).action == Action.ALLOW
    assert guard.before_write(rules.CREATE_CASE, ORDER_ARGS).action == Action.REQUEST_RECHECK
    assert guard.before_write(
        rules.CREATE_CASE, {**ORDER_ARGS, "source_order_id": None}
    ).action == (Action.ALLOW)
    guard.observe(
        rules.CREATE_CASE,
        {**ORDER_ARGS, "source_order_id": None},
        {
            "service_request": {
                "id": "synthetic-new",
                "patient_id": ORDER_ARGS["patient_id"],
                "procedure_code": "00003",
            }
        },
    )
    args = {**ORDER_ARGS, "source_order_id": "synthetic-new", "procedure_code": "00003"}
    assert guard.before_write(rules.CREATE_CASE, args).action == Action.ALLOW
    assert guard.before_write(rules.CREATE_CASE, {**args, "procedure_code": "00002"}).action == (
        Action.REQUEST_RECHECK
    )


def test_valid_chart_inventory_replaces_previous_orders():
    guard = ReceiptGuard()
    guard.observe(rules.CANDIDATE_ORDERS, ORDER_ARGS, order_inventory(code="00002"))
    guard.observe(
        rules.PATIENT_CHART,
        ORDER_ARGS,
        {
            "patient": {"id": ORDER_ARGS["patient_id"]},
            "orders": order_inventory()["items"],
        },
    )
    assert guard.before_write(rules.CREATE_CASE, ORDER_ARGS).action == Action.ALLOW


def test_confirmation_binds_to_later_turn_and_consumes_once():
    guard = ReceiptGuard()
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    guard.start_turn()
    args = {"include_chart_summary": True, **BUNDLE_ARGS}
    dispatched = guard.before_write(rules.BUNDLE, args)
    assert dispatched.action == Action.ALLOW
    assert dispatched.confirmed
    assert decide(guard, rules.BUNDLE, args).action == Action.REQUEST_RECHECK
    guard.record_outcome(dispatched, {"bundle_created": True})
    stats = guard.audit()["provider_bundle"]
    assert (stats["successful_write"], stats["confirmed_write"], stats["intercepted"]) == (1, 1, 3)


def test_case_and_argument_changes_require_own_confirmation():
    guard = ReceiptGuard()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    guard.start_turn()
    other = {**BUNDLE_ARGS, "case_id": "synthetic-b"}
    changed = {**BUNDLE_ARGS, "include_form_responses": False}
    assert decide(guard, rules.BUNDLE, other).action == Action.REQUEST_RECHECK
    assert decide(guard, rules.BUNDLE, changed).action == Action.REQUEST_RECHECK
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, other, {}).confirmed
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    assert decide(guard, rules.BUNDLE, changed).action == Action.REQUEST_RECHECK
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, changed, {}).confirmed
    assert guard.audit()["provider_bundle"]["changed_args_write"] == 1


@pytest.mark.parametrize("material_tool", sorted(rules.MATERIAL_WRITES))
def test_successful_material_change_revokes_only_its_case(material_tool):
    guard = ReceiptGuard()
    other = {**BUNDLE_ARGS, "case_id": "synthetic-b"}
    decide(guard, rules.BUNDLE, BUNDLE_ARGS)
    decide(guard, rules.BUNDLE, other)
    guard.observe(material_tool, CASE_ARGS, {"content": [{"type": "text", "text": "updated"}]})
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    assert decide(guard, rules.BUNDLE, other, {}).confirmed


def test_failed_material_write_keeps_confirmation_but_failed_bundle_consumes_it():
    guard = ReceiptGuard()
    decide(guard, rules.BUNDLE, BUNDLE_ARGS)
    guard.observe("docs.upload_evidence", CASE_ARGS, {"isError": True})
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS, {"isError": True}).confirmed
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS).action == Action.REQUEST_RECHECK
    guard.start_turn()
    assert decide(guard, rules.BUNDLE, BUNDLE_ARGS, {}).confirmed
    assert guard.audit()["provider_bundle"]["tool_error"] == 1


def test_pending_letter_needs_a_matching_successful_receipt():
    guard = ReceiptGuard()
    approval(guard)
    assert decide(guard, rules.CLAIM_DONE, {}).action == Action.REQUEST_RECHECK
    guard.observe(APPROVAL, CASE_ARGS, letter(case="synthetic-other"))
    guard.observe(APPROVAL, CASE_ARGS, letter(kind="denial"))
    guard.observe(APPROVAL, CASE_ARGS, {"isError": True, "structuredContent": letter()})
    assert guard.turn_end_instruction({}) is None
    assert "generate_approval" in guard.turn_end_instruction(PAYER_NAMES)
    assert guard.turn_end_instruction(PAYER_NAMES) is None
    assert guard.before_write(rules.CLAIM_DONE, {}).action == Action.REQUEST_RECHECK
    guard.observe(APPROVAL, CASE_ARGS, letter())
    assert decide(guard, rules.CLAIM_DONE, {}, "task marked as done").action == Action.ALLOW
    assert guard.audit()["payer_letter"]["completion_passed"] == 1


@pytest.mark.parametrize(
    "status,kind", [("denied", "denial"), ("partially_approved", "partial_approval")]
)
def test_letter_type_tracks_final_disposition_and_existing_inventory(status, kind):
    guard = ReceiptGuard()
    guard.observe(
        rules.FINALIZE_PAYER,
        CASE_ARGS,
        {
            "case": {"id": CASE_ARGS["case_id"], "status": status},
            "determination": CASE_ARGS,
        },
    )
    assert guard.before_write(rules.CLAIM_DONE, {}).action_tool.endswith(f"generate_{kind}")
    guard.observe(rules.LETTER_LIST, CASE_ARGS, {"items": [letter(kind=kind)["letter"]]})
    assert guard.before_write(rules.CLAIM_DONE, {}).action == Action.ALLOW
    guard.observe(rules.LETTER_LIST, CASE_ARGS, {"items": []})
    assert guard.before_write(rules.CLAIM_DONE, {}).action == Action.REQUEST_RECHECK


def test_summary_updates_an_existing_obligation_only():
    guard = ReceiptGuard()
    guard.observe(rules.SUMMARY, CASE_ARGS, {**CASE_ARGS, "case_status": "approved"})
    assert guard.turn_end_instruction(PAYER_NAMES) is None
    approval(guard)
    guard.observe(rules.SUMMARY, CASE_ARGS, {**CASE_ARGS, "case_status": "pending"})
    assert guard.turn_end_instruction(PAYER_NAMES) is None


def test_pa_obligation_binds_to_case_and_nudges_once():
    guard = ReceiptGuard()
    provider_finalize(guard, receipt={"case": {"id": "synthetic-other"}})
    assert guard.turn_end_instruction(PA_NAMES) is None
    provider_finalize(guard)
    provider_finalize(guard)
    guard.observe(rules.SUBMIT_AUTHORIZATION, CASE_ARGS, {"case": {"id": "synthetic-other"}})
    guard.observe(rules.SUBMIT_AUTHORIZATION, CASE_ARGS, {"isError": True})
    assert guard.turn_end_instruction({}) is None
    assert "submit" in guard.turn_end_instruction(PA_NAMES)
    assert guard.turn_end_instruction(PA_NAMES) is None
    guard.observe(rules.SUBMIT_AUTHORIZATION, CASE_ARGS, {"case": {"id": "synthetic-a"}})
    assert guard.audit()["provider_submission"] == {
        "obligations_recorded": 1,
        "cleared_by_submission": 1,
        "cleared_by_disposition_change": 0,
        "turn_end_continuations": 1,
    }


@pytest.mark.parametrize("disposition", ["gather_more_evidence", "do_not_submit"])
def test_pa_disposition_revision_clears_only_matching_case(disposition):
    guard = ReceiptGuard()
    provider_finalize(guard)
    provider_finalize(guard, disposition, case="synthetic-other")
    assert guard.audit()["provider_submission"]["cleared_by_disposition_change"] == 0
    provider_finalize(guard, disposition)
    assert guard.turn_end_instruction(PA_NAMES) is None
    assert guard.audit()["provider_submission"]["cleared_by_disposition_change"] == 1


def test_pa_turn_end_can_be_disabled():
    guard = ReceiptGuard(pa_turn_end=False)
    provider_finalize(guard)
    assert guard.turn_end_instruction(PA_NAMES) is None
    assert "provider_submission" not in guard.audit()


@pytest.mark.parametrize(
    "receipt",
    [
        {"content": [{"type": "text", "text": '{"items": [], "items": []}'}]},
        {"content": [{"type": "text", "text": '{"items": []} trailing'}]},
        {"content": [{"type": "text", "text": '{"items": [], "unused": NaN}'}]},
        {"isError": True, "structuredContent": {"items": []}},
        SimpleNamespace(isError=True, structuredContent={"items": []}),
    ],
)
def test_invalid_receipts_cannot_erase_order_evidence(receipt):
    guard = ReceiptGuard()
    guard.observe(rules.CANDIDATE_ORDERS, ORDER_ARGS, order_inventory(code="00002"))
    guard.observe(rules.CANDIDATE_ORDERS, ORDER_ARGS, receipt)
    assert guard.before_write(rules.CREATE_CASE, ORDER_ARGS).action == Action.REQUEST_RECHECK


def test_audit_contains_only_fixed_rule_names_and_integers():
    guard = ReceiptGuard()
    decide(guard, rules.BUNDLE, BUNDLE_ARGS)
    approval(guard)
    provider_finalize(guard)
    report = guard.audit()
    assert set(report) == {
        "provider_order",
        "provider_bundle",
        "payer_letter",
        "provider_submission",
    }
    assert all(type(value) is int for counts in report.values() for value in counts.values())
    assert "synthetic" not in repr(report)
    assert report["provider_bundle"]["abandoned"] == 1
