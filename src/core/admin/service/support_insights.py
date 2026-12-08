"""Rules that turn a signed-up user's status and activity into a support follow-up."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

INACTIVE_AFTER = timedelta(days=14)
LOW_CREDIT_THRESHOLD = 5.0

SEGMENT_ONBOARDING = "onboarding"
SEGMENT_INACTIVE = "inactive"
SEGMENT_NO_PRODUCTS = "no_products"
SEGMENT_LOW_CREDITS = "low_credits"
SEGMENT_DISABLED = "disabled"
SEGMENT_ACTIVE = "active"
SEGMENT_NEEDS_OUTREACH = "needs_outreach"


@dataclass(frozen=True)
class SupportClassification:
    segments: tuple[str, ...]
    outreach_reason: Optional[str]
    priority: int


def classify_support_user(
    *,
    enabled: bool,
    onboarding_completed: bool,
    product_count: int,
    credits_remaining: float,
    has_used_credits: bool,
    last_seen: Optional[datetime],
    has_session: bool,
    sender_id_pending: bool,
    now: Optional[datetime] = None,
) -> SupportClassification:
    """Pick the single most useful reason to call, and every segment the user belongs to."""
    moment = now or datetime.now(timezone.utc)
    seen = _as_utc(last_seen)
    stale = seen is None or (moment - seen) >= INACTIVE_AFTER
    segments: list[str] = []

    if not enabled:
        segments.append(SEGMENT_DISABLED)
    if not onboarding_completed:
        segments.append(SEGMENT_ONBOARDING)
    if not has_session or stale:
        segments.append(SEGMENT_INACTIVE)
    if onboarding_completed and product_count <= 0:
        segments.append(SEGMENT_NO_PRODUCTS)
    if credits_remaining <= LOW_CREDIT_THRESHOLD and (has_used_credits or product_count > 0):
        segments.append(SEGMENT_LOW_CREDITS)

    reason, priority = _headline(
        enabled=enabled,
        onboarding_completed=onboarding_completed,
        product_count=product_count,
        credits_remaining=credits_remaining,
        has_session=has_session,
        stale=stale,
        sender_id_pending=sender_id_pending,
        low_credits=SEGMENT_LOW_CREDITS in segments,
    )
    if reason:
        segments.append(SEGMENT_NEEDS_OUTREACH)
    else:
        segments.append(SEGMENT_ACTIVE)
    return SupportClassification(segments=tuple(segments), outreach_reason=reason, priority=priority)


def _headline(
    *,
    enabled: bool,
    onboarding_completed: bool,
    product_count: int,
    credits_remaining: float,
    has_session: bool,
    stale: bool,
    sender_id_pending: bool,
    low_credits: bool,
) -> tuple[Optional[str], int]:
    if not onboarding_completed:
        return "Signed up but has not finished onboarding", 1
    if not has_session:
        return "Created an account and has not signed in again", 2
    if stale:
        return "No activity in the last 14 days", 3
    if product_count <= 0:
        return "Finished onboarding with no products listed", 4
    if low_credits:
        return f"Credits are low ({_credits_label(credits_remaining)} left)", 5
    if not enabled:
        return "Account is disabled", 6
    if sender_id_pending:
        return "SMS sender ID request is still pending", 7
    return None, 9


def whatsapp_url(phone: Optional[str]) -> Optional[str]:
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "233" + digits[1:]
    if len(digits) < 10:
        return None
    return f"https://wa.me/{digits}"


def _credits_label(amount: float) -> str:
    if amount <= 0:
        return "0"
    if float(amount).is_integer():
        return str(int(amount))
    return f"{amount:.1f}"


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
