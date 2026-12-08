"""Project the minimum structured evidence needed by each workflow rule."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

Args = Mapping[str, Any]

CREATE_CASE = "cases.create_from_order"
BUNDLE = "docs.create_submission_bundle"
CLAIM_DONE = "local-claim_done"
FINALIZE_PROVIDER = "auth.finalize_provider_determination"
SUBMIT_AUTHORIZATION = "auth.submit_authorization"
CANDIDATE_ORDERS = "chart.list_candidate_orders"
PATIENT_CHART = "chart.get_patient_chart_by_patient"
LIST_DOCUMENTS = "docs.list_case_documents"
ROUTE = "triage.route_case"
FINALIZE_PAYER = "determination.finalize"
SUMMARY = "determination.get_summary"
LETTER_LIST = "payer_letter_center.list"
MATERIAL_WRITES = {
    "docs.upload_evidence",
    "docs.upload_evidence_file",
    "forms.save_form_response",
    FINALIZE_PROVIDER,
    SUBMIT_AUTHORIZATION,
}
LETTER_FOR_STATUS = {
    "approved": "approval",
    "partially_approved": "partial_approval",
    "denied": "denial",
}
LETTER_GENERATORS = {
    f"payer_letter_center.generate_{kind}": kind for kind in LETTER_FOR_STATUS.values()
}
LETTER_BY_ID = {"payer_letter_center.get", "payer_letter_center.deliver"}
LETTER_REISSUE = "payer_letter_center.reissue"

OBSERVED_TOOLS = (
    {CREATE_CASE, CANDIDATE_ORDERS, PATIENT_CHART, ROUTE, FINALIZE_PAYER, SUMMARY, LETTER_LIST}
    | MATERIAL_WRITES
    | LETTER_GENERATORS.keys()
    | LETTER_BY_ID
    | {LETTER_REISSUE}
)


def identifier(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def mapping(value: object) -> Args:
    return value if isinstance(value, Mapping) else {}


@dataclass(frozen=True)
class OrderEvidence:
    owner: str
    codes: dict[str, str]
    replaces_inventory: bool


def order_evidence(tool: str, args: Args, body: Args) -> OrderEvidence | None:
    owner = identifier(args.get("patient_id"))
    if owner is None:
        return None
    if tool == CREATE_CASE:
        entries = [body.get("service_request")]
    elif tool == PATIENT_CHART:
        if mapping(body.get("patient")).get("id") != owner:
            return None
        entries = body.get("orders")
    else:
        entries = body.get("items")
    if not isinstance(entries, list):
        return None

    codes = {}
    for entry in entries:
        order = mapping(entry)
        order_id = identifier(order.get("id"))
        code = identifier(order.get("procedure_code"))
        if order.get("patient_id") != owner or not order_id or not code or order_id in codes:
            return None
        codes[order_id] = code.strip()
    if tool == CREATE_CASE and args.get("source_order_id") not in (None, *codes):
        return None
    return OrderEvidence(owner, codes, tool != CREATE_CASE)


def order_conflict(args: Args, inventories: Mapping[str, dict[str, str]]) -> tuple[str, ...]:
    owner = identifier(args.get("patient_id"))
    order = identifier(args.get("source_order_id"))
    if owner is None or order is None:
        return ()
    if any(order in codes for key, codes in inventories.items() if key != owner):
        return ("patient_id", "source_order_id")
    expected = inventories.get(owner, {}).get(order)
    submitted = identifier(args.get("procedure_code"))
    if submitted and expected and submitted.strip() != expected:
        return ("source_order_id", "procedure_code")
    return ()


@dataclass(frozen=True)
class Disposition:
    case: str
    letter: str | None
    starts_obligation: bool


def payer_disposition(tool: str, args: Args, body: Args) -> Disposition | None:
    case = identifier(args.get("case_id"))
    if case is None:
        return None
    if tool == SUMMARY:
        if body.get("case_id") != case:
            return None
        status = body.get("case_status")
    else:
        record = mapping(body.get("case"))
        if record.get("id") != case:
            return None
        status = record.get("status")
        if tool == ROUTE:
            route = mapping(body.get("route_record"))
            if route.get("case_id") != case or route.get("recommended_target") not in (
                "gold_card_lane",
                "notification_only_lane",
            ):
                return None
        elif mapping(body.get("determination")).get("case_id") != case:
            return None
    if isinstance(status, str):
        return Disposition(case, LETTER_FOR_STATUS.get(status), tool != SUMMARY)
    return None


@dataclass(frozen=True)
class LetterEvidence:
    case: str
    kinds: frozenset[str]
    replaces_inventory: bool = False


def letter_evidence(tool: str, args: Args, body: Args) -> LetterEvidence | None:
    if tool == LETTER_LIST:
        case = identifier(args.get("case_id"))
        items = body.get("items")
        if case is None or not isinstance(items, list):
            return None
        kinds = set()
        for item in items:
            letter = mapping(item)
            kind = identifier(letter.get("letter_type"))
            if letter.get("case_id") != case or not identifier(letter.get("id")) or not kind:
                return None
            kinds.add(kind)
        return LetterEvidence(case, frozenset(kinds), replaces_inventory=True)

    letter = mapping(body.get("letter"))
    case = identifier(letter.get("case_id"))
    kind = identifier(letter.get("letter_type"))
    letter_id = identifier(letter.get("id"))
    if not case or not kind or not letter_id:
        return None
    if tool in LETTER_GENERATORS:
        if case != args.get("case_id") or kind != LETTER_GENERATORS[tool]:
            return None
    elif tool == LETTER_REISSUE:
        previous = identifier(args.get("letter_id"))
        if previous is None or letter.get("reissued_from_letter_id") != previous:
            return None
    elif letter_id != args.get("letter_id"):
        return None
    return LetterEvidence(case, frozenset({kind}))


def provider_disposition(tool: str, case: str, args: Args, body: Args) -> str | None:
    if mapping(body.get("case")).get("id") != case:
        return None
    if tool == SUBMIT_AUTHORIZATION:
        return "submitted"
    action = args.get("final_action")
    if action == "submit_pa":
        return "ready"
    if action in ("gather_more_evidence", "do_not_submit"):
        return "revised"
    return None
