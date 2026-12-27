"""Run only isolated, fresh-account conversation tests on an existing server."""

import os
import unittest

from test_twiggy import Integration
from evaluate import turn


class Conversation(Integration):
    @classmethod
    def setUpClass(cls):
        cls.base = os.environ["BASE_URL"]

    def test_semantic(self):
        c = self.client(city="Delhi", budget=3000)
        mode = c.get("/api/agent").raise_for_status().json()
        self.assertEqual(mode["mode"], "hybrid")
        result, calls = turn(c, "i am watching my waistline")
        self.assertEqual(result["inference"]["model"], mode["model"])
        self.assertIn("Healthy", result["intro"])
        self.assertTrue(result["options"])
        self.assertNotIn("add_to_cart", calls)
        self.assertFalse(c.get("/api/cart").json()["items"])
        print(
            "Model routing", mode["model"], result["total"], "matched items", flush=True
        )


if __name__ == "__main__":
    tests = [
        "delhi_followups",
        "followup_yes_is_not_purchase",
        "mumbai_restaurant_and_multiple",
        "multiple_rollback_and_guard",
        "shared_invite",
        "time_and_language",
        "chat",
        "large_order",
        "chat_restrictions",
        "restrictions_survive_empty_cart_and_swap",
        "chat_allergy_after_preview_and_reorder",
        "quantity_and_multiple_dishes",
        "natural_approval_and_cancel_it",
        "change_respects_budget_and_chat_diet",
        "semantic",
    ]
    suite = unittest.TestSuite(Conversation("test_" + name) for name in tests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
