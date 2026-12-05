import os
import sys
import unittest
import asyncio

# Set up paths
os.environ["SEARCH_MIN_RELEVANCE_SCORE"] = "0.40"
os.environ["SEARCH_EVIDENCE_MIN_SCORE"] = "0.40"

from app.services.dialog_state_tracker import DialogStateTracker, INTENT_SHOPPING_PRODUCT, INTENT_PERSONAL_RECALL, INTENT_CAFE_RESTAURANT, INTENT_USER_CORRECTION
from app.services.evidence_checker import validate_candidates, passes_concept_filter, analyze_memory_sentiment
from app.services.query_rewriter import QueryRewriter


class TestMindSeekUniversalPipeline(unittest.TestCase):
    def test_topic_switching_isolation(self):
        """
        User flow:
        Turn 1: "I want a college bag."
        Turn 2: "Suggest lipstick."
        Turn 3: "Suggest games."
        Each query must isolate its own intended subject with zero stale context contamination.
        """
        # Turn 1: Bag
        t1 = DialogStateTracker.evaluate(
            message="I want a college bag.",
            current_slots={},
            clarification_count=0,
        )
        self.assertEqual(t1.intent, INTENT_SHOPPING_PRODUCT)
        self.assertEqual(t1.updated_slots.get("target_concept"), "bag")
        self.assertEqual(t1.updated_slots.get("product_category"), "college")

        # Turn 2: Lipstick
        t2 = DialogStateTracker.evaluate(
            message="Suggest lipstick.",
            current_slots=t1.updated_slots,
            clarification_count=t1.clarification_count,
        )
        self.assertEqual(t2.intent, INTENT_SHOPPING_PRODUCT)
        self.assertEqual(t2.updated_slots.get("target_concept"), "lipstick")
        # Critical: old "college" category and "bag" concept must be PURGED!
        self.assertNotIn("product_category", t2.updated_slots)
        rewritten_lipstick = QueryRewriter.rewrite(
            user_message="Suggest lipstick.",
            slots=t2.updated_slots,
            intent=t2.intent,
        )
        self.assertNotIn("bag", rewritten_lipstick.lower())
        self.assertIn("lipstick", rewritten_lipstick.lower())

        # Turn 3: Games
        t3 = DialogStateTracker.evaluate(
            message="Suggest games.",
            current_slots=t2.updated_slots,
            clarification_count=t2.clarification_count,
        )
        self.assertEqual(t3.intent, INTENT_SHOPPING_PRODUCT)
        self.assertEqual(t3.updated_slots.get("target_concept"), "game")
        # Critical: old lipstick slots must be PURGED!
        rewritten_games = QueryRewriter.rewrite(
            user_message="Suggest games.",
            slots=t3.updated_slots,
            intent=t3.intent,
        )
        self.assertNotIn("bag", rewritten_games.lower())
        self.assertNotIn("lipstick", rewritten_games.lower())
        self.assertIn("game", rewritten_games.lower())

    def test_personal_recall_zero_clarification(self):
        """
        Queries like "What did I say about RDR2?" and "What lipstick did I mention?"
        must execute direct memory search immediately with zero clarification turns.
        """
        rdr2 = DialogStateTracker.evaluate(
            message="What did I say about RDR2?",
            current_slots={},
            clarification_count=0,
        )
        self.assertEqual(rdr2.action, "EXECUTE_SEARCH")
        self.assertEqual(rdr2.clarification_count, 0)
        self.assertEqual(rdr2.intent, INTENT_PERSONAL_RECALL)

        lipstick = DialogStateTracker.evaluate(
            message="What lipstick did I mention?",
            current_slots={},
            clarification_count=0,
        )
        self.assertEqual(lipstick.action, "EXECUTE_SEARCH")
        self.assertEqual(lipstick.clarification_count, 0)
        self.assertEqual(lipstick.intent, INTENT_PERSONAL_RECALL)

    def test_conditional_clarification(self):
        """
        Broad queries (e.g. 'Suggest games', 'Suggest bags', 'Hungry') ask 1 domain-appropriate question.
        Specific queries (e.g. 'College bags under 2000', 'MAC Mehr lipstick') search directly.
        """
        # Broad game
        g_broad = DialogStateTracker.evaluate(message="Suggest games.", current_slots={})
        self.assertEqual(g_broad.action, "NEED_CLARIFICATION")
        self.assertTrue(any("Steam" in opt or "Console" in opt for opt in g_broad.suggested_options))

        # Specific game
        g_spec = DialogStateTracker.evaluate(message="PC story games on Steam", current_slots={})
        self.assertEqual(g_spec.action, "EXECUTE_SEARCH")

        # Broad lipstick
        l_broad = DialogStateTracker.evaluate(message="Suggest lipstick.", current_slots={})
        self.assertEqual(l_broad.action, "NEED_CLARIFICATION")
        self.assertTrue(any("Matte" in opt or "Red" in opt for opt in l_broad.suggested_options))

        # Specific lipstick
        l_spec = DialogStateTracker.evaluate(message="MAC matte lipstick", current_slots={})
        self.assertEqual(l_spec.action, "EXECUTE_SEARCH")

    def test_distractor_evidence_rejection(self):
        """
        Activa accident memory must NEVER be accepted as evidence for game, lipstick, bag, or shoe queries.
        """
        activa_memory = {
            "memory_id": "M_cd491eacae",
            "content": {
                "summary": "Minor Activa accident on Rajpur road yesterday evening. Scratched the bumper and right mirror. Visited the service center to get an estimate for repairs.",
                "clean_text": "Minor Activa accident on Rajpur road yesterday evening. Scratched the bumper and right mirror. Visited the service center to get an estimate for repairs.",
            },
            "system": {"location": "Dehradun"}
        }

        # Rejected for game
        self.assertFalse(passes_concept_filter(activa_memory, "game"))
        # Rejected for lipstick
        self.assertFalse(passes_concept_filter(activa_memory, "lipstick"))
        # Rejected for bag
        self.assertFalse(passes_concept_filter(activa_memory, "bag"))
        # Rejected for shoe
        self.assertFalse(passes_concept_filter(activa_memory, "shoe"))

        # Passed for accident
        self.assertTrue(passes_concept_filter(activa_memory, "accident"))

    def test_sentiment_analysis_hrx_bag(self):
        """
        HRX bag memory must be classified as NEGATIVE sentiment and never recommended positively.
        """
        hrx_text = "HRX college bag was one of my worst purchases. The strap tore within two weeks."
        sentiment = analyze_memory_sentiment(hrx_text)
        self.assertEqual(sentiment["sentiment"], "NEGATIVE")
        self.assertTrue(sentiment["is_negative"])


if __name__ == "__main__":
    unittest.main()
