"""
Test Suite for Intelligent Context-Aware Conversational MindSeek & Retrieval Accuracy.
Covers:
  - Scenarios 1 to 9 from Master Prompt.
  - Multi-turn dynamic clarification state machine (DST).
  - Domain-specific questioning (no cross-domain leakage).
  - Zero-clarification for already specific queries ("Suggest peaceful cafes in Dehradun").
  - False-city rejection ("Hungry", "Moon", "Pizza", "Manya" are NEVER cities).
  - Evidence validation calibration (0.50 floor, cross-city filtering, entity aliases).
  - Topic switching & slot isolation.
  - Anaphora / follow-up resolution.
"""
import pytest
from app.services.dialog_state_tracker import (
    DialogStateTracker,
    KNOWN_CITIES,
    INTENT_SEARCH_NOW,
    INTENT_PERSONAL_RECALL,
    INTENT_TEMPORAL_RECALL,
    INTENT_TECHNICAL_WORK,
    INTENT_PEOPLE_CONVERSATION,
    INTENT_PLACES_TRAVEL,
    INTENT_CAFE_RESTAURANT,
    INTENT_FOOD_DINING,
)
from app.services.evidence_checker import (
    extract_explicit_city,
    validate_candidates,
    passes_city_filter,
    passes_entity_filter,
    deduplicate_candidates,
)
from app.services.query_rewriter import QueryRewriter


# ==============================================================================
# SECTION 1: FALSE-CITY EXTRACTION FIX ("Hungry", "Moon", "Pizza", etc.)
# ==============================================================================

def test_single_words_not_mistaken_for_cities():
    """Verify that arbitrary single words are NEVER misclassified as cities."""
    # Scenario 6 & 7
    assert extract_explicit_city("Hungry") is None, "'Hungry' must not be classified as a city"
    assert extract_explicit_city("Moon") is None, "'Moon' must not be classified as a city"
    assert extract_explicit_city("hungry") is None
    assert extract_explicit_city("moon") is None
    assert extract_explicit_city("Pizza") is None
    assert extract_explicit_city("Manya") is None
    assert extract_explicit_city("Yesterday") is None
    assert extract_explicit_city("Coffee") is None
    assert extract_explicit_city("Architecture") is None


def test_recognized_canonical_cities_extracted():
    """Verify that canonical cities and known aliases ARE correctly extracted."""
    assert extract_explicit_city("Dehradun") == "Dehradun"
    assert extract_explicit_city("dehradun") == "Dehradun"
    assert extract_explicit_city("Goa") == "Goa"
    assert extract_explicit_city("goa") == "Goa"
    assert extract_explicit_city("Pune") == "Pune"
    assert extract_explicit_city("Delhi") == "Delhi"
    assert extract_explicit_city("panjim") == "Goa"
    assert extract_explicit_city("in Dehradun") == "Dehradun"
    assert extract_explicit_city("cafes in Goa") == "Goa"


# ==============================================================================
# SECTION 2: INTENT DETECTION & CLARIFICATION STATE MACHINE
# ==============================================================================

def test_scenario_2_fully_specified_cafe_query_zero_clarification():
    """
    Scenario 2: 'Suggest peaceful cafes in Dehradun.'
    Expected: Location, entity, and vibe are all present -> EXECUTE_SEARCH immediately.
    Clarification turns = 0.
    """
    query = "Suggest peaceful cafes in Dehradun."
    decision = DialogStateTracker.evaluate(
        message=query,
        current_slots={},
        clarification_count=0,
    )
    assert decision.action == "EXECUTE_SEARCH", f"Expected EXECUTE_SEARCH, got {decision.action}"
    assert decision.updated_slots.get("location_city") == "Dehradun"
    assert decision.updated_slots.get("vibe") == "peaceful"
    assert decision.clarification_count == 0


def test_scenario_1_ambiguous_cafe_multi_turn_clarification_flow():
    """
    Scenario 1:
      Turn 1: User says 'Suggest me some cafes.' -> Ask city.
      Turn 2: User says 'Dehradun.' -> Ask ambience/food/coffee.
      Turn 3: User says 'Good ambience.' -> Ask peaceful/outdoor/lively vibe.
      Turn 4: User says 'Peaceful.' -> All context filled -> EXECUTE_SEARCH!
    """
    # Turn 1: "Suggest me some cafes."
    t1 = DialogStateTracker.evaluate(
        message="Suggest me some cafes.",
        current_slots={},
        clarification_count=0,
    )
    assert t1.action == "NEED_CLARIFICATION"
    assert "city" in t1.clarification_question.lower() or "area" in t1.clarification_question.lower()
    assert any("Dehradun" in opt for opt in t1.suggested_options)

    # Turn 2: User responds "Dehradun."
    t2 = DialogStateTracker.evaluate(
        message="Dehradun.",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=[{"role": "assistant", "content": t1.clarification_question}],
    )
    assert t2.action == "NEED_CLARIFICATION"
    assert "ambience" in t2.clarification_question.lower() or "food" in t2.clarification_question.lower()
    assert t2.updated_slots.get("location_city") == "Dehradun"

    # Turn 3: User responds "Good ambience."
    t3 = DialogStateTracker.evaluate(
        message="Good ambience.",
        current_slots=t2.updated_slots,
        clarification_count=t2.clarification_count,
        turns_history=[{"role": "assistant", "content": t2.clarification_question}],
    )
    assert t3.action == "NEED_CLARIFICATION"
    assert "vibe" in t3.clarification_question.lower() or "peaceful" in t3.clarification_question.lower()

    # Turn 4: User responds "Peaceful."
    t4 = DialogStateTracker.evaluate(
        message="Peaceful.",
        current_slots=t3.updated_slots,
        clarification_count=t3.clarification_count,
        turns_history=[{"role": "assistant", "content": t3.clarification_question}],
    )
    assert t4.action == "EXECUTE_SEARCH"
    assert t4.updated_slots.get("vibe") == "peaceful"
    assert t4.updated_slots.get("location_city") == "Dehradun"


def test_scenario_3_people_memory_direct_search():
    """
    Scenario 3: 'What did I discuss with Manya?'
    Expected: Direct search over personal memories. Zero clarification questions.
    """
    query = "What did I discuss with Manya?"
    decision = DialogStateTracker.evaluate(
        message=query,
        current_slots={},
        clarification_count=0,
    )
    assert decision.action == "EXECUTE_SEARCH"
    assert decision.intent in (INTENT_PEOPLE_CONVERSATION, INTENT_PERSONAL_RECALL)
    assert decision.clarification_question is None


def test_scenario_4_places_to_visit_no_food_cross_domain_leakage():
    """
    Scenario 4: 'Suggest places to visit.'
    Expected: Ask for city; if city given, optionally ask travel activity (nature, sightseeing, adventure).
    CRITICAL: NEVER ask about cuisines, food or dining!
    """
    # Turn 1: "Suggest places to visit."
    t1 = DialogStateTracker.evaluate(
        message="Suggest places to visit.",
        current_slots={},
        clarification_count=0,
    )
    assert t1.action == "NEED_CLARIFICATION"
    assert "city" in t1.clarification_question.lower() or "area" in t1.clarification_question.lower()

    # Turn 2: User provides "Goa"
    t2 = DialogStateTracker.evaluate(
        message="Goa",
        current_slots=t1.updated_slots,
        clarification_count=t1.clarification_count,
        turns_history=[{"role": "assistant", "content": t1.clarification_question}],
    )
    # Check that any follow-up is travel-related, NEVER food/cuisine
    if t2.action == "NEED_CLARIFICATION":
        assert "food" not in t2.clarification_question.lower()
        assert "cuisine" not in t2.clarification_question.lower()
        assert "veg" not in t2.clarification_question.lower()
        assert any(w in t2.clarification_question.lower() for w in ["nature", "sightseeing", "adventure", "relaxation"])


def test_scenario_5_temporal_recall_direct_search():
    """
    Scenario 5: 'What did I do yesterday?'
    Expected: Resolve temporal intent and search memories directly. Zero clarification questions.
    """
    query = "What did I do yesterday?"
    decision = DialogStateTracker.evaluate(
        message=query,
        current_slots={},
        clarification_count=0,
    )
    assert decision.action == "EXECUTE_SEARCH"
    assert decision.intent == INTENT_TEMPORAL_RECALL
    assert decision.clarification_question is None


def test_technical_memories_direct_search():
    """
    Technical query: 'What did we decide about the backend architecture?'
    Expected: Direct search, zero questions about food, places or preferences.
    """
    query = "What did we decide about the backend architecture?"
    decision = DialogStateTracker.evaluate(
        message=query,
        current_slots={},
        clarification_count=0,
    )
    assert decision.action == "EXECUTE_SEARCH"
    assert decision.intent == INTENT_TECHNICAL_WORK
    assert decision.clarification_question is None


def test_explicit_search_now_terminates_clarification():
    """Verify that saying 'Search now' immediately executes search using available slots."""
    decision = DialogStateTracker.evaluate(
        message="Search now",
        current_slots={"location_city": "Dehradun", "entity_type": "cafe"},
        clarification_count=1,
    )
    assert decision.action == "EXECUTE_SEARCH"


def test_topic_switching_clears_stale_venue_slots():
    """
    User was searching for cafes in Dehradun, then suddenly asks:
    'What did we decide about the backend architecture?'
    The old venue slots (city, cafe) must NOT contaminate the new technical search!
    """
    old_slots = {"location_city": "Dehradun", "entity_type": "cafe", "_active_intent": "CAFE_RESTAURANT"}
    decision = DialogStateTracker.evaluate(
        message="What did we decide about the backend architecture?",
        current_slots=old_slots,
        clarification_count=1,
    )
    assert decision.action == "EXECUTE_SEARCH"
    assert decision.intent == INTENT_TECHNICAL_WORK
    assert "location_city" not in decision.updated_slots
    assert "entity_type" not in decision.updated_slots


# ==============================================================================
# SECTION 3: QUERY REWRITER
# ==============================================================================

def test_query_rewriter_cafe_synthesis():
    slots = {"location_city": "Dehradun", "entity_type": "cafe", "vibe": "peaceful"}
    rewritten = QueryRewriter.rewrite(
        user_message="Peaceful.",
        slots=slots,
        intent="CAFE_RESTAURANT",
    )
    assert "peaceful" in rewritten.lower()
    assert "cafes" in rewritten.lower()
    assert "dehradun" in rewritten.lower()


def test_query_rewriter_preserves_technical_recall():
    q = "What did we decide about the backend architecture?"
    rewritten = QueryRewriter.rewrite(
        user_message=q,
        slots={},
        intent="TECHNICAL_WORK",
    )
    assert rewritten == q


def test_query_rewriter_anaphora_resolution():
    history = [
        {"role": "user", "content": "Tell me about Cafe De Piccolo"},
        {"role": "assistant", "content": "Cafe De Piccolo is a cozy Italian cafe on Rajpur Road."},
    ]
    rewritten = QueryRewriter.rewrite(
        user_message="What about the other one?",
        slots={},
        intent="PERSONAL_RECALL",
        recent_turns=history,
    )
    assert "What about the other one?" in rewritten
    assert "context:" in rewritten


# ==============================================================================
# SECTION 4: EVIDENCE CHECKER & CALIBRATED SCORE GATE (0.50)
# ==============================================================================

def test_evidence_gate_calibrated_threshold():
    """
    Verify candidates with score >= 0.50 pass Gate 1,
    while low scores (< 0.50) are dropped.
    """
    candidates = [
        {"memory_id": "mem-1", "score": 0.55, "memory_json": {"content": {"clean_text": "Had great coffee at Ama Cafe in Dehradun"}}},
        {"memory_id": "mem-2", "score": 0.42, "memory_json": {"content": {"clean_text": "Random note about sunshine"}}},
    ]
    accepted = validate_candidates(candidates, min_similarity_score=0.50)
    assert len(accepted) == 1
    assert accepted[0]["memory_id"] == "mem-1"


def test_evidence_gate_strict_cross_city_rejection():
    """
    Verify the 'Pune Cafe' bug is strictly prevented:
    A candidate mentioning Pune is rejected when Dehradun is requested.
    """
    candidates = [
        {"memory_id": "mem-dehradun", "score": 0.54, "memory_json": {"content": {"clean_text": "Lovely evening at First Gear Cafe in Dehradun on Mussoorie road"}}},
        {"memory_id": "mem-pune", "score": 0.58, "memory_json": {"content": {"clean_text": "Great cold brew at Blue Tokai in Koregaon Park, Pune"}}},
    ]
    accepted = validate_candidates(
        candidates,
        required_city="Dehradun",
        min_similarity_score=0.50,
    )
    assert len(accepted) == 1
    assert accepted[0]["memory_id"] == "mem-dehradun"


def test_evidence_gate_cafe_entity_alias_matching():
    """
    Verify cafe entity matches 'filter coffee', 'brew', 'espresso bar'.
    """
    candidates = [
        {"memory_id": "mem-coffee", "score": 0.55, "memory_json": {"content": {"clean_text": "Had morning filter coffee with Rohan in Panjim, Goa"}}},
        {"memory_id": "mem-temple", "score": 0.52, "memory_json": {"content": {"clean_text": "Visited the ancient temple in Old Goa"}}},
    ]
    accepted = validate_candidates(
        candidates,
        required_city="Goa",
        required_entity_type="cafe",
        min_similarity_score=0.50,
    )
    assert len(accepted) == 1
    assert accepted[0]["memory_id"] == "mem-coffee"


def test_evidence_gate_deduplication():
    candidates = [
        {"memory_id": "m1", "score": 0.52},
        {"memory_id": "m1", "score": 0.56},
        {"memory_id": "m2", "score": 0.54},
    ]
    deduped = deduplicate_candidates(candidates)
    assert len(deduped) == 2
    assert deduped[0]["score"] == 0.52 or deduped[0]["memory_id"] == "m1"
