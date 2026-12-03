"""Per-email intelligence pipeline.

1. ``after_sync`` (inside sync, body still in memory): classify → rule extraction (tasks,
   calendar entries, action/urgent flags, priority) → triage → decide whether the email is worth
   an LLM call → enqueue ``ai.analyze_email``.
2. ``analyze`` (worker job): re-fetch the body from Gmail (bodies are never stored) → classify if
   needed → LLM structured extraction → grounding → store insight, tasks, job-application updates →
   recompute priority with deadline / action signals. Mode ``rules`` only runs step 1's rule
   extraction (backfill of mail synced before the extractor existed).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.grounding import ground, mask_secrets
from app.ai.llm import ANALYZE_PROMPT_VERSION, AnalysisRequest, LLMError, LLMGateway
from app.core.config import Settings
from app.core.logging import get_logger
from app.integrations.gmail.client import GmailAuthError, GmailNotFoundError
from app.integrations.gmail.parser import ParsedMessage, parse_message
from app.models import ConnectedAccount, Email, JobApplication
from app.repositories import account_repository as accounts
from app.repositories import intelligence_repository as intel
from app.repositories import job_repository as jobs
from app.services import priority
from app.services import rule_extraction as rules
from app.services.automation import Automation
from app.services.classification import classify
from app.services.google_access import AccountReauthRequired, GoogleAccess

log = get_logger("radar.processing")

ANALYZE_JOB = "ai.analyze_email"
BULK_LABELS = frozenset({"promotions", "newsletters"})
STAGE_RANK = {"applied": 0, "assessment": 1, "interviewing": 2, "offer": 3}
TERMINAL = {"rejected", "withdrawn"}


def llm_worthy(labels: list[str], uncertain: list[str]) -> bool:
    """Skip the LLM for confidently bulk-only email: every predicted label is promotions or
    newsletters and no other label is borderline."""
    return not (labels and set(labels) <= BULK_LABELS and set(uncertain) <= BULK_LABELS)


def company_key(name: str) -> str:
    key = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    key = re.sub(r"\b(inc|ltd|llc|gmbh|corp|corporation|company|co|the)\b", " ", key)
    return re.sub(r"\s+", " ", key).strip()


def position_key(position: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (position or "").lower()).strip()


class Processor:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        access: GoogleAccess,
        llm: LLMGateway | None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.access = access
        self.llm = llm

    # --- step 1: during sync ----------------------------------------------------------

    async def after_sync(
        self, account: ConnectedAccount, email_id: uuid.UUID, msg: ParsedMessage
    ) -> None:
        email = await intel.email_by_id(self.session, email_id)
        if email is None:
            return
        if not email.labels_corrected:
            await self._classify_and_score(account, email, msg)
        await self.apply_rules(account, email, msg)
        if not email.labels_corrected:
            await self._maybe_enqueue_analysis(account.user_id, email)

    async def apply_rules(
        self, account: ConnectedAccount, email: Email, msg: ParsedMessage, *, notify: bool = True
    ) -> None:
        """Deterministic extraction (works without an AI key): tasks, calendar entries, the
        action/urgent flags and the priority they imply. Idempotent per email. ``notify=False``
        for backfills: mail the user already has must not raise "new" notifications."""
        prefs = await intel.get_preferences(self.session, account.user_id)
        bulk = msg.list_unsubscribe or msg.precedence in ("bulk", "list")
        found = rules.extract(
            subject=msg.subject,
            text=msg.text,
            received=msg.internal_date,
            gmail_labels=msg.label_ids,
            bulk=bool(bulk),
        )
        auto = Automation(self.session, notify_new=notify)
        rule_due = min(
            (t.due_at for t in found.tasks if t.due_at and t.due_precision != "vague"), default=None
        )
        action = found.action_required or email.action_required
        result = await self._priority(account, email, bool(bulk), action=action, due=rule_due)
        email.priority_level, email.priority_score = result.level, result.score
        await auto.save_rule_tasks(email, prefs, found.tasks)
        for event in found.events:
            await auto.save_event(email, prefs, event)
        due = await auto.open_deadline(email.id)
        if due != rule_due:
            result = await self._priority(account, email, bool(bulk), action=action, due=due)
        urgent = result.level == "critical" or (
            due is not None and timedelta(0) <= due - auto.now <= timedelta(hours=72)
        )
        await intel.update_email(
            self.session,
            email.id,
            priority_score=result.score,
            priority_level=result.level,
            priority_reasons=result.reasons,
            action_required=action,
            urgent=urgent,
            rules_version=rules.RULES_VERSION,
        )
        email.priority_level, email.urgent, email.action_required = result.level, urgent, action
        await auto.notify_important_email(email, prefs)

    async def _classify_and_score(
        self, account: ConnectedAccount, email: Email, msg: ParsedMessage
    ) -> None:
        prediction = classify(msg)
        labels = prediction.labels if prediction else []
        values: dict[str, object] = {"processing_state": "classified"}
        if prediction:
            values.update(
                labels=labels,
                label_scores=prediction.scores,
                uncertain_labels=prediction.uncertain,
                classifier_version=prediction.model_version,
            )
            email.labels, email.label_scores, email.uncertain_labels = (
                labels,
                prediction.scores,
                prediction.uncertain,
            )
        result = await self._priority(
            account, email, msg.list_unsubscribe or msg.precedence in ("bulk", "list")
        )
        values.update(
            priority_score=result.score,
            priority_level=result.level,
            priority_reasons=result.reasons,
        )
        await intel.update_email(self.session, email.id, **values)

    async def _priority(
        self,
        account: ConnectedAccount,
        email: Email,
        bulk: bool,
        *,
        action: bool = False,
        due: datetime | None = None,
    ) -> priority.PriorityResult:
        to = {a.get("address", "").lower() for a in email.to_addresses}
        return priority.score(
            priority.PriorityInput(
                labels=list(email.labels),
                label_scores=dict(email.label_scores),
                sender_address=email.from_address,
                direct_to_user=account.email.lower() in to,
                bulk=bulk,
                sender_rule=await intel.sender_rule_for(
                    self.session, account.user_id, email.from_address
                ),
                action_required=action,
                due_at=due,
                gmail_important="IMPORTANT" in (email.gmail_label_ids or []),
                starred="STARRED" in (email.gmail_label_ids or []),
            )
        )

    async def _maybe_enqueue_analysis(self, user_id: uuid.UUID, email: Email) -> None:
        if self.llm is None:
            await intel.update_email(self.session, email.id, insight_state="skipped")
            return
        prefs = await intel.get_preferences(self.session, user_id)
        if not prefs.ai_enabled or not llm_worthy(list(email.labels), list(email.uncertain_labels)):
            await intel.update_email(self.session, email.id, insight_state="skipped")
            return
        await intel.update_email(self.session, email.id, insight_state="queued")
        await jobs.enqueue(
            self.session,
            ANALYZE_JOB,
            {"email_id": str(email.id)},
            user_id=user_id,
            idempotency_key=f"{ANALYZE_JOB}:{email.id}",
        )

    async def request_analysis(self, user_id: uuid.UUID, email: Email) -> bool:
        """User-initiated analysis (e.g. of a gated email). Returns False if AI is unavailable."""
        if self.llm is None:
            return False
        await intel.update_email(self.session, email.id, insight_state="queued")
        await jobs.enqueue(
            self.session,
            ANALYZE_JOB,
            {"email_id": str(email.id)},
            user_id=user_id,
            idempotency_key=f"{ANALYZE_JOB}:{email.id}:manual:{datetime.now(UTC):%Y%m%d%H%M}",
        )
        return True

    # --- step 2: analysis job ---------------------------------------------------------

    async def analyze(
        self, email_id: uuid.UUID, *, classify_only: bool = False, rules_only: bool = False
    ) -> None:
        email = await intel.email_by_id(self.session, email_id)
        if email is None:
            return
        account = await accounts.get_by_id(self.session, email.connected_account_id)
        if account is None or account.status != "active":
            return
        try:
            resource = await self.access.gmail(self.session, account.id).get_message(
                email.gmail_message_id
            )
        except GmailNotFoundError:
            # Gone from Gmail: mark processed so the rules backfill does not retry it forever.
            await intel.update_email(
                self.session, email.id, insight_state="failed", rules_version=rules.RULES_VERSION
            )
            return
        except (AccountReauthRequired, GmailAuthError):
            await accounts.update_account(self.session, account.id, status="reauth_required")
            return
        msg = parse_message(resource)
        if email.classifier_version is None and not email.labels_corrected:
            await self._classify_and_score(account, email, msg)
        if rules_only or email.rules_version != rules.RULES_VERSION:
            # Re-fetched mail (backfill, or analysis of older mail) is not new to the user.
            await self.apply_rules(account, email, msg, notify=False)
        if rules_only:
            return
        if classify_only:
            await self._maybe_enqueue_analysis(account.user_id, email)
            return
        if self.llm is None:
            await intel.update_email(self.session, email.id, insight_state="skipped")
            return
        if (
            await intel.insights_today(self.session, account.user_id)
            >= self.settings.ai_daily_email_limit
        ):
            log.info("ai_daily_limit_reached", user_id=str(account.user_id))
            await intel.update_email(self.session, email.id, insight_state="skipped")
            return

        source = f"{msg.subject or ''}\n{msg.text}"
        try:
            result = await self.llm.analyze_email(
                AnalysisRequest(
                    subject=msg.subject or "",
                    sender=f"{msg.sender.name or ''} <{msg.sender.address}>"
                    if msg.sender
                    else "unknown",
                    received=msg.internal_date.isoformat(),
                    body=msg.text,
                    labels=list(email.labels),
                )
            )
        except LLMError as exc:
            log.warning("analysis_failed", reason=exc.code)
            await intel.update_email(self.session, email.id, insight_state="failed")
            if exc.code == "llm_unavailable":
                raise  # transient: let the job retry with backoff
            return

        g = ground(result.analysis, source, now=msg.internal_date)
        a = g.analysis
        await intel.save_insight(
            self.session,
            user_id=account.user_id,
            email_id=email.id,
            summary=mask_secrets(a.summary)[:400],
            purpose=a.purpose[:120],
            action_required=a.action_required,
            facts=[f.model_dump() for f in g.facts],
            people=[p.model_dump() for p in a.people[:10]],
            next_steps=[mask_secrets(s)[:200] for s in a.next_steps[:3]],
            llm_model=result.model,
            prompt_version=ANALYZE_PROMPT_VERSION,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            dropped_items=g.dropped + (1 if a.contains_instructions_to_assistant else 0),
        )
        earliest: datetime | None = None
        prefs = await intel.get_preferences(self.session, account.user_id)
        auto = Automation(self.session)
        if g.tasks:
            # The LLM's grounded tasks replace the rule extractor's untouched guesses.
            await auto.supersede_rule_tasks(email.id)
        for task, due_at, precision in g.tasks:
            title = task.title.strip()[:200]
            if prefs.auto_extract_tasks:
                await auto.save_task(
                    email,
                    prefs,
                    title=title,
                    description=(task.description or "")[:1000] or None,
                    category=rules.category_for(f"{title} {task.evidence}"),
                    due_at=due_at,
                    due_precision=precision,
                    due_text=(task.due_text or "")[:200] or None,
                    confidence=task.confidence,
                    evidence=task.evidence,
                    origin="extracted",
                )
            if (
                due_at
                and precision in ("datetime", "date", "week")
                and (earliest is None or due_at < earliest)
            ):
                earliest = due_at
        if g.job is not None:
            await self._apply_job_update(account.user_id, email, g.job, msg.internal_date)

        bulk = bool(email.list_headers.get("list_unsubscribe")) or email.list_headers.get(
            "precedence"
        ) in ("bulk", "list")
        action = a.action_required or email.action_required
        earliest = earliest or await auto.open_deadline(email.id)
        result_p = await self._priority(account, email, bulk, action=action, due=earliest)
        urgent = result_p.level == "critical" or (
            earliest is not None and timedelta(0) <= earliest - auto.now <= timedelta(hours=72)
        )
        await intel.update_email(
            self.session,
            email.id,
            insight_state="done",
            priority_score=result_p.score,
            priority_level=result_p.level,
            priority_reasons=result_p.reasons,
            action_required=action,
            urgent=urgent,
        )

    async def _apply_job_update(
        self, user_id: uuid.UUID, email: Email, job: object, occurred: datetime
    ) -> None:
        from app.ai.schemas import JobUpdate

        assert isinstance(job, JobUpdate)
        ckey = company_key(job.company)
        if not ckey:
            return
        mkey = f"{ckey}|{position_key(job.position)}"
        app = await intel.find_job_application(self.session, user_id, ckey, mkey)
        stage = job.stage
        interview_at = None
        if job.interview_iso:
            try:
                interview_at = datetime.fromisoformat(job.interview_iso.replace("Z", "+00:00"))
                interview_at = (
                    interview_at if interview_at.tzinfo else interview_at.replace(tzinfo=UTC)
                )
            except ValueError:
                interview_at = None
        if app is None:
            app = JobApplication(
                user_id=user_id,
                company=job.company.strip()[:200],
                position=(job.position or "").strip()[:200] or None,
                status=stage if stage in STAGE_RANK or stage in TERMINAL else "applied",
                applied_on=occurred.date() if stage == "applied" else None,
                next_interview_at=interview_at,
                last_activity_at=occurred,
                match_key=mkey,
            )
            self.session.add(app)
            await self.session.flush()
        else:
            if app.position is None and job.position:
                app.position = job.position.strip()[:200]
                app.match_key = mkey
            current = app.status
            if stage in TERMINAL or (
                stage in STAGE_RANK
                and current not in TERMINAL
                and STAGE_RANK[stage] > STAGE_RANK.get(current, -1)
            ):
                app.status = stage
            if interview_at:
                app.next_interview_at = interview_at
            if app.last_activity_at is None or occurred > app.last_activity_at:
                app.last_activity_at = occurred
        app.next_action = {
            "interviewing": "Prepare for the interview",
            "assessment": "Complete the assessment",
            "offer": "Review the offer",
            "applied": "Wait for a reply; follow up in 7 days",
        }.get(app.status)
        await intel.add_job_event(
            self.session,
            user_id=user_id,
            job_application_id=app.id,
            source_email_id=email.id,
            stage=stage,
            occurred_at=occurred,
            note=job.evidence[:300],
        )
