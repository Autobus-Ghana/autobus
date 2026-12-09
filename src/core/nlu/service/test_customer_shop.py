import unittest

from core.nlu.service.customer_shop import (
    CatalogItem,
    classify_customer_shop_intent,
    extract_product_query_name,
    extract_quantity,
    is_clear_product_subject,
    is_questionish_product_name,
    looks_like_existing_order_question,
    mentioned_size,
    resolve_catalog_query,
)


def _item(name: str, product_id: str = "p1", price: str = "10") -> CatalogItem:
    return CatalogItem(product_id=product_id, name=name, price=price, stock=12)


class CustomerShopOrderParsingTests(unittest.TestCase):
    def test_extracts_mango_juice_and_quantity_from_instagram_phrasing(self):
        text = "I want mango juice 20pcs"
        self.assertEqual(extract_product_query_name(text), "mango juice")
        self.assertEqual(extract_quantity(text), 20)

    def test_matches_listed_mango_juice_and_places_order_slots(self):
        catalog = [_item("Mango Juice", "mj")]
        intent, slots, _ = classify_customer_shop_intent(
            "I want mango juice 20pcs", catalog=catalog
        )
        self.assertEqual(intent, "create_order")
        self.assertEqual(slots.get("item_name"), "Mango Juice")
        self.assertEqual(slots.get("quantity"), "20")
        self.assertEqual(slots.get("product_id"), "mj")
        self.assertNotIn("I want", slots.get("item_name", ""))

    def test_matches_product_with_extra_catalog_words(self):
        catalog = [_item("Fresh Mango Juice 500ml", "fmj")]
        intent, slots, _ = classify_customer_shop_intent(
            "I want mango juice 20pcs", catalog=catalog
        )
        self.assertEqual(intent, "create_order")
        self.assertEqual(slots.get("item_name"), "Fresh Mango Juice 500ml")
        self.assertEqual(slots.get("quantity"), "20")

    def test_token_match_when_catalog_words_are_not_contiguous(self):
        catalog = [_item("Mango Fruit Juice", "mfj"), _item("Apple Juice", "aj")]
        matches = resolve_catalog_query("mango juice", catalog)
        self.assertEqual([item.name for item in matches], ["Mango Fruit Juice"])

    def test_does_not_quote_full_sentence_when_product_is_unknown(self):
        intent, slots, _ = classify_customer_shop_intent(
            "I want mango juice 20pcs", catalog=[]
        )
        self.assertEqual(intent, "create_order")
        self.assertEqual(slots.get("item_name"), "mango juice")
        self.assertEqual(slots.get("quantity"), "20")

    def test_existing_i_want_to_order_phrasing_still_works(self):
        catalog = [_item("Mango Juice", "mj")]
        intent, slots, _ = classify_customer_shop_intent(
            "I want to order mango juice", catalog=catalog
        )
        self.assertEqual(intent, "create_order")
        self.assertEqual(slots.get("item_name"), "Mango Juice")

    def test_catalog_browse_is_unchanged(self):
        intent, slots, _ = classify_customer_shop_intent(
            "what products do you have", catalog=[_item("Mango Juice")]
        )
        self.assertEqual(intent, "view_products")
        self.assertEqual(slots, {})

    def test_product_query_still_views_named_item(self):
        catalog = [_item("Mango Juice", "mj")]
        intent, slots, _ = classify_customer_shop_intent(
            "do you have mango juice", catalog=catalog
        )
        self.assertEqual(intent, "view_product")
        self.assertEqual(slots.get("product_name"), "Mango Juice")


class ExistingOrderQuestionTests(unittest.TestCase):
    def test_delivery_and_past_order_are_not_new_purchases(self):
        self.assertTrue(looks_like_existing_order_question("When do I receive my order"))
        self.assertTrue(looks_like_existing_order_question("Did you create my order from yesterday?"))
        self.assertTrue(looks_like_existing_order_question("I placed an order for 2 shoes yesterday"))
        self.assertTrue(looks_like_existing_order_question("I asked for 3"))

    def test_a_new_purchase_is_not_an_existing_order_question(self):
        self.assertFalse(looks_like_existing_order_question("I want mango juice 20pcs"))
        self.assertFalse(looks_like_existing_order_question("What products are available"))

    def test_size_question_is_not_a_product_name(self):
        self.assertTrue(is_questionish_product_name("Pls is this available in size 39?"))
        self.assertEqual(mentioned_size("Pls is this available in size 39?"), "39")
        self.assertFalse(is_questionish_product_name("Naa"))

    def test_catalog_copy_invites_a_purchase(self):
        from core.nlu.service.customer_shop import format_customer_catalog

        text = format_customer_catalog([_item("Naa")], for_cards=True)
        self.assertIn("tap a product card", text.lower())
        self.assertIn("Naa", text)

    def test_unavailable_subject_lists_categories_without_dumping_catalog(self):
        from core.nlu.service.customer_shop import CatalogItem, reply_refuses_catalog, unavailable_subject_reply

        catalog = [
            CatalogItem(product_id="1", name="Ace", price="100", stock=2, category="Heels"),
            CatalogItem(product_id="2", name="Mira", price="80", stock=1, category="Flats"),
        ]
        text = unavailable_subject_reply("laptops", catalog)
        self.assertNotIn("laptops", text.lower())
        self.assertNotIn("don't have", text.lower())
        self.assertIn("Heels", text)
        self.assertIn("Flats", text)
        self.assertNotIn("Ace", text)
        self.assertFalse(reply_refuses_catalog(text))

    def test_catalog_groups_variation_rows(self):
        from core.nlu.service.customer_shop import format_customer_catalog

        text = format_customer_catalog(
            [
                _item("Belle · Black · 37", "1"),
                _item("Belle · Black · 38", "2"),
                _item("Emlet · coffee · 40", "3"),
            ]
        )
        self.assertIn("Belle (2 options)", text)
        self.assertIn("Emlet", text)
        self.assertNotIn("Black · 37", text)


class LocationAndDeliveryAreNotProductsTests(unittest.TestCase):
    def test_whereabouts_is_not_a_product_subject(self):
        self.assertFalse(is_clear_product_subject("Im at adenta"))
        self.assertTrue(is_clear_product_subject("mango juice"))
        self.assertFalse(is_clear_product_subject("Can you deliver to my location"))

    def test_delivery_question_is_not_a_product_search(self):
        catalog = [_item("Mango Juice", "mj"), _item("Adenta Bread", "ab")]
        intent, slots, _ = classify_customer_shop_intent(
            "Can you deliver to my location",
            catalog=catalog,
            current_intent="create_order",
        )
        self.assertEqual(intent, "business_conversation")
        self.assertNotIn("item_name", slots)
        self.assertNotIn("product_name", slots)

    def test_location_follow_up_does_not_become_the_item(self):
        catalog = [_item("Mango Juice", "mj"), _item("Adenta Bread", "ab")]
        intent, slots, _ = classify_customer_shop_intent(
            "Im at adenta",
            catalog=catalog,
            current_intent="create_order",
        )
        self.assertEqual(intent, "create_order")
        self.assertEqual(slots.get("customer_location"), "adenta")
        self.assertNotIn("item_name", slots)
        self.assertNotIn("product_name", slots)

    def test_location_outside_an_order_is_not_a_catalog_lookup(self):
        catalog = [_item("Adenta Bread", "ab")]
        intent, slots, _ = classify_customer_shop_intent(
            "Im at adenta",
            catalog=catalog,
        )
        self.assertEqual(intent, "business_conversation")
        self.assertEqual(slots, {})

    def test_unclear_sentence_is_not_stored_as_the_product(self):
        from core.nlu.service.customer_shop import scrub_non_product_slots

        slots = scrub_non_product_slots(
            {"item_name": "Im at adenta", "quantity": "1"},
            "Im at adenta",
        )
        self.assertNotIn("item_name", slots)
        self.assertEqual(slots.get("customer_location"), "adenta")


class GiftRecipientIsNotAProductTests(unittest.TestCase):
    def _gift_catalog(self):
        return [
            CatalogItem(product_id="1", name="Valentine's Box", price="100", stock=4, category="Valentine's"),
            CatalogItem(product_id="2", name="Everyday Box", price="80", stock=3, category="Everyday"),
            CatalogItem(product_id="3", name="His Box", price="90", stock=2, category="For him"),
        ]

    def test_boyfriend_is_not_a_product_subject(self):
        from core.nlu.service.customer_shop import extract_named_relation

        self.assertFalse(is_clear_product_subject("My boyfriend"))
        self.assertFalse(is_clear_product_subject("I'm shopping for my boyfriend"))
        self.assertEqual(extract_named_relation("My boyfriend"), "boyfriend")
        self.assertEqual(extract_named_relation("I'm shopping for my boyfriend"), "boyfriend")
        self.assertTrue(is_clear_product_subject("mango juice"))

    def test_recipient_reply_does_not_search_the_sentence(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        catalog = self._gift_catalog()
        for text in ("My boyfriend", "I'm shopping for my boyfriend", "for my boyfriend"):
            plan = plan_catalog_lookup(text, catalog)
            self.assertEqual(plan.action, "category", text)
            self.assertEqual(plan.category, "For him")
            self.assertNotIn("boyfriend", plan.query.lower())
            self.assertNotIn(text.lower(), (plan.reply or "").lower())

    def test_recipient_without_audience_category_asks_instead_of_refusing(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        catalog = [
            CatalogItem(product_id="1", name="Ace", price="100", stock=2, category="Heels"),
        ]
        plan = plan_catalog_lookup("My boyfriend", catalog)
        self.assertEqual(plan.action, "followup")
        self.assertIn("boyfriend", plan.reply.lower())
        self.assertNotIn("don't have", plan.reply.lower())
        self.assertNotIn("my boyfriend", plan.reply.lower())

    def test_named_missing_item_is_refused_by_its_name(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        plan = plan_catalog_lookup("do you have laptops", self._gift_catalog())
        self.assertEqual(plan.action, "browse")
        self.assertEqual(plan.query, "")

    def test_occasion_uses_the_matching_category(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        plan = plan_catalog_lookup("Valentine", self._gift_catalog())
        self.assertEqual(plan.action, "category")
        self.assertEqual(plan.category, "Valentine's")

    def test_item_for_a_person_searches_the_item_only(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        plan = plan_catalog_lookup("shoes for my boyfriend", [
            CatalogItem(product_id="1", name="Court Shoe", price="50", stock=2, category="Shoes"),
        ])
        self.assertEqual(plan.action, "category")
        self.assertEqual(plan.category, "Shoes")
        self.assertNotEqual(plan.query.lower() if plan.query else "", "shoes for my boyfriend")

    def test_budget_is_not_a_product(self):
        from core.nlu.service.customer_shop import is_budget_only_message, plan_catalog_lookup

        self.assertTrue(is_budget_only_message("under 200 cedis"))
        plan = plan_catalog_lookup("under 200 cedis", self._gift_catalog())
        self.assertEqual(plan.action, "followup")
        self.assertNotIn("don't have", plan.reply.lower())

    def test_what_else_browses_the_catalogue_instead_of_searching_else(self):
        from core.nlu.service.customer_shop import (
            content_words,
            plan_catalog_lookup,
            unavailable_subject_reply,
        )

        self.assertEqual(content_words("what else do you have"), [])
        self.assertFalse(is_clear_product_subject("else"))
        plan = plan_catalog_lookup(
            "what else do you have",
            self._gift_catalog(),
            slot_category="Ladies",
        )
        self.assertEqual(plan.action, "browse")
        self.assertEqual(plan.query, "")
        self.assertIn("what else", plan.heading.lower())
        refused = unavailable_subject_reply("else", self._gift_catalog())
        self.assertNotIn("else", refused.lower())
        self.assertNotIn("don't have", refused.lower())

    def test_suggest_some_for_me_browses_instead_of_quoting_the_sentence(self):
        from core.nlu.service.customer_shop import (
            looks_like_open_suggestion,
            plan_catalog_lookup,
            unavailable_subject_reply,
        )

        self.assertTrue(looks_like_open_suggestion("Suggest some for me"))
        self.assertFalse(is_clear_product_subject("Suggest some for me"))
        plan = plan_catalog_lookup("Suggest some for me", self._gift_catalog())
        self.assertEqual(plan.action, "browse")
        self.assertEqual(plan.query, "")
        refused = unavailable_subject_reply("Suggest some for me", self._gift_catalog())
        self.assertNotIn("suggest some for me", refused.lower())
        self.assertNotIn("don't have", refused.lower())

    def test_suggest_a_named_item_still_searches_that_item(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        plan = plan_catalog_lookup("suggest a laptop", self._gift_catalog())
        self.assertEqual(plan.action, "browse")
        self.assertEqual(plan.query, "")
        giving = plan_catalog_lookup("I was thinking of giving her something", self._gift_catalog())
        self.assertEqual(giving.action, "browse")
        self.assertNotIn("giving", (giving.query or "").lower())

    def test_gift_for_girlfriend_uses_her_category(self):
        from core.nlu.service.customer_shop import plan_catalog_lookup

        catalog = self._gift_catalog() + [
            CatalogItem(product_id="4", name="Her Box", price="90", stock=2, category="For her"),
        ]
        plan = plan_catalog_lookup("I want a gift for my girlfriend", catalog)
        self.assertEqual(plan.action, "category")
        self.assertEqual(plan.category, "For her")

    def test_classifier_does_not_treat_the_recipient_as_a_product(self):
        intent, slots, _ = classify_customer_shop_intent(
            "My boyfriend",
            catalog=self._gift_catalog(),
        )
        self.assertEqual(intent, "business_conversation")
        self.assertNotIn("product_name", slots)
        self.assertNotIn("item_name", slots)


if __name__ == "__main__":
    unittest.main()
