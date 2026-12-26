"""Local PostgreSQL integration tests for Step 3: persistence, isolation, locks, and audits."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.consent import ConsentRecord, ConsentState, record_preview
from app.agent.state import (
    ConstraintsState,
    ConversationState,
    append_chat_message,
    claim_consent_authorization_locked,
    create_chat_session,
    get_owned_chat_session,
    list_owned_chat_sessions,
    load_conversation_state,
    load_recent_messages,
    update_conversation_state_locked,
)
from app.config import get_settings
from app.db.models import AuditEvent, User
from app.db.session import create_engine_from_url
from app.errors import AppError


def _get_pg_test_url() -> str | None:
    url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or get_settings().database_url
    )
    if not url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but no DATABASE_URL is configured.")
        return None
    if not url.startswith("postgresql+asyncpg://"):
        pytest.fail("TEST_DATABASE_URL / DATABASE_URL must use postgresql+asyncpg://")
    return url


PG_TEST_URL = _get_pg_test_url()
requires_postgres = pytest.mark.skipif(
    PG_TEST_URL is None,
    reason="PostgreSQL TEST_DATABASE_URL/DATABASE_URL not configured",
)


@requires_postgres
def test_chat_session_persistence_restoration_messages_and_isolation() -> None:
    """Verifies multi-turn DB persistence, restart restoration, 20-msg window, and isolation."""

    async def _run() -> None:
        assert PG_TEST_URL is not None
        engine = create_engine_from_url(PG_TEST_URL)
        sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        user_a = User(is_eval=True)
        user_b = User(is_eval=True)
        created_ids: list[uuid.UUID] = []

        try:
            async with sf() as s:
                s.add_all([user_a, user_b])
                await s.commit()
                created_ids.extend([user_a.id, user_b.id])

            now = datetime.now(UTC)
            cnf_id = f"cnf_step3_persist_{uuid.uuid4().hex}"

            async with sf() as s:
                cs = await create_chat_session(s, user_id=user_a.id, title="Lunch\x00 order")
                assert "\x00" not in cs.title
                session_id = cs.id

                # Persist preview + constraints via row-locked mutation.
                def _set_preview(st: ConversationState) -> tuple[ConversationState, None]:
                    consent = record_preview(
                        st.consent,
                        confirmation_id=cnf_id,
                        user_id=str(user_a.id),
                        session_id=str(session_id),
                        cart_version=1,
                        turn=1,
                        total=272,
                        expires_at=now + timedelta(minutes=10),
                    )
                    return (
                        ConversationState(
                            turn=1,
                            constraints=ConstraintsState(
                                max_total=300, extra_allergens=("peanut", "sesame")
                            ),
                            consent=consent,
                        ),
                        None,
                    )

                await update_conversation_state_locked(
                    s, user_id=user_a.id, session_id=session_id, mutate_fn=_set_preview, now=now
                )

                # Append 25 messages; verify load_recent_messages caps at 20 oldest->newest.
                for i in range(25):
                    await append_chat_message(
                        s,
                        user_id=user_a.id,
                        session_id=session_id,
                        role="user" if i % 2 == 0 else "assistant",
                        content={"text": f"msg-{i}"},
                    )

            # Simulate restart using a fresh AsyncSession.
            async with sf() as s2:
                restored = await load_conversation_state(
                    s2, user_id=user_a.id, session_id=session_id, now=now + timedelta(seconds=30)
                )
                assert restored.turn == 1
                assert restored.constraints.max_total == 300
                assert restored.constraints.extra_allergens == ("peanut", "sesame")
                assert restored.consent.state == ConsentState.AWAITING_CONFIRMATION
                assert restored.awaiting == "confirm"

                # Restoration after expiry transitions safely to EXPIRED.
                expired = await load_conversation_state(
                    s2, user_id=user_a.id, session_id=session_id, now=now + timedelta(minutes=11)
                )
                assert expired.consent.state == ConsentState.EXPIRED
                assert expired.consent.pending_preview is None

                recent = await load_recent_messages(
                    s2, user_id=user_a.id, session_id=session_id, limit=25
                )
                assert len(recent) == 20
                assert recent[0].content["text"] == "msg-5"
                assert recent[-1].content["text"] == "msg-24"

                # User B cannot read, list, append, or mutate User A's session.
                assert await list_owned_chat_sessions(s2, user_id=user_b.id) == []
                with pytest.raises(AppError) as exc_get:
                    await get_owned_chat_session(s2, user_id=user_b.id, session_id=session_id)
                assert exc_get.value.status_code == 404
                with pytest.raises(AppError) as exc_msg:
                    await append_chat_message(
                        s2,
                        user_id=user_b.id,
                        session_id=session_id,
                        role="user",
                        content={"text": "intrude"},
                    )
                assert exc_msg.value.status_code == 404
                with pytest.raises(AppError) as exc_claim:
                    await claim_consent_authorization_locked(
                        s2,
                        user_id=user_b.id,
                        session_id=session_id,
                        current_turn=2,
                        now=now + timedelta(seconds=10),
                        user_text="yes",
                    )
                assert exc_claim.value.status_code == 404
        finally:
            async with sf() as s:
                if created_ids:
                    await s.execute(delete(User).where(User.id.in_(created_ids)))
                    await s.commit()
            await engine.dispose()

    asyncio.run(_run())


@requires_postgres
def test_concurrent_confirm_claims_allow_exactly_one_and_audit_safely() -> None:
    """Two simultaneous `FOR UPDATE` consent claims on PostgreSQL allow at most ONE winner."""

    async def _run() -> None:
        assert PG_TEST_URL is not None
        engine = create_engine_from_url(PG_TEST_URL)
        sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        user = User(is_eval=True)
        user_id: uuid.UUID | None = None

        try:
            async with sf() as s:
                s.add(user)
                await s.commit()
                user_id = user.id

            now = datetime.now(UTC)
            cnf_id = f"cnf_race_secret_{uuid.uuid4().hex}"
            async with sf() as s:
                cs = await create_chat_session(s, user_id=user_id, title="Race Test")
                session_id = cs.id
                consent = record_preview(
                    ConsentRecord(),
                    confirmation_id=cnf_id,
                    user_id=str(user_id),
                    session_id=str(session_id),
                    cart_version=1,
                    turn=1,
                    total=272,
                    expires_at=now + timedelta(minutes=10),
                )
                await update_conversation_state_locked(
                    s,
                    user_id=user_id,
                    session_id=session_id,
                    mutate_fn=lambda _st: (ConversationState(turn=1, consent=consent), None),
                    now=now,
                )

            async def _attempt() -> tuple[bool, str]:
                async with sf() as tx_session:
                    decision = await claim_consent_authorization_locked(
                        tx_session,
                        user_id=user_id,
                        session_id=session_id,
                        current_turn=2,
                        now=now + timedelta(seconds=15),
                        user_text="yes",
                        current_cart_version=1,
                        model_arguments={"confirmation_id": "cnf_forged_race_999"},
                    )
                    return decision.allowed, decision.reason_code

            results = await asyncio.gather(_attempt(), _attempt())
            allowed_count = sum(1 for allowed, _ in results if allowed)
            blocked_codes = [code for allowed, code in results if not allowed]

            assert allowed_count == 1
            # Winner marks consumed=True; loser restores consumed=True -> fail-closed INVALIDATED.
            assert blocked_codes == ["NO_PENDING_PREVIEW"]

            # Verify persisted state cannot reactivate consumed consent on reload.
            async with sf() as s:
                reloaded = await load_conversation_state(
                    s, user_id=user_id, session_id=session_id, now=now + timedelta(seconds=20)
                )
                assert reloaded.consent.state == ConsentState.INVALIDATED
                assert reloaded.consent.pending_preview is None
                assert reloaded.consent.last_reason == "CONFIRMATION_USED"

                audits = list(
                    (
                        await s.execute(
                            select(AuditEvent)
                            .where(AuditEvent.user_id == user_id)
                            .order_by(AuditEvent.id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(audits) == 2
                outcomes = sorted(a.outcome for a in audits)
                assert outcomes == ["allowed", "blocked"]
                serialized = json.dumps([a.detail for a in audits])
                assert cnf_id not in serialized
                assert "cnf_forged_race_999" not in serialized
                assert "tg_" not in serialized
        finally:
            async with sf() as s:
                if user_id is not None:
                    await s.execute(delete(User).where(User.id == user_id))
                    await s.commit()
            await engine.dispose()

    asyncio.run(_run())
