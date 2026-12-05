"""
Test MindSeek Conversational Relevance & Intent Retention Suite for Backend CI/CD.
Verifies dialog state tracking, slot filling, intent retention, query rewriting,
and elimination of unnecessary/repeated follow-up questions.
"""
import pytest
from app.services.dialog_state_tracker import DialogStateTracker
from app.services.query_rewriter import QueryRewriter


def test_scenario_1_bag_recommendation_travel_bug():
    """Scenario 1: Bag Recommendation -> Travel (Core Bug Fix).
    User asks for bags -> assistant clarifies kind of bag -> user says Travel.
    MindSeek must retain SHOPPING_PRODUCT, extract travel category, execute search,
    rewrite query to 'travel bags', and NOT ask about cities or places.
    """
    t1 = DialogStateTracker.evaluate("Suggest me some bag.", current_slots={}, clarification_count=0)
    assert t1.action == "NEED_CLARIFICATION"
    assert "kind of bag" in t1.clarification_question.lower()
    assert "Travel" in t1.suggested_options
    assert "College" in t1.suggested_options

    history_t1 = [
        {"role": "user", "content": "Suggest me some bag."},
        {"role": "assistant", "content": t1.clarification_question, "search_metadata": {"suggested_options": t1.suggested_options}}
    ]

    t2 = DialogStateTracker.evaluate(
        message="Travel.",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=history_t1
    )
    assert t2.intent == "SHOPPING_PRODUCT"
    assert t2.updated_slots.get("product_category") == "travel"
    assert t2.updated_slots.get("target_concept") == "bag"
    assert "location_city" not in t2.updated_slots
    assert t2.action == "EXECUTE_SEARCH"

    rq_t2 = QueryRewriter.rewrite("Travel.", t2.updated_slots, t2.intent, history_t1)
    assert rq_t2.lower() == "travel bags"


def test_scenario_2_bag_recommendation_college():
    """Scenario 2: Bag Recommendation -> College."""
    t1 = DialogStateTracker.evaluate("Suggest me a bag", current_slots={}, clarification_count=0)
    history_t1 = [
        {"role": "user", "content": "Suggest me a bag"},
        {"role": "assistant", "content": t1.clarification_question, "search_metadata": {"suggested_options": t1.suggested_options}}
    ]
    t2 = DialogStateTracker.evaluate("College.", current_slots=t1.updated_slots, clarification_count=t1.clarification_count, turns_history=history_t1)
    assert t2.intent == "SHOPPING_PRODUCT"
    assert t2.updated_slots.get("product_category") == "college"
    assert t2.action == "EXECUTE_SEARCH"
    rq = QueryRewriter.rewrite("College.", t2.updated_slots, t2.intent, history_t1)
    assert rq.lower() == "college bags"


def test_scenario_3_bag_recommendation_office():
    """Scenario 3: Bag Recommendation -> Office."""
    t1 = DialogStateTracker.evaluate("Suggest me some bags", current_slots={}, clarification_count=0)
    history_t1 = [
        {"role": "user", "content": "Suggest me some bags"},
        {"role": "assistant", "content": t1.clarification_question, "search_metadata": {"suggested_options": t1.suggested_options}}
    ]
    t2 = DialogStateTracker.evaluate("Office.", current_slots=t1.updated_slots, clarification_count=t1.clarification_count, turns_history=history_t1)
    assert t2.intent == "SHOPPING_PRODUCT"
    assert t2.updated_slots.get("product_category") == "office"
    assert t2.action == "EXECUTE_SEARCH"
    rq = QueryRewriter.rewrite("Office.", t2.updated_slots, t2.intent, history_t1)
    assert rq.lower() == "office bags"


def test_scenario_4_venue_recommendation_cafes_no_location():
    """Scenario 4: Venue Recommendation (Cafes without location)."""
    c1 = DialogStateTracker.evaluate("Suggest some good cafes", current_slots={}, clarification_count=0)
    assert c1.action == "NEED_CLARIFICATION"
    assert "city" in c1.clarification_question.lower()
    assert "Goa" in c1.suggested_options

    history_c1 = [
        {"role": "user", "content": "Suggest some good cafes"},
        {"role": "assistant", "content": c1.clarification_question, "search_metadata": {"suggested_options": c1.suggested_options}}
    ]
    c2 = DialogStateTracker.evaluate("Goa", current_slots=c1.updated_slots, clarification_count=c1.clarification_count, turns_history=history_c1)
    assert c2.intent == "CAFE_RESTAURANT"
    assert c2.updated_slots.get("location_city") == "Goa"


def test_scenario_5_location_dependent_request():
    """Scenario 5: Location-Dependent Request (Cafes near me)."""
    # GPS available
    c_gps = DialogStateTracker.evaluate(
        message="Suggest some good cafes near me",
        current_slots={},
        clarification_count=0,
        client_latitude=15.49,
        client_longitude=73.82
    )
    assert "Which city" not in (c_gps.clarification_question or "")

    # GPS not available
    c_no_gps = DialogStateTracker.evaluate(
        message="Suggest some good cafes near me",
        current_slots={},
        clarification_count=0,
        client_latitude=None,
        client_longitude=None
    )
    assert c_no_gps.action == "NEED_CLARIFICATION"
    assert "city" in c_no_gps.clarification_question.lower()


def test_scenario_6_direct_question():
    """Scenario 6: Direct Question (Goa Memories)."""
    dq = DialogStateTracker.evaluate("What did I do in Goa?", current_slots={}, clarification_count=0)
    assert dq.action == "EXECUTE_SEARCH"
    assert dq.clarification_count == 0
    assert dq.clarification_question is None


def test_scenario_7_follow_up_retains_topic():
    """Scenario 7: Follow-up retains original topic & feature."""
    slots = {"target_concept": "bag", "product_category": "travel", "_active_intent": "SHOPPING_PRODUCT"}
    history = [
        {"role": "user", "content": "Suggest me some bags"},
        {"role": "assistant", "content": "What kind of bag are you looking for — college, travel, office or everyday use?"},
        {"role": "user", "content": "Travel."},
        {"role": "assistant", "content": "Here are the top travel bags found in your memories."}
    ]
    t3 = DialogStateTracker.evaluate(
        message="Do you have any with a laptop compartment?",
        current_slots=slots,
        clarification_count=1,
        turns_history=history
    )
    assert t3.intent == "SHOPPING_PRODUCT"
    assert t3.updated_slots.get("target_concept") == "bag"
    assert t3.updated_slots.get("product_category") == "travel"
    assert t3.updated_slots.get("feature") == "laptop compartment"

    rq = QueryRewriter.rewrite("Do you have any with a laptop compartment?", t3.updated_slots, t3.intent, history)
    assert "travel" in rq.lower()
    assert "bag" in rq.lower()
    assert "laptop compartment" in rq.lower()


def test_scenario_8_search_execution_once_sufficient_info():
    """Scenario 8: Complete initial query executes search immediately."""
    direct = DialogStateTracker.evaluate("Suggest travel bags under 2000", current_slots={}, clarification_count=0)
    assert direct.action == "EXECUTE_SEARCH"
    assert direct.updated_slots.get("target_concept") == "bag"
    assert direct.updated_slots.get("product_category") == "travel"
    assert direct.updated_slots.get("budget") == "2000"


def test_scenario_9_seamless_intent_switching():
    """Scenario 9: Seamless Intent Switching when user explicitly asks for a different domain."""
    slots = {"target_concept": "bag", "product_category": "travel", "_active_intent": "SHOPPING_PRODUCT"}
    switch = DialogStateTracker.evaluate(
        message="Actually, suggest some cafes in Goa",
        current_slots=slots,
        clarification_count=1
    )
    assert switch.intent == "CAFE_RESTAURANT"
    assert switch.updated_slots.get("location_city") == "Goa"
    assert "target_concept" not in switch.updated_slots
    assert "product_category" not in switch.updated_slots


def test_scenario_10_episodic_recall():
    """Scenario 10: Direct Episodic Recall."""
    er = DialogStateTracker.evaluate("Where did I have coffee recently?", current_slots={}, clarification_count=0)
    assert er.action == "EXECUTE_SEARCH"
    assert er.clarification_question is None
