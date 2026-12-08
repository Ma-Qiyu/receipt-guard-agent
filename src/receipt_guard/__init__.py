"""Receipt-grounded pre-write and turn-end guards for one workflow session."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from . import rules

_WRITE_RULES = ("provider_order", "provider_bundle", "payer_letter")
_OUTCOMES = (
    "intercepted",
    "successful_write",
    "changed_args_write",
    "confirmed_write",
    "completion_passed",
    "abandoned",
    "tool_error",
    "turn_end_continuations",
)
_SUBMISSION_OUTCOMES = (
    "obligations_recorded",
    "cleared_by_submission",
    "cleared_by_disposition_change",
    "turn_end_continuations",
)


class Action(StrEnum):
    ALLOW = "ALLOW"
    REQUEST_RECHECK = "REQUEST_RECHECK"


@dataclass(frozen=True)
class Decision:
    action: Action = Action.ALLOW
    rule: str | None = None
    entity: str | None = None
    message: str = ""
    fields: tuple[str, ...] = ()
    read_tool: str | None = None
    read_args: rules.Args | None = None
    action_tool: str | None = None
    fingerprint: str | None = None
    confirmed: bool = False
    resolves_entity: str | None = None
    source_order: str | None = None


def _field(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _failed(receipt: object) -> bool:
    return (
        receipt is None or isinstance(receipt, BaseException) or _field(receipt, "isError") is True
    )


def _json_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate receipt field")
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid receipt constant {value}")


def _body(receipt: object) -> rules.Args | None:
    if _failed(receipt):
        return None
    structured = _field(receipt, "structuredContent")
    if isinstance(structured, Mapping):
        return structured
    content = _field(receipt, "content")
    if isinstance(content, (list, tuple)) and len(content) == 1:
        block = content[0]
        if _field(block, "type") == "text" and isinstance(raw := _field(block, "text"), str):
            try:
                decoded = json.loads(
                    raw, object_pairs_hook=_json_object, parse_constant=_reject_constant
                )
            except (ValueError, RecursionError):
                return None
            return decoded if isinstance(decoded, dict) else None
    if isinstance(receipt, Mapping) and not {"content", "structuredContent"} & receipt.keys():
        return receipt
    return None


def _fingerprint(args: rules.Args) -> str:
    encoded = json.dumps(dict(args), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


class ReceiptGuard:
    """Observe receipts and decide writes synchronously inside a single async session."""

    def __init__(self, *, pa_turn_end: bool = True) -> None:
        self.turn = 0
        self._sequence = 0
        self._order_events: dict[int, rules.OrderEvidence] = {}
        self._payer_events: dict[int, rules.Disposition | rules.LetterEvidence] = {}
        self._confirmations: dict[tuple[str, str, str], int] = {}
        self._dispatch_turn: dict[str, int] = {}
        self._in_flight: set[str] = set()
        self._intercepts: dict[tuple[str, str], Decision] = {}
        self._pending_submissions: dict[str, None] = {}
        self._pa_turn_end = pa_turn_end
        self._counts = {rule: Counter() for rule in (*_WRITE_RULES, "provider_submission")}

    def start_turn(self) -> None:
        """Advance once before a new response, including its parallel tool calls."""
        self.turn += 1

    def next_call_id(self) -> int:
        """Reserve a sequence number before dispatch to order concurrent read receipts."""
        self._sequence += 1
        return self._sequence

    def observe(
        self, tool: str, args: rules.Args, receipt: object, *, source_call_id: int | None = None
    ) -> None:
        if _failed(receipt):
            return
        case = rules.identifier(args.get("case_id"))
        if tool in rules.MATERIAL_WRITES and case:
            self._revoke_confirmation(case)
            if self._pa_turn_end and tool in (rules.FINALIZE_PROVIDER, rules.SUBMIT_AUTHORIZATION):
                body = _body(receipt)
                if body is not None:
                    self._update_submission(
                        case, rules.provider_disposition(tool, case, args, body)
                    )
            return

        body = _body(receipt)
        if body is None:
            return
        if source_call_id is None or tool == rules.CREATE_CASE:
            source_call_id = self.next_call_id()
        if tool in (rules.CREATE_CASE, rules.PATIENT_CHART, rules.CANDIDATE_ORDERS):
            evidence = rules.order_evidence(tool, args, body)
            if evidence:
                self._order_events[source_call_id] = evidence
        elif tool in (rules.ROUTE, rules.FINALIZE_PAYER, rules.SUMMARY):
            disposition = rules.payer_disposition(tool, args, body)
            if disposition:
                self._payer_events[source_call_id] = disposition
        elif tool in rules.OBSERVED_TOOLS:
            letter = rules.letter_evidence(tool, args, body)
            if letter:
                self._payer_events[source_call_id] = letter

    def before_write(self, tool: str, args: rules.Args) -> Decision:
        """Return a decision and reserve any confirmed bundle dispatch."""
        if tool == rules.BUNDLE and (case := rules.identifier(args.get("case_id"))):
            return self._before_bundle(case, args)
        if tool == rules.CREATE_CASE and (owner := rules.identifier(args.get("patient_id"))):
            return self._before_order(owner, args)
        if tool == rules.CLAIM_DONE:
            pending = self._pending_letter()
            if pending:
                case, kind = pending
                return Decision(
                    Action.REQUEST_RECHECK,
                    "payer_letter",
                    case,
                    f"Check the letter inventory and generate the missing {kind} letter.",
                    ("letter_type",),
                    rules.LETTER_LIST,
                    {"case_id": case},
                    f"payer_letter_center.generate_{kind}",
                )
            return Decision(rule="payer_letter")
        return Decision()

    def _before_order(self, owner: str, args: rules.Args) -> Decision:
        inventories: dict[str, dict[str, str]] = {}
        for sequence in sorted(self._order_events):
            event = self._order_events[sequence]
            if event.replaces_inventory:
                inventories[event.owner] = {}
            inventories.setdefault(event.owner, {}).update(event.codes)
        fields = rules.order_conflict(args, inventories)
        source = rules.identifier(args.get("source_order_id"))
        previous = self._intercepts.get(("provider_order", owner))
        if previous is None and source is not None:
            previous = next(
                (
                    item
                    for (rule, _), item in self._intercepts.items()
                    if rule == "provider_order" and item.source_order == source
                ),
                None,
            )
        return Decision(
            Action.REQUEST_RECHECK if fields else Action.ALLOW,
            "provider_order",
            owner,
            message="Recheck the selected owner, source order, and procedure code."
            if fields
            else "",
            fields=fields,
            read_tool=rules.CANDIDATE_ORDERS if fields else None,
            read_args={"patient_id": owner} if fields else None,
            fingerprint=_fingerprint(args),
            resolves_entity=previous.entity if previous else None,
            source_order=source,
        )

    def _revoke_confirmation(self, case: str) -> None:
        for key in tuple(self._confirmations):
            if key[0] == case:
                del self._confirmations[key]

    def _before_bundle(self, case: str, args: rules.Args) -> Decision:
        parameters = {"include_chart_summary": True, "include_form_responses": True, **args}
        fingerprint = _fingerprint(parameters)
        key = (case, rules.BUNDLE, fingerprint)
        requested = self._confirmations.get(key)
        busy = case in self._in_flight or self._dispatch_turn.get(case) == self.turn
        if not busy and requested is not None and requested < self.turn:
            self._revoke_confirmation(case)
            self._dispatch_turn[case] = self.turn
            self._in_flight.add(case)
            return Decision(
                rule="provider_bundle", entity=case, fingerprint=fingerprint, confirmed=True
            )
        if not busy and requested is None:
            self._revoke_confirmation(case)
            self._confirmations[key] = self.turn
        message = (
            "A bundle write already reached dispatch. Review its receipt before trying again."
            if busy
            else "Confirm this bundle in a later response using the same case and arguments."
        )
        return Decision(
            Action.REQUEST_RECHECK,
            "provider_bundle",
            case,
            message,
            ("case_id", "document_ids", "include_chart_summary", "include_form_responses"),
            rules.LIST_DOCUMENTS,
            {"case_id": case},
            fingerprint=fingerprint,
        )

    def _update_submission(self, case: str, state: str | None) -> None:
        counts = self._counts["provider_submission"]
        if state == "ready" and case not in self._pending_submissions:
            self._pending_submissions[case] = None
            counts["obligations_recorded"] += 1
        elif case in self._pending_submissions and state in ("submitted", "revised"):
            del self._pending_submissions[case]
            counter = (
                "cleared_by_submission" if state == "submitted" else "cleared_by_disposition_change"
            )
            counts[counter] += 1

    def _pending_letter(self) -> tuple[str, str] | None:
        dispositions: dict[str, str | None] = {}
        letters: dict[str, set[str]] = {}
        for sequence in sorted(self._payer_events):
            event = self._payer_events[sequence]
            if isinstance(event, rules.Disposition):
                if event.starts_obligation or event.case in dispositions:
                    dispositions[event.case] = event.letter
            else:
                if event.replaces_inventory:
                    letters[event.case] = set()
                letters.setdefault(event.case, set()).update(event.kinds)
        for case, kind in dispositions.items():
            if kind and kind not in letters.get(case, ()):
                return case, kind
        return None

    def turn_end_instruction(self, names: Mapping[str, str]) -> str | None:
        """Consume at most one continuation for each obligation rule per session."""
        letter_counts = self._counts["payer_letter"]
        pending = self._pending_letter()
        if pending and not letter_counts["turn_end_continuations"]:
            _, kind = pending
            action = names.get(f"payer_letter_center.generate_{kind}")
            if action:
                inventory = names.get(rules.LETTER_LIST)
                lookup = f" Check {inventory} first." if inventory else ""
                letter_counts["turn_end_continuations"] += 1
                return (
                    f"The finalized case needs a matching {kind} letter receipt.{lookup} "
                    f"If the letter is missing, call {action} for the same case and verify its receipt."
                )
        submission_counts = self._counts["provider_submission"]
        submit = names.get(rules.SUBMIT_AUTHORIZATION)
        if self._pending_submissions and submit and not submission_counts["turn_end_continuations"]:
            submission_counts["turn_end_continuations"] += 1
            finalize = names.get(rules.FINALIZE_PROVIDER)
            revise = f" or revise the disposition with {finalize}" if finalize else ""
            return (
                f"The ready case has no submission receipt. Call {submit} for that case "
                f"if appropriate{revise}."
            )
        return None

    def record_outcome(self, decision: Decision, receipt: object = None) -> None:
        """Record an intercept or consume a dispatch result exactly once per call."""
        rule = decision.rule
        if rule is None:
            return
        counts = self._counts[rule]
        entity = decision.entity
        if decision.action == Action.REQUEST_RECHECK:
            counts["intercepted"] += 1
            if entity is not None:
                self._intercepts.setdefault((rule, entity), decision)
            return

        if rule == "provider_bundle" and entity is not None:
            self._in_flight.discard(entity)
        key = (rule, decision.resolves_entity or entity)
        if _failed(receipt) or (rule == "payer_letter" and receipt != "task marked as done"):
            counts["tool_error"] += 1
            self._intercepts.pop(key, None)
        elif rule == "payer_letter":
            counts["completion_passed"] += 1
            for blocked in tuple(self._intercepts):
                if blocked[0] == rule:
                    del self._intercepts[blocked]
        else:
            previous = self._intercepts.pop(key, None)
            changed = previous is not None and previous.fingerprint != decision.fingerprint
            counts["successful_write"] += 1
            counts["changed_args_write"] += int(changed)
            counts["confirmed_write"] += int(decision.confirmed and not changed)

    def audit(self) -> dict[str, dict[str, int]]:
        """Export fixed rule names and integer counters."""
        abandoned = Counter(rule for rule, _ in self._intercepts)
        report = {
            rule: {
                outcome: abandoned[rule] if outcome == "abandoned" else self._counts[rule][outcome]
                for outcome in _OUTCOMES
            }
            for rule in _WRITE_RULES
        }
        if self._pa_turn_end:
            report["provider_submission"] = {
                name: self._counts["provider_submission"][name] for name in _SUBMISSION_OUTCOMES
            }
        return report
