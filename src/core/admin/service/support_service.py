"""Customer-support queue over signed-up merchant accounts."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.admin.dto.admin_dto import OnboardingAnswer
from core.admin.dto.support_dto import (
    SupportActivityItem,
    SupportNoteCreate,
    SupportNoteResponse,
    SupportQueueResponse,
    SupportSummary,
    SupportUserDetail,
    SupportUserRow,
)
from core.admin.model.support_note import SupportNote
from core.admin.service.admin_service import AdminService, _fmt_date, _iso_date
from core.admin.service.support_insights import (
    SEGMENT_ACTIVE,
    SEGMENT_DISABLED,
    SEGMENT_INACTIVE,
    SEGMENT_LOW_CREDITS,
    SEGMENT_NEEDS_OUTREACH,
    SEGMENT_NO_PRODUCTS,
    SEGMENT_ONBOARDING,
    classify_support_user,
    whatsapp_url,
)
from core.auth.model.refreshtoken import RefreshToken
from core.credits.model.credit_types import CreditType
from core.credits.model.credit_usage_log import CreditUsageLog
from core.credits.model.user_credit_balance import UserCreditBalance
from core.customers.model.customer import Customer
from core.orders.model.order import Order
from core.product.model.product import Product
from core.sms_sender_id.model.SmsSenderIdRegistration import (
    SmsSenderIdRegistration,
    SmsSenderIdStatus,
)
from core.subscription.model.subscription_plan import SubscriptionPlan
from core.subscription.model.user_subscription import SubscriptionStatus, UserSubscription
from core.user.model.User import User, UserStatus


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _latest(*values: Optional[datetime]) -> Optional[datetime]:
    present = [_as_utc(value) for value in values if value is not None]
    if not present:
        return None
    return max(present)


class SupportService:
    def __init__(self, db: Session):
        self.db = db
        self.admin = AdminService(db)

    def queue(self) -> SupportQueueResponse:
        users = (
            self.db.query(User)
            .filter(self.admin._merchant_filter(), self.admin._not_deleted())
            .all()
        )
        rows = [self._row(user, self._signals()) for user in users]
        rows.sort(key=lambda row: (row.priority, row.lastSeenAt or "9999", row.signedUpAt or ""))
        summary = SupportSummary(
            total=len(rows),
            needsOutreach=sum(1 for row in rows if SEGMENT_NEEDS_OUTREACH in row.segments),
            onboarding=sum(1 for row in rows if SEGMENT_ONBOARDING in row.segments),
            inactive=sum(1 for row in rows if SEGMENT_INACTIVE in row.segments),
            noProducts=sum(1 for row in rows if SEGMENT_NO_PRODUCTS in row.segments),
            lowCredits=sum(1 for row in rows if SEGMENT_LOW_CREDITS in row.segments),
            disabled=sum(1 for row in rows if SEGMENT_DISABLED in row.segments),
            active=sum(1 for row in rows if SEGMENT_ACTIVE in row.segments),
        )
        return SupportQueueResponse(summary=summary, users=rows)

    def detail(self, user_id: str) -> SupportUserDetail:
        user = self._merchant_or_404(user_id)
        row = self._row(user, self._signals())
        return SupportUserDetail(
            **row.model_dump(),
            onboardingAnswers=self._answers(user),
            activity=self._activity(user),
            notes=self._notes(user.id),
        )

    def add_note(self, user_id: str, payload: SupportNoteCreate, author: User) -> SupportUserDetail:
        user = self._merchant_or_404(user_id)
        body = payload.body.strip()
        if not body:
            raise HTTPException(status_code=422, detail="Write a note before saving")
        self.db.add(
            SupportNote(
                user_id=user.id,
                author_id=author.id,
                author_name=author.fullname or author.email,
                body=body,
            )
        )
        self.db.commit()
        return self.detail(user.id)

    def _merchant_or_404(self, user_id: str) -> User:
        user = (
            self.db.query(User)
            .filter(User.id == user_id, self.admin._merchant_filter())
            .first()
        )
        if not user or str(user.status or "").upper() == UserStatus.DELETED.value:
            raise HTTPException(status_code=404, detail="Signed-up user not found")
        return user

    def _signals(self) -> dict:
        now = datetime.now(timezone.utc)
        products = dict(
            self.db.query(Product.user_id, func.count(Product.product_id))
            .filter(Product.user_id.isnot(None))
            .group_by(Product.user_id)
            .all()
        )
        orders = dict(
            self.db.query(Order.user_id, func.count(Order.order_id))
            .filter(Order.user_id.isnot(None))
            .group_by(Order.user_id)
            .all()
        )
        last_order = dict(
            self.db.query(Order.user_id, func.max(Order.created_at))
            .filter(Order.user_id.isnot(None))
            .group_by(Order.user_id)
            .all()
        )
        customers = dict(
            self.db.query(Customer.user_id, func.count(Customer.id)).group_by(Customer.user_id).all()
        )
        sessions = {
            user_id: (int(count or 0), created)
            for user_id, count, created in self.db.query(
                RefreshToken.user_id, func.count(RefreshToken.id), func.max(RefreshToken.created_at)
            )
            .group_by(RefreshToken.user_id)
            .all()
        }
        usage = {
            user_id: (int(count or 0), created)
            for user_id, count, created in self.db.query(
                CreditUsageLog.user_id, func.count(CreditUsageLog.id), func.max(CreditUsageLog.created_at)
            )
            .group_by(CreditUsageLog.user_id)
            .all()
        }
        credit_rows = (
            self.db.query(
                UserCreditBalance.user_id,
                UserCreditBalance.credit_type,
                func.sum(UserCreditBalance.remaining),
            )
            .filter(UserCreditBalance.period_end >= now)
            .group_by(UserCreditBalance.user_id, UserCreditBalance.credit_type)
            .all()
        )
        credits: Dict[str, float] = {}
        wallet: Dict[str, float] = {}
        for user_id, credit_type, remaining in credit_rows:
            amount = float(remaining or 0)
            credits[user_id] = credits.get(user_id, 0) + amount
            if credit_type == CreditType.WALLET.value:
                wallet[user_id] = amount
        plans = self._active_plans(now)
        sender = self._sender_status()
        note_counts = dict(
            self.db.query(SupportNote.user_id, func.count(SupportNote.id)).group_by(SupportNote.user_id).all()
        )
        return {
            "products": products,
            "orders": orders,
            "last_order": last_order,
            "customers": customers,
            "sessions": sessions,
            "usage": usage,
            "credits": credits,
            "wallet": wallet,
            "plans": plans,
            "sender": sender,
            "note_counts": note_counts,
            "now": now,
        }

    def _active_plans(self, now: datetime) -> Dict[str, str]:
        rows = (
            self.db.query(UserSubscription.user_id, SubscriptionPlan.name, UserSubscription.expires_at)
            .join(SubscriptionPlan, SubscriptionPlan.id == UserSubscription.plan_id)
            .filter(UserSubscription.status == SubscriptionStatus.ACTIVE.value)
            .all()
        )
        chosen: Dict[str, tuple[datetime, str]] = {}
        for user_id, name, expires_at in rows:
            expires = _as_utc(expires_at)
            if expires is None or expires <= now:
                continue
            current = chosen.get(user_id)
            if current is None or expires > current[0]:
                chosen[user_id] = (expires, name)
        return {user_id: name for user_id, (_, name) in chosen.items()}

    def _sender_status(self) -> Dict[str, str]:
        rows = (
            self.db.query(SmsSenderIdRegistration.user_id, SmsSenderIdRegistration.status)
            .filter(SmsSenderIdRegistration.is_active.is_(True))
            .all()
        )
        status_by_user: Dict[str, str] = {}
        for user_id, status in rows:
            current = status_by_user.get(user_id)
            value = status.value if isinstance(status, SmsSenderIdStatus) else str(status)
            if current == SmsSenderIdStatus.PENDING.value:
                continue
            status_by_user[user_id] = value
        return status_by_user

    def _row(self, user: User, signals: dict) -> SupportUserRow:
        session_count, last_session = signals["sessions"].get(user.id, (0, None))
        usage_count, last_usage = signals["usage"].get(user.id, (0, None))
        last_seen = _latest(last_session, last_usage, signals["last_order"].get(user.id), user.updated_at)
        product_count = int(signals["products"].get(user.id, 0) or 0)
        credits = signals["wallet"].get(user.id, signals["credits"].get(user.id, 0.0))
        sender_status = signals["sender"].get(user.id, "")
        classification = classify_support_user(
            enabled=bool(user.enabled),
            onboarding_completed=bool(user.onboarding_completed),
            product_count=product_count,
            credits_remaining=float(credits or 0),
            has_used_credits=usage_count > 0,
            last_seen=last_seen,
            has_session=session_count > 0,
            sender_id_pending=sender_status == SmsSenderIdStatus.PENDING.value,
            now=signals["now"],
        )
        phone = user.whatsapp_number or user.phone or ""
        if user.enabled:
            account_status = "active"
        elif user.onboarding_completed:
            account_status = "suspended"
        else:
            account_status = "unverified"
        seen = _as_utc(last_seen)
        created = _as_utc(user.created_at)
        return SupportUserRow(
            id=user.id,
            company=user.company or user.fullname,
            fullName=user.fullname,
            email=user.email,
            phone=user.phone or "",
            whatsappUrl=whatsapp_url(phone),
            location=user.location or "",
            currency=(user.currency_code or "GHS").upper(),
            accountStatus=account_status,
            enabled=bool(user.enabled),
            onboardingCompleted=bool(user.onboarding_completed),
            planName=signals["plans"].get(user.id, "No plan"),
            productCount=product_count,
            orderCount=int(signals["orders"].get(user.id, 0) or 0),
            customerCount=int(signals["customers"].get(user.id, 0) or 0),
            creditsRemaining=round(float(credits or 0), 1),
            lastSeen=_fmt_date(seen) if seen else "Never",
            lastSeenAt=seen.isoformat() if seen else "",
            signedUp=_fmt_date(created),
            signedUpAt=created.isoformat() if created else _iso_date(user.created_at),
            outreachReason=classification.outreach_reason,
            segments=list(classification.segments),
            priority=classification.priority,
            senderIdStatus=sender_status,
            noteCount=int(signals["note_counts"].get(user.id, 0) or 0),
        )

    def _answers(self, user: User):
        if not isinstance(user.onboarding_profile, dict):
            return None
        return [
            OnboardingAnswer(question=str(key), answer="" if value is None else str(value))
            for key, value in user.onboarding_profile.items()
        ]

    def _activity(self, user: User) -> list[SupportActivityItem]:
        items: list[tuple[datetime, SupportActivityItem]] = []
        created = _as_utc(user.created_at)
        if created:
            items.append((created, SupportActivityItem(at=_fmt_date(created), kind="signup", label="Signed up")))
        sessions = (
            self.db.query(RefreshToken)
            .filter(RefreshToken.user_id == user.id)
            .order_by(RefreshToken.created_at.desc())
            .limit(5)
            .all()
        )
        for token in sessions:
            when = _as_utc(token.created_at)
            if when:
                items.append((when, SupportActivityItem(at=_fmt_date(when), kind="signin", label="Signed in")))
        logs = (
            self.db.query(CreditUsageLog)
            .filter(CreditUsageLog.user_id == user.id)
            .order_by(CreditUsageLog.created_at.desc())
            .limit(8)
            .all()
        )
        for log in logs:
            when = _as_utc(log.created_at)
            if not when:
                continue
            amount = int(log.amount) if float(log.amount).is_integer() else round(float(log.amount), 1)
            items.append(
                (
                    when,
                    SupportActivityItem(
                        at=_fmt_date(when),
                        kind="credits",
                        label=f"Used {amount} credits · {log.operation}",
                    ),
                )
            )
        orders = (
            self.db.query(Order)
            .filter(Order.user_id == user.id)
            .order_by(Order.created_at.desc())
            .limit(5)
            .all()
        )
        for order in orders:
            when = _as_utc(order.created_at)
            if not when:
                continue
            status = str(order.order_status or "pending")
            items.append(
                (
                    when,
                    SupportActivityItem(
                        at=_fmt_date(when),
                        kind="order",
                        label=f"Order {order.order_number} · {status} · {order.currency_code} {order.total_amount}",
                    ),
                )
            )
        items.sort(key=lambda item: item[0], reverse=True)
        return [item for _, item in items[:15]]

    def _notes(self, user_id: str) -> list[SupportNoteResponse]:
        notes = (
            self.db.query(SupportNote)
            .filter(SupportNote.user_id == user_id)
            .order_by(SupportNote.created_at.desc())
            .all()
        )
        return [
            SupportNoteResponse(
                id=note.id,
                authorName=note.author_name,
                body=note.body,
                created=_fmt_date(note.created_at),
            )
            for note in notes
        ]
