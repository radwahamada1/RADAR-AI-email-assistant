"""Assistant chat and the human-in-the-loop approval endpoints (docs/AGENT_DESIGN.md)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent import new_conversation_title, run_agent
from app.ai.llm import LLMGateway
from app.ai.tools import ToolContext
from app.api.deps import CurrentAuthDep, SessionDep
from app.api.v1.mail import AccessDep
from app.core.errors import AppError, NotFoundError
from app.models import ActionProposal, Conversation, Message
from app.repositories import audit_repository as audit
from app.repositories import intelligence_repository as intel
from app.schemas.assistant import (
    ApproveIn,
    AssistantMessageIn,
    AssistantReply,
    ConversationDetail,
    ConversationList,
    ConversationOut,
    MessageOut,
    ProposalList,
    ProposalOut,
)
from app.services.actions import ActionService

router = APIRouter(tags=["assistant"])

_PREVIEW_KEYS = {
    "create_draft": ("to", "subject", "body"),
    "create_calendar_event": ("title", "start", "end", "description", "attendees"),
    # Inbox suggestions: the list the user approves (subjects/senders) and its size.
    "trash_emails": ("count", "emails", "reason"),
    "archive_emails": ("count", "emails", "reason"),
}


class AINotConfiguredError(AppError):
    status, code, title = 503, "ai_not_configured", "The AI assistant is not configured"


def proposal_out(p: ActionProposal) -> ProposalOut:
    keys = _PREVIEW_KEYS.get(p.action_type, ())
    return ProposalOut(
        id=p.id,
        action_type=p.action_type,
        summary=p.summary,
        consequences=p.consequences,
        warnings=p.warnings,
        preview={k: p.frozen_args.get(k) for k in keys},
        args_hash=p.args_hash,
        status=p.status,
        expires_at=p.expires_at,
        result=p.result,
        error=p.error,
    )


async def _message_out(session: Any, m: Message) -> MessageOut:
    ids = [uuid.UUID(i) for i in m.meta.get("proposal_ids", [])]
    proposals: list[ActionProposal] = []
    if ids:
        rows = await session.execute(
            select(ActionProposal).where(
                ActionProposal.id.in_(ids), ActionProposal.user_id == m.user_id
            )
        )
        proposals = list(rows.scalars())
    return MessageOut(
        id=m.id,
        role=m.role,
        content=m.content,
        created_at=m.created_at,
        email_ids=[uuid.UUID(i) for i in m.meta.get("email_ids", [])][:20],
        proposals=[proposal_out(p) for p in proposals],
    )


def _llm(request: Request) -> LLMGateway | None:
    llm: LLMGateway | None = getattr(request.app.state, "llm", None)
    return llm


async def _conversation(session: AsyncSession, user_id: uuid.UUID, cid: uuid.UUID) -> Conversation:
    conv = (
        await session.execute(
            select(Conversation).where(Conversation.id == cid, Conversation.user_id == user_id)
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found")
    return conv


@router.post("/assistant/messages", response_model=AssistantReply)
async def send_message(
    body: AssistantMessageIn,
    request: Request,
    auth: CurrentAuthDep,
    session: SessionDep,
    access: AccessDep,
) -> AssistantReply:
    llm = _llm(request)
    if llm is None:
        raise AINotConfiguredError("Set an AI provider key on the backend to enable the assistant.")
    request.app.state.rate_limiters["assistant"].hit(str(auth.user.id))
    user_id = auth.user.id
    if body.conversation_id:
        conv = await _conversation(session, user_id, body.conversation_id)
    else:
        conv = Conversation(user_id=user_id, title=new_conversation_title(body.text))
        session.add(conv)
        await session.flush()
    rows = await session.execute(
        select(Message)
        .where(Message.conversation_id == conv.id)
        .order_by(Message.created_at.desc(), Message.role.desc())
        .limit(20)
    )
    history = [(m.role, m.content) for m in reversed(list(rows.scalars()))]
    session.add(
        Message(
            user_id=user_id,
            conversation_id=conv.id,
            role="user",
            content=body.text,
            created_at=datetime.now(UTC),  # explicit: now() is per transaction, not per row
        )
    )
    settings = request.app.state.settings
    ctx = ToolContext(
        session=session,
        user_id=user_id,
        conversation_id=conv.id,
        access=access,
        actions=ActionService(session, settings, access),
    )
    prefs = await intel.get_preferences(session, user_id)
    result = await run_agent(
        llm,
        ctx,
        history,
        body.text,
        max_steps=settings.agent_max_steps,
        timezone=body.timezone,
        detail=prefs.assistant_detail,
        reply_tone=prefs.reply_tone,
    )
    reply = Message(
        user_id=user_id,
        conversation_id=conv.id,
        role="assistant",
        content=result.text,
        created_at=datetime.now(UTC),
        meta={
            "email_ids": list(dict.fromkeys(ctx.email_refs))[:20],
            "proposal_ids": ctx.proposal_ids,
            "steps": result.steps,
            "stopped": result.stopped,
            "usage": {"input": result.input_tokens, "output": result.output_tokens},
        },
    )
    session.add(reply)
    conv.updated_at = reply.created_at
    await session.flush()
    await session.refresh(reply)
    await audit.record(
        session,
        user_id=user_id,
        actor="agent",
        event_type="assistant.turn",
        target_type="conversation",
        target_id=str(conv.id),
        details={
            "steps": len(result.steps),
            "proposals": len(ctx.proposal_ids),
            "stopped": result.stopped,
        },
    )
    return AssistantReply(conversation_id=conv.id, message=await _message_out(session, reply))


@router.get("/assistant/conversations", response_model=ConversationList)
async def list_conversations(auth: CurrentAuthDep, session: SessionDep) -> ConversationList:
    rows = await session.execute(
        select(Conversation)
        .where(Conversation.user_id == auth.user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(50)
    )
    return ConversationList(
        items=[
            ConversationOut(id=c.id, title=c.title, updated_at=c.updated_at) for c in rows.scalars()
        ]
    )


@router.get("/assistant/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep
) -> ConversationDetail:
    conv = await _conversation(session, auth.user.id, conversation_id)
    rows = await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )
    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        messages=[await _message_out(session, m) for m in rows.scalars()],
    )


@router.delete("/assistant/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: uuid.UUID, auth: CurrentAuthDep, session: SessionDep
) -> Response:
    conv = await _conversation(session, auth.user.id, conversation_id)
    await session.execute(
        delete(ActionProposal).where(
            ActionProposal.conversation_id == conv.id, ActionProposal.status == "pending"
        )
    )
    await session.delete(conv)
    return Response(status_code=204)


@router.get("/actions", response_model=ProposalList)
async def pending_actions(
    request: Request, auth: CurrentAuthDep, session: SessionDep
) -> ProposalList:
    service = ActionService(session, request.app.state.settings, None)
    return ProposalList(items=[proposal_out(p) for p in await service.list_pending(auth.user.id)])


@router.post("/actions/{proposal_id}/approve", response_model=ProposalOut)
async def approve_action(
    proposal_id: uuid.UUID,
    body: ApproveIn,
    request: Request,
    auth: CurrentAuthDep,
    session: SessionDep,
    access: AccessDep,
) -> ProposalOut:
    service = ActionService(session, request.app.state.settings, access)
    try:
        p = await service.approve(auth.user.id, proposal_id, body.args_hash)
    except AppError:
        await session.commit()  # keep the "expired" transition even though we answer 409
        raise
    return proposal_out(p)


@router.post("/actions/{proposal_id}/reject", response_model=ProposalOut)
async def reject_action(
    proposal_id: uuid.UUID, request: Request, auth: CurrentAuthDep, session: SessionDep
) -> ProposalOut:
    service = ActionService(session, request.app.state.settings, None)
    return proposal_out(await service.reject(auth.user.id, proposal_id))
