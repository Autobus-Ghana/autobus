import unittest
from datetime import datetime, timedelta, timezone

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

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def _classify(**overrides):
    base = dict(
        enabled=True,
        onboarding_completed=True,
        product_count=3,
        credits_remaining=40,
        has_used_credits=True,
        last_seen=NOW - timedelta(days=1),
        has_session=True,
        sender_id_pending=False,
        now=NOW,
    )
    base.update(overrides)
    return classify_support_user(**base)


class SupportInsightsTest(unittest.TestCase):
    def test_unfinished_onboarding_is_the_first_call(self):
        result = _classify(onboarding_completed=False, has_session=False, product_count=0)
        self.assertEqual(result.priority, 1)
        self.assertIn("onboarding", result.outreach_reason)
        self.assertIn(SEGMENT_ONBOARDING, result.segments)
        self.assertIn(SEGMENT_NEEDS_OUTREACH, result.segments)

    def test_account_created_without_a_return_visit(self):
        result = _classify(has_session=False, last_seen=None, product_count=0, has_used_credits=False)
        self.assertEqual(result.priority, 2)
        self.assertIn(SEGMENT_INACTIVE, result.segments)
        self.assertIn("signed in", result.outreach_reason)

    def test_quiet_account_after_two_weeks(self):
        result = _classify(last_seen=NOW - timedelta(days=20))
        self.assertEqual(result.priority, 3)
        self.assertIn(SEGMENT_INACTIVE, result.segments)
        self.assertIn("14 days", result.outreach_reason)

    def test_onboarded_shop_with_an_empty_catalog(self):
        result = _classify(product_count=0, has_used_credits=False, credits_remaining=20)
        self.assertEqual(result.priority, 4)
        self.assertIn(SEGMENT_NO_PRODUCTS, result.segments)

    def test_low_balance_after_real_use(self):
        result = _classify(credits_remaining=2)
        self.assertEqual(result.priority, 5)
        self.assertIn(SEGMENT_LOW_CREDITS, result.segments)
        self.assertIn("low", result.outreach_reason)

    def test_recently_active_shop_needs_no_call(self):
        result = _classify()
        self.assertIsNone(result.outreach_reason)
        self.assertEqual(result.segments, (SEGMENT_ACTIVE,))

    def test_disabled_account_is_called_out_when_nothing_else_is_wrong(self):
        result = _classify(enabled=False)
        self.assertEqual(result.priority, 6)
        self.assertIn(SEGMENT_DISABLED, result.segments)
        self.assertIn(SEGMENT_NEEDS_OUTREACH, result.segments)

    def test_whatsapp_link_accepts_local_ghana_numbers(self):
        self.assertEqual(whatsapp_url("0244000000"), "https://wa.me/233244000000")
        self.assertEqual(whatsapp_url("+233 24 400 0000"), "https://wa.me/233244000000")
        self.assertIsNone(whatsapp_url(""))
        self.assertIsNone(whatsapp_url(None))


if __name__ == "__main__":
    unittest.main()
