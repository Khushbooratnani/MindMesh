"""
Unit tests for Generic Conversational RAG Intelligence:
- Domain-agnostic semantic query understanding
- Dynamic clarification without query-specific hardcoding
- Short contextual follow-up understanding
- Sentiment, negation, and avoidance handling
- Generic query rewriting across arbitrary unseen topics
- Non-spatial query preservation
"""
import pytest
from app.services.dialog_state_tracker import (
    DialogStateTracker,
    SemanticQueryAnalyzer,
    DSTResult,
    INTENT_SHOPPING_PRODUCT,
    INTENT_PERSONAL_RECALL,
    INTENT_GENERAL_SEARCH,
)
from app.services.query_rewriter import QueryRewriter


def test_generic_topic_extraction():
    """Verify generic topic extraction across diverse, unseen domains."""
    assert SemanticQueryAnalyzer.extract_generic_topic("Suggest me some bags") == "bag"
    assert SemanticQueryAnalyzer.extract_generic_topic("Suggest me a telescope") == "telescope"
    assert SemanticQueryAnalyzer.extract_generic_topic("Recommend a good keyboard") == "keyboard"
    assert SemanticQueryAnalyzer.extract_generic_topic("Looking for a camera") == "camera"
    assert SemanticQueryAnalyzer.extract_generic_topic("Where did I have coffee?") == "coffee"


def test_sentiment_and_avoidance_extraction():
    """Verify distinction between negative sentiment, avoidance, and uncertainty."""
    # Negative preference / avoidance
    res_avoid = SemanticQueryAnalyzer.extract_sentiment_and_polarity("I want a travel bag but avoid leather and no heavy material")
    assert res_avoid["has_negative_preference"] is True
    avoided = SemanticQueryAnalyzer.extract_negations_and_avoidance("I want a travel bag but avoid leather and no heavy material")
    assert "leather" in avoided or "heavy material" in avoided

    # Negative sentiment
    res_neg = SemanticQueryAnalyzer.extract_sentiment_and_polarity("That was the worst purchase, terrible quality and I regret buying it")
    assert res_neg["sentiment"] == "NEGATIVE"

    # Uncertainty
    res_unc = SemanticQueryAnalyzer.extract_sentiment_and_polarity("I'm not sure whether to get a backpack or a duffel bag")
    assert res_unc["sentiment"] == "UNCERTAIN" or res_unc["is_uncertain"] is True

    # Positive sentiment
    res_pos = SemanticQueryAnalyzer.extract_sentiment_and_polarity("I really loved the amazing coffee and great ambience")
    assert res_pos["sentiment"] == "POSITIVE"


def test_dynamic_clarification_and_followup():
    """Verify dynamic clarification on broad query and immediate execution on follow-up."""
    # 1. Broad query with concept -> asks dynamic clarification question
    t1 = DialogStateTracker.evaluate("Suggest me some bags.", current_slots={}, clarification_count=0)
    assert t1.action == "NEED_CLARIFICATION"
    assert "bag" in t1.clarification_question.lower()
    assert t1.clarification_count == 1

    # 2. Short follow-up "Travel." -> immediately executes search, no location question
    history_t1 = [
        {"role": "user", "content": "Suggest me some bags."},
        {"role": "assistant", "content": t1.clarification_question, "search_metadata": {"suggested_options": t1.suggested_options}}
    ]
    t2 = DialogStateTracker.evaluate(
        message="Travel.",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=history_t1,
    )
    assert t2.action == "EXECUTE_SEARCH"
    assert "location_city" not in t2.updated_slots
    assert t2.updated_slots.get("product_category") == "travel"

    # 3. Query rewriting combines category and topic
    rewritten = QueryRewriter.rewrite("Travel.", t2.updated_slots, t2.intent, history_t1)
    assert rewritten.lower() == "travel bags"


def test_unseen_domain_telescope():
    """Verify unseen domain (telescope) dynamically clarifies and executes search on follow-up."""
    t1 = DialogStateTracker.evaluate("Suggest me a telescope", current_slots={}, clarification_count=0)
    assert t1.action == "NEED_CLARIFICATION"
    assert "telescope" in t1.clarification_question.lower()

    history = [
        {"role": "user", "content": "Suggest me a telescope"},
        {"role": "assistant", "content": t1.clarification_question}
    ]
    t2 = DialogStateTracker.evaluate(
        message="Astrophotography under 50000",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=history,
    )
    assert t2.action == "EXECUTE_SEARCH"
    assert "location_city" not in t2.updated_slots

    rewritten = QueryRewriter.rewrite("Astrophotography under 50000", t2.updated_slots, t2.intent, history)
    assert "telescope" in rewritten.lower()


def test_non_spatial_preservation():
    """Verify non-spatial queries never pick up accidental cities."""
    # Words like "Hungry", "Travel", "College", "Pizza" should never become cities
    slots1 = DialogStateTracker.extract_slots("I am feeling hungry")
    assert "location_city" not in slots1

    slots2 = DialogStateTracker.extract_slots("I need a travel bag for college")
    assert "location_city" not in slots2

    # Explicit spatial preposition DOES extract city
    slots3 = DialogStateTracker.extract_slots("Find peaceful cafes in Dehradun")
    assert slots3.get("location_city") == "Dehradun"


def test_query_rewriting_with_negation():
    """Verify query rewriter incorporates excluded attributes cleanly."""
    slots = {
        "target_concept": "bag",
        "product_category": "travel",
        "avoided": ["leather"],
        "budget": "3000",
    }
    rewritten = QueryRewriter.rewrite("Travel.", slots, "SHOPPING_PRODUCT")
    assert "travel" in rewritten.lower()
    assert "bags" in rewritten.lower()
    assert "leather" in rewritten.lower()
    assert "excluding" in rewritten.lower() or "not" in rewritten.lower()
