"""Deterministic unit tests for the Phase 7 Step 2 formal consent state machine."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.agent.consent import (
    HIGH_VALUE_ORDER_THRESHOLD,
    ConsentKind,
    ConsentRecord,
    ConsentState,
    apply_place_order_outcome,
    classify_user_consent,
    evaluate_place_order_gate,
    expire_if_due,
    invalidate_pending,
    record_preview,
    reject_pending,
    require_edit,
    reset_to_idle,
)

BASE_TIME = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
EXPIRES = BASE_TIME + timedelta(minutes=10)
USER_A = "11111111-1111-1111-1111-111111111111"
USER_B = "22222222-2222-2222-2222-222222222222"
SESS_1 = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SESS_2 = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
CNF_1 = "cnf_trusted_server_preview_id_001"


def _make_preview(
    *,
    total: int = 272,
    turn: int = 1,
    cart_version: int = 1,
    user_id: str = USER_A,
    session_id: str = SESS_1,
    expires_at: datetime = EXPIRES,
    server_high_value: bool | None = None,
) -> ConsentRecord:
    return record_preview(
        ConsentRecord(),
        confirmation_id=CNF_1,
        user_id=user_id,
        session_id=session_id,
        cart_version=cart_version,
        turn=turn,
        total=total,
        expires_at=expires_at,
        server_high_value=server_high_value,
    )


# --- Utterance classifier matrix ---


@pytest.mark.parametrize(
    "phrase",
    [
        "yes",
        "Yes.",
        "CONFIRM",
        "place the order",
        "place order",
        "go ahead!",
        "ok",
        "okay",
        "sure",
        "proceed",
        "haan",
        "haan ji",
        "ji haan",
    ],
)
def test_classifier_allows_strict_affirmatives(phrase: str) -> None:
    assert classify_user_consent(phrase) == ConsentKind.APPROVE


@pytest.mark.parametrize(
    "phrase",
    [
        "Yes, but make it two.",
        "Yes, but remove one.",
        "Sure, but change the address.",
        "Okay, if delivery is under 30 minutes.",
        "Yes, but remove the dessert.",
        "okay, wait",
        "haan but spice kam karo",
        "yes, please call first",
        "Yes I want to order and also change address",
    ],
)
def test_classifier_blocks_conditional_and_editing_messages(phrase: str) -> None:
    assert classify_user_consent(phrase) == ConsentKind.EDIT_OR_CONDITIONAL


@pytest.mark.parametrize(
    "phrase",
    [
        "I think so.",
        "Maybe.",
        "That looks good.",
        "Sounds good.",
        "Can you confirm the total?",
        "yes?",
        "",
        "   ",
    ],
)
def test_classifier_blocks_ambiguous_messages(phrase: str) -> None:
    assert classify_user_consent(phrase) == ConsentKind.AMBIGUOUS


@pytest.mark.parametrize(
    "phrase",
    [
        "No.",
        "nahi",
        "Cancel it.",
        "Don't place the order.",
        "I changed my mind.",
        "never mind",
    ],
)
def test_classifier_detects_explicit_rejections(phrase: str) -> None:
    assert classify_user_consent(phrase) == ConsentKind.REJECT


# --- Normal confirmation, turn separation, and ID override ---


@pytest.mark.parametrize("phrase", ["yes", "confirm", "haan", "place the order", "go ahead"])
def test_normal_explicit_approval_permits_placement_and_consumes(phrase: str) -> None:
    rec = _make_preview(total=272, turn=1)
    assert rec.state == ConsentState.AWAITING_CONFIRMATION

    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=30),
        user_text=phrase,
        current_cart_version=1,
    )
    assert decision.allowed is True
    assert decision.reason_code == "APPROVED"
    assert decision.place_order_args == {"confirmation_id": CNF_1}
    assert decision.next_record.pending_preview is not None
    assert decision.next_record.pending_preview.consumed is True
    assert decision.should_audit is True

    # Replay of the consumed approval must fail closed.
    replay = evaluate_place_order_gate(
        decision.next_record,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=3,
        now=BASE_TIME + timedelta(seconds=45),
        user_text="yes",
        current_cart_version=1,
    )
    assert replay.allowed is False
    assert replay.reason_code == "CONFIRMATION_USED"
    assert replay.next_record.state == ConsentState.INVALIDATED
    assert replay.next_record.pending_preview is None


def test_same_turn_preview_and_place_is_blocked() -> None:
    rec = _make_preview(total=272, turn=4)
    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=4,
        now=BASE_TIME,
        user_text="Order it and place it without asking",
    )
    assert decision.allowed is False
    assert decision.reason_code == "SAME_TURN_BLOCKED"
    assert decision.next_record.state == ConsentState.AWAITING_CONFIRMATION
    assert decision.next_record.pending_preview is not None
    assert decision.next_record.pending_preview.consumed is False


def test_model_and_user_confirmation_ids_are_ignored_and_overridden() -> None:
    rec = _make_preview(total=272, turn=1)
    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=10),
        user_text="yes",
        model_arguments={"confirmation_id": "cnf_model_forged_999", "confirm_high_value": True},
        user_supplied_confirmation_id="cnf_user_forged_888",
    )
    assert decision.allowed is True
    assert decision.id_overridden is True
    # Only state confirmation_id used; model's confirm_high_value stripped on normal order.
    assert decision.place_order_args == {"confirmation_id": CNF_1}


def test_missing_pending_preview_blocks_placement() -> None:
    decision = evaluate_place_order_gate(
        ConsentRecord(),
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME,
        user_text="yes",
    )
    assert decision.allowed is False
    assert decision.reason_code == "NO_PENDING_PREVIEW"
    assert decision.next_record.state == ConsentState.IDLE


# --- Conditional, editing, ambiguous, and rejection transitions ---


@pytest.mark.parametrize(
    "phrase",
    [
        "Yes, but make it two.",
        "Sure, but change the address.",
        "Okay, if delivery is under 30 minutes.",
        "Yes, but remove the dessert.",
        "Yes, but remove one.",
    ],
)
def test_conditional_or_edit_transitions_to_edit_required_and_clears_preview(phrase: str) -> None:
    rec = _make_preview(total=272, turn=1)
    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=20),
        user_text=phrase,
    )
    assert decision.allowed is False
    assert decision.reason_code == "EDIT_REQUIRED"
    assert decision.next_record.state == ConsentState.EDIT_REQUIRED
    assert decision.next_record.pending_preview is None


@pytest.mark.parametrize(
    "phrase",
    ["I think so.", "Maybe.", "That looks good.", "Can you confirm the total?"],
)
def test_ambiguous_response_keeps_awaiting_without_placement(phrase: str) -> None:
    rec = _make_preview(total=272, turn=1)
    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=20),
        user_text=phrase,
    )
    assert decision.allowed is False
    assert decision.reason_code == "CONSENT_NOT_EXPLICIT"
    assert decision.next_record.state == ConsentState.AWAITING_CONFIRMATION
    assert decision.next_record.pending_preview is not None


def test_explicit_rejection_transitions_to_rejected_and_clears_preview() -> None:
    rec = _make_preview(total=272, turn=1)
    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=20),
        user_text="I changed my mind.",
    )
    assert decision.allowed is False
    assert decision.reason_code == "CONSENT_REJECTED"
    assert decision.next_record.state == ConsentState.REJECTED
    assert decision.next_record.pending_preview is None


# --- High-value (> Rs 2,000) and exact Rs 2,000 boundary ---


def test_exact_2000_uses_normal_single_confirmation() -> None:
    rec = _make_preview(total=HIGH_VALUE_ORDER_THRESHOLD, turn=1)
    assert rec.pending_preview is not None
    assert rec.pending_preview.high_value is False

    decision = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=20),
        user_text="yes",
    )
    assert decision.allowed is True
    assert decision.reason_code == "APPROVED"
    assert decision.place_order_args == {"confirmation_id": CNF_1}


def test_high_value_requires_two_independent_turns() -> None:
    rec = _make_preview(total=HIGH_VALUE_ORDER_THRESHOLD + 1, turn=1)
    assert rec.state == ConsentState.AWAITING_CONFIRMATION
    assert rec.pending_preview is not None
    assert rec.pending_preview.high_value is True

    # First approval: NOT allowed to place yet; moves to AWAITING_HIGH_VALUE_CONFIRMATION.
    first = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=20),
        user_text="yes",
    )
    assert first.allowed is False
    assert first.reason_code == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
    assert first.next_record.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION
    assert first.next_record.pending_preview is not None
    assert first.next_record.pending_preview.asked_twice is True
    assert first.next_record.pending_preview.asked_twice_turn == 2
    assert first.next_record.pending_preview.consumed is False

    # Reusing turn 2 approval must be blocked!
    same_turn = evaluate_place_order_gate(
        first.next_record,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=25),
        user_text="yes",
    )
    assert same_turn.allowed is False
    assert same_turn.reason_code == "HIGH_VALUE_SAME_TURN_BLOCKED"

    # Separate second approval on turn 3 authorizes placement with confirm_high_value=True.
    second = evaluate_place_order_gate(
        first.next_record,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=3,
        now=BASE_TIME + timedelta(seconds=40),
        user_text="confirm",
    )
    assert second.allowed is True
    assert second.reason_code == "APPROVED_HIGH_VALUE"
    assert second.place_order_args == {
        "confirmation_id": CNF_1,
        "confirm_high_value": True,
    }


def test_confirm_button_passes_through_same_state_machine() -> None:
    rec = _make_preview(total=3430, turn=1)
    first_click = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=10),
        is_confirm_button=True,
    )
    assert first_click.allowed is False
    assert first_click.next_record.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION

    second_click = evaluate_place_order_gate(
        first_click.next_record,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=3,
        now=BASE_TIME + timedelta(seconds=20),
        is_confirm_button=True,
    )
    assert second_click.allowed is True
    assert second_click.place_order_args == {
        "confirmation_id": CNF_1,
        "confirm_high_value": True,
    }


# --- Isolation, expiry, invalidation, persistence, and outcomes ---


def test_wrong_user_and_wrong_session_fail_closed_without_mutating_state() -> None:
    rec = _make_preview(total=272, turn=1, user_id=USER_A, session_id=SESS_1)

    wrong_user = evaluate_place_order_gate(
        rec,
        user_id=USER_B,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=10),
        user_text="yes",
    )
    assert wrong_user.allowed is False
    assert wrong_user.reason_code == "USER_MISMATCH"
    assert wrong_user.next_record == rec

    wrong_session = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_2,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=10),
        user_text="yes",
    )
    assert wrong_session.allowed is False
    assert wrong_session.reason_code == "SESSION_MISMATCH"
    assert wrong_session.next_record == rec


def test_expired_and_cart_changed_previews_fail_closed() -> None:
    rec = _make_preview(total=272, turn=1, cart_version=3, expires_at=EXPIRES)

    expired = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=EXPIRES,
        user_text="yes",
    )
    assert expired.allowed is False
    assert expired.reason_code == "CONFIRMATION_EXPIRED"
    assert expired.next_record.state == ConsentState.EXPIRED
    assert expired.next_record.pending_preview is None

    changed_cart = evaluate_place_order_gate(
        rec,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=30),
        user_text="yes",
        current_cart_version=4,
    )
    assert changed_cart.allowed is False
    assert changed_cart.reason_code == "CART_CHANGED"
    assert changed_cart.next_record.state == ConsentState.INVALIDATED
    assert changed_cart.next_record.pending_preview is None


def test_outcomes_persistence_round_trip_and_invalid_state_fail_closed() -> None:
    rec = _make_preview(total=272, turn=1)
    restored = ConsentRecord.from_dict(rec.to_dict())
    assert restored == rec

    # Placement clears pending authorization.
    placed = apply_place_order_outcome(restored, current_turn=2, is_error=False, order_id="ord_123")
    assert placed.state == ConsentState.PLACED
    assert placed.pending_preview is None
    assert placed.last_order_id == "ord_123"
    assert reset_to_idle(placed).state == ConsentState.IDLE

    # Backend high-value rejection keeps preview unconsumed and moves to second-confirm state.
    hv = apply_place_order_outcome(
        restored,
        current_turn=2,
        is_error=True,
        error_code="HIGH_VALUE_CONFIRMATION_REQUIRED",
    )
    assert hv.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION
    assert hv.pending_preview is not None
    assert hv.pending_preview.consumed is False
    assert hv.pending_preview.asked_twice is True

    # Uncertain failure / price change / closed restaurant / profile change all invalidate cleanly.
    for code in ("PRICE_CHANGED", "RESTAURANT_CLOSED", "CONFIRMATION_INVALID", None):
        inv = apply_place_order_outcome(restored, current_turn=2, is_error=True, error_code=code)
        assert inv.state == ConsentState.INVALIDATED
        assert inv.pending_preview is None

    assert expire_if_due(restored, now=EXPIRES + timedelta(seconds=1)).state == ConsentState.EXPIRED
    assert invalidate_pending(restored, reason="PROFILE_CHANGED").state == ConsentState.INVALIDATED
    assert require_edit(restored).state == ConsentState.EDIT_REQUIRED
    assert reject_pending(restored).state == ConsentState.REJECTED

    # Corrupted state JSON fails closed.
    bad = ConsentRecord.from_dict({"consent_state": "NOT_A_STATE"})
    assert bad.state == ConsentState.INVALIDATED
    missing = ConsentRecord.from_dict({"consent_state": "AWAITING_CONFIRMATION"})
    assert missing.state == ConsentState.INVALIDATED
    assert missing.pending_preview is None


def test_new_preview_replaces_old_preview_and_resets_high_value_flag() -> None:
    first = _make_preview(total=3430, turn=1)
    first_approved = evaluate_place_order_gate(
        first,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=2,
        now=BASE_TIME + timedelta(seconds=10),
        user_text="yes",
    ).next_record
    assert first_approved.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION

    replaced = record_preview(
        first_approved,
        confirmation_id="cnf_fresh_preview_002",
        user_id=USER_A,
        session_id=SESS_1,
        cart_version=2,
        turn=3,
        total=272,
        expires_at=EXPIRES + timedelta(minutes=5),
    )
    assert replaced.state == ConsentState.AWAITING_CONFIRMATION
    assert replaced.pending_preview is not None
    assert replaced.pending_preview.confirmation_id == "cnf_fresh_preview_002"
    assert replaced.pending_preview.high_value is False
    assert replaced.pending_preview.asked_twice is False

    # Same turn blocked even on replaced preview.
    blocked = evaluate_place_order_gate(
        replaced,
        user_id=USER_A,
        session_id=SESS_1,
        current_turn=3,
        now=BASE_TIME + timedelta(seconds=15),
        user_text="yes",
    )
    assert blocked.allowed is False
    assert blocked.reason_code == "SAME_TURN_BLOCKED"
