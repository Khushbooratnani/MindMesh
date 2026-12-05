"""
Test Suite for MindSeek Phase 3: Intelligent Conversation, Sentiment & Context Fix.
Covers:
  1. Topic Switching (Cafe -> Bags -> Food -> Cafe).
  2. User Corrections ("I never said Dehradun", "Not cafes, I meant bags", "Forget previous location").
  3. Domain Intent Understanding (Shopping/Bags, Hungry/Food, Personal Recall, Tech).
  4. Dynamic Context-Aware Clarification (Bags kinds, Hungry eat now vs recall, 0 turns for specific queries).
  5. Concept Filter (Gate 3b: Bags exclude shoes/sneakers and voice notes).
  6. Sentiment-Aware Memory Interpretation (Negative HRX bag warning, Mixed cafe review, Positive recommendations).
  7. Supporting Memory Relevance & Evidence Gate.
  8. Query Rewriter Domain Isolation (No venue/city leakage into shopping queries).
"""
import pytest
from app.services.dialog_state_tracker import (
    DialogStateTracker,
    INTENT_SEARCH_NOW,
    INTENT_USER_CORRECTION,
    INTENT_SHOPPING_PRODUCT,
    INTENT_PERSONAL_RECALL,
    INTENT_TEMPORAL_RECALL,
    INTENT_TECHNICAL_WORK,
    INTENT_PEOPLE_CONVERSATION,
    INTENT_PLACES_TRAVEL,
    INTENT_CAFE_RESTAURANT,
    INTENT_FOOD_DINING,
    INTENT_GENERAL_SEARCH,
)
from app.services.evidence_checker import (
    passes_concept_filter,
    analyze_memory_sentiment,
    validate_candidates,
    extract_explicit_city,
)
from app.services.query_rewriter import QueryRewriter


# ==============================================================================
# SECTION 1: TOPIC CONTAMINATION & TOPIC SWITCHING (Cafe -> Bags -> Food)
# ==============================================================================

def test_cafe_to_bags_topic_switching_clears_venue_slots():
    """
    Confirmed Bug Fix:
    User discusses cafes in Dehradun (slots: location_city=Dehradun, entity_type=cafe, vibe=peaceful).
    User then asks: "I want suggestions for bags."
    Expected:
      - Intent recognized as SHOPPING_PRODUCT.
      - Dehradun and cafe slots are completely purged.
      - Bag-specific clarification asked without cafe/city contamination.
    """
    previous_slots = {
        "location_city": "Dehradun",
        "entity_type": "cafe",
        "vibe": "peaceful",
        "preference_focus": "ambience",
        "_active_intent": INTENT_CAFE_RESTAURANT,
    }

    turn = DialogStateTracker.evaluate(
        message="I want suggestions for bags.",
        current_slots=previous_slots,
        clarification_count=1,
    )

    assert turn.intent == INTENT_SHOPPING_PRODUCT
    assert "location_city" not in turn.updated_slots, "Dehradun must be cleared when switching to bags"
    assert "entity_type" not in turn.updated_slots, "Cafe must be cleared when switching to bags"
    assert "vibe" not in turn.updated_slots
    assert turn.updated_slots.get("target_concept") == "bag"
    assert turn.action == "NEED_CLARIFICATION"
    assert "kind of bag" in turn.clarification_question.lower()
    assert any("college" in opt.lower() for opt in turn.suggested_options)


def test_bags_to_food_topic_switching_clears_bag_slots():
    """
    Topic switch from Bags (slots: target_concept=bag, product_category=college, budget=2000)
    to Food: "Hungry."
    Expected:
      - Intent recognized as FOOD_DINING.
      - Bag slots purged.
      - Clarification asks: "Are you looking for something to eat now, or trying to remember a place you liked?"
    """
    previous_slots = {
        "target_concept": "bag",
        "product_category": "college",
        "budget": "2000",
        "_active_intent": INTENT_SHOPPING_PRODUCT,
    }

    turn = DialogStateTracker.evaluate(
        message="Hungry.",
        current_slots=previous_slots,
        clarification_count=2,
    )

    assert turn.intent == INTENT_FOOD_DINING
    assert "target_concept" not in turn.updated_slots
    assert "product_category" not in turn.updated_slots
    assert turn.action == "NEED_CLARIFICATION"
    assert "eat now" in turn.clarification_question.lower() or "remember a place" in turn.clarification_question.lower()
    assert any("eat now" in opt.lower() for opt in turn.suggested_options)


# ==============================================================================
# SECTION 2: NATURAL USER CORRECTIONS
# ==============================================================================

def test_user_correction_i_never_said_dehradun():
    """
    User: "I never said Dehradun."
    Expected:
      - location_city removed from active slots.
      - Prior intent preserved.
    """
    slots = {
        "location_city": "Dehradun",
        "entity_type": "cafe",
        "_active_intent": INTENT_CAFE_RESTAURANT,
    }

    turn = DialogStateTracker.evaluate(
        message="I never said Dehradun.",
        current_slots=slots,
        clarification_count=1,
    )

    assert "location_city" not in turn.updated_slots
    assert turn.action == "NEED_CLARIFICATION"
    assert "city" in turn.clarification_question.lower() or "area" in turn.clarification_question.lower()


def test_user_correction_not_cafes_i_meant_bags():
    """
    User: "Not cafes, I meant bags."
    Expected:
      - Old cafe/location slots purged.
      - Switched to SHOPPING_PRODUCT with target_concept='bag'.
      - Asks bag-specific clarification.
    """
    slots = {
        "location_city": "Dehradun",
        "entity_type": "cafe",
        "vibe": "peaceful",
        "_active_intent": INTENT_CAFE_RESTAURANT,
    }

    turn = DialogStateTracker.evaluate(
        message="Not cafes, I meant bags.",
        current_slots=slots,
        clarification_count=2,
    )

    assert turn.intent == INTENT_SHOPPING_PRODUCT
    assert "location_city" not in turn.updated_slots
    assert "entity_type" not in turn.updated_slots
    assert turn.updated_slots.get("target_concept") == "bag"
    assert "kind of bag" in turn.clarification_question.lower()


def test_user_correction_forget_previous_location():
    """
    User: "Forget the previous location."
    Expected:
      - location_city removed.
    """
    slots = {
        "location_city": "Goa",
        "entity_type": "cafe",
        "_active_intent": INTENT_CAFE_RESTAURANT,
    }

    turn = DialogStateTracker.evaluate(
        message="Forget the previous location.",
        current_slots=slots,
        clarification_count=1,
    )

    assert "location_city" not in turn.updated_slots


# ==============================================================================
# SECTION 3: DYNAMIC CLARIFICATION RULES (Bags & Food)
# ==============================================================================

def test_fully_specified_college_bag_query_zero_clarification():
    """
    User: "College bags under ₹2,000"
    Expected:
      - Intent: SHOPPING_PRODUCT.
      - Slots: target_concept='bag', product_category='college', budget='2000'.
      - Action: EXECUTE_SEARCH immediately (0 clarifications)!
    """
    turn = DialogStateTracker.evaluate(
        message="College bags under ₹2,000",
        current_slots={},
        clarification_count=0,
    )

    assert turn.intent == INTENT_SHOPPING_PRODUCT
    assert turn.updated_slots.get("target_concept") == "bag"
    assert turn.updated_slots.get("product_category") == "college"
    assert turn.updated_slots.get("budget") == "2000"
    assert turn.action == "EXECUTE_SEARCH"
    assert turn.clarification_count == 0


def test_bag_clarification_step_by_step():
    """
    Step 1: "Suggest some bags." -> asks bag kind (college, travel, office, everyday).
    Step 2: "College." -> category recorded, can ask budget or search.
    """
    t1 = DialogStateTracker.evaluate(
        message="Suggest some bags.",
        current_slots={},
        clarification_count=0,
    )
    assert t1.action == "NEED_CLARIFICATION"
    assert "kind of bag" in t1.clarification_question.lower()

    t2 = DialogStateTracker.evaluate(
        message="College.",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=[{"role": "assistant", "content": t1.clarification_question}],
    )
    assert t2.updated_slots.get("product_category") == "college"
    assert t2.action in ("NEED_CLARIFICATION", "EXECUTE_SEARCH")


# ==============================================================================
# SECTION 4: CONCEPT FILTERING (Excluding Shoes & Irrelevant Items from Bags)
# ==============================================================================

def test_concept_filter_accepts_bags_and_backpacks():
    """passes_concept_filter must accept items containing bag aliases."""
    bag_memory = {
        "content": {"summary": "I bought a college backpack from Wildcraft for daily use."},
    }
    assert passes_concept_filter(bag_memory, "bag") is True


def test_concept_filter_rejects_shoes_for_bag_query():
    """passes_concept_filter must reject shoe memories when required concept is 'bag'."""
    shoe_memory = {
        "content": {"summary": "Bought Puma Caven 2.0 sneakers and Nike running shoes at the mall."},
    }
    assert passes_concept_filter(shoe_memory, "bag") is False


def test_validate_candidates_excludes_shoe_memory_for_bag_query():
    """
    Ensure Gate 3b in validate_candidates drops shoe memories even if vector similarity is high.
    """
    candidates = [
        {
            "memory_id": "M_SHOE_1",
            "similarity_score": 0.78,
            "memory_json": {
                "content": {"summary": "Bought white Puma sneakers on sale."},
            },
        },
        {
            "memory_id": "M_BAG_1",
            "similarity_score": 0.72,
            "memory_json": {
                "content": {"summary": "I bought an HRX college bag and it was one of my worst purchases."},
            },
        },
    ]

    validated = validate_candidates(
        candidates=candidates,
        required_concept="bag",
        min_similarity_score=0.50,
    )

    ids = [v["memory_id"] for v in validated]
    assert "M_SHOE_1" not in ids, "Shoe memory must be excluded from bag search"
    assert "M_BAG_1" in ids, "Bag memory must be preserved"


# ==============================================================================
# SECTION 5: SENTIMENT-AWARE MEMORY INTERPRETATION
# ==============================================================================

def test_negative_sentiment_analysis_hrx_bag():
    """
    Memory: 'I bought an HRX college bag and it was one of my worst purchases.'
    Expected: Marked as NEGATIVE, is_negative=True, is_positive=False.
    """
    text = "I bought an HRX college bag and it was one of my worst purchases."
    res = analyze_memory_sentiment(text)

    assert res["sentiment"] == "NEGATIVE"
    assert res["is_negative"] is True
    assert res["is_positive"] is False


def test_mixed_sentiment_analysis_cafe():
    """
    Memory: 'I loved the coffee, but the soup was disappointing.'
    Expected: Marked as MIXED, is_mixed=True.
    """
    text = "I loved the coffee, but the soup was disappointing."
    res = analyze_memory_sentiment(text)

    assert res["sentiment"] == "MIXED"
    assert res["is_mixed"] is True
    assert res["is_negative"] is True
    assert res["is_positive"] is True


def test_positive_sentiment_analysis_cafe():
    """
    Memory: 'Daia Cafe was amazing with great coffee and cute and cozy vibe.'
    Expected: Marked as POSITIVE.
    """
    text = "Daia Cafe was amazing with great coffee and cute and cozy vibe."
    res = analyze_memory_sentiment(text)

    assert res["sentiment"] == "POSITIVE"
    assert res["is_positive"] is True


# ==============================================================================
# SECTION 6: QUERY REWRITER DOMAIN ISOLATION
# ==============================================================================

def test_query_rewriter_does_not_leak_dehradun_or_cafe_into_bag_query():
    """
    Even if obsolete slots were present, a SHOPPING_PRODUCT rewrite
    must never contain venue or city phrases.
    """
    slots = {
        "target_concept": "bag",
        "product_category": "college",
        "budget": "2000",
        "location_city": "Dehradun",  # Obsolete slot
        "entity_type": "cafe",        # Obsolete slot
    }

    rewritten = QueryRewriter.rewrite(
        user_message="College bags under ₹2,000",
        slots=slots,
        intent=INTENT_SHOPPING_PRODUCT,
    )

    assert "dehradun" not in rewritten.lower(), "Dehradun must not leak into bag query"
    assert "cafe" not in rewritten.lower(), "Cafe must not leak into bag query"
    assert "college" in rewritten.lower()
    assert "bag" in rewritten.lower()
