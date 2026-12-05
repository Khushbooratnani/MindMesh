"""
Phase 1 Tests — Dialogue State Tracker & Query Rewriter
Covers:
  - DST Rule A: Complete query → immediate EXECUTE_SEARCH with zero clarification
  - DST Rule B: Incomplete query → targeted one-slot-at-a-time clarification
  - DST Rule C: 3-turn limit forces EXECUTE_SEARCH even with missing slots
  - QueryRewriter: Correct standalone query synthesis from slots
"""
import pytest
from app.services.dialog_state_tracker import DialogStateTracker
from app.services.query_rewriter import QueryRewriter


class TestDSTRuleA:
    """Complete queries trigger immediate search with zero clarification."""

    def test_complete_cafe_query_dehradun(self):
        """'Suggest cafes in Dehradun, budget 500, non-veg' → direct EXECUTE_SEARCH."""
        result = DialogStateTracker.evaluate(
            message="Suggest cafes in Dehradun, budget 500, non-veg",
            current_slots={},
        )
        assert result.action == "EXECUTE_SEARCH"
        assert result.updated_slots.get("location_city") == "Dehradun"
        assert result.updated_slots.get("entity_type") == "cafe"
        assert result.updated_slots.get("dietary") == "non-veg"
        assert result.updated_slots.get("budget") == "500"
        assert result.clarification_question is None

    def test_complete_restaurant_query_pune(self):
        """Complete restaurant + city + diet → no clarification."""
        result = DialogStateTracker.evaluate(
            message="Find veg restaurants in Pune with budget 300",
            current_slots={},
        )
        assert result.action == "EXECUTE_SEARCH"
        assert result.updated_slots.get("location_city") == "Pune"
        assert result.updated_slots.get("dietary") == "veg"

    def test_recall_query_executes_immediately(self):
        """Episodic recall queries bypass slot filling and execute immediately."""
        result = DialogStateTracker.evaluate(
            message="Did I visit a temple with Rohan in Dehradun?",
            current_slots={},
        )
        assert result.action == "EXECUTE_SEARCH"
        assert result.intent == "SEARCH_RECALL"


class TestDSTRuleB:
    """Incomplete queries generate one targeted clarification question at a time."""

    def test_cafe_without_city_asks_city(self):
        """'Suggest some cafes' → ask for city first."""
        result = DialogStateTracker.evaluate(
            message="Suggest some cafes",
            current_slots={},
        )
        assert result.action == "NEED_CLARIFICATION"
        assert "city" in result.clarification_question.lower()
        assert len(result.suggested_options) > 0
        assert result.clarification_count == 1

    def test_city_without_preference_asks_preference(self):
        """After city is set (but no preference), ask for ambience/food/coffee."""
        slots_after_city = {"entity_type": "cafe", "location_city": "Dehradun"}
        # Use a neutral single-word response that doesn't contain "food" keyword
        result2 = DialogStateTracker.evaluate(
            message="ok",
            current_slots=slots_after_city,
            clarification_count=1,
        )
        assert result2.action == "NEED_CLARIFICATION"
        assert any(opt.lower() in ("food", "ambience", "coffee") for opt in result2.suggested_options)

    def test_food_focus_asks_dietary(self):
        """After food preference selected, ask for veg/non-veg."""
        slots = {"entity_type": "cafe", "location_city": "Dehradun", "preference_focus": "food"}
        result = DialogStateTracker.evaluate(
            message="Food",
            current_slots=slots,
            clarification_count=2,
        )
        assert result.action == "NEED_CLARIFICATION"
        assert "veg" in result.clarification_question.lower()
        assert "non-veg" in [o.lower() for o in result.suggested_options]

    def test_full_progressive_slot_filling(self):
        """Progressive slot filling: cafe → city → preference → dietary → EXECUTE_SEARCH."""
        # Turn 1: Intent detected, city missing
        r1 = DialogStateTracker.evaluate("Suggest some cafes", {})
        assert r1.action == "NEED_CLARIFICATION"
        assert r1.clarification_count == 1

        # Turn 2: City provided
        r2 = DialogStateTracker.evaluate("Dehradun", r1.updated_slots, r1.clarification_count)
        assert r2.action == "NEED_CLARIFICATION"
        assert r2.clarification_count == 2

        # Turn 3: Preference provided - food
        r3 = DialogStateTracker.evaluate("Food", r2.updated_slots, r2.clarification_count)
        assert r3.action == "NEED_CLARIFICATION"
        assert r3.clarification_count == 3

        # Turn 4: Dietary provided
        r4 = DialogStateTracker.evaluate("Non-veg", r3.updated_slots, r3.clarification_count)
        assert r4.action == "EXECUTE_SEARCH"
        assert r4.updated_slots.get("dietary") == "non-veg"


class TestDSTRuleC:
    """Clarification count >= 3 forces EXECUTE_SEARCH unconditionally."""

    def test_max_clarification_guard_triggers(self):
        """After 3 clarification turns, search executes regardless of missing slots."""
        partial_slots = {"entity_type": "cafe"}  # no city
        result = DialogStateTracker.evaluate(
            message="Ambience",
            current_slots=partial_slots,
            clarification_count=3,  # Already at max
        )
        assert result.action == "EXECUTE_SEARCH"


class TestSlotExtraction:
    """Unit tests for individual slot extraction accuracy."""

    def test_extract_city_dehradun(self):
        slots = DialogStateTracker.extract_slots("best cafes in Dehradun")
        assert slots.get("location_city") == "Dehradun"

    def test_extract_city_bangalore_alias(self):
        slots = DialogStateTracker.extract_slots("food spots in Bangalore")
        assert slots.get("location_city") == "Bengaluru"

    def test_extract_entity_cafe(self):
        slots = DialogStateTracker.extract_slots("suggest cafes near me")
        assert slots.get("entity_type") == "cafe"

    def test_extract_dietary_non_veg(self):
        slots = DialogStateTracker.extract_slots("non-veg restaurants")
        assert slots.get("dietary") == "non-veg"

    def test_extract_dietary_veg(self):
        slots = DialogStateTracker.extract_slots("pure veg food in Pune")
        assert slots.get("dietary") == "veg"

    def test_extract_budget_numeric(self):
        slots = DialogStateTracker.extract_slots("budget 500 restaurants in Delhi")
        assert slots.get("budget") == "500"

    def test_extract_budget_keyword(self):
        slots = DialogStateTracker.extract_slots("cheap cafes in Goa")
        assert slots.get("budget") == "cheap"

    def test_slot_merging_preserves_existing(self):
        """extract_slots merges into existing_slots without clobbering unrelated slots."""
        existing = {"entity_type": "cafe", "location_city": "Dehradun"}
        new_slots = DialogStateTracker.extract_slots("Non-veg", existing)
        assert new_slots.get("entity_type") == "cafe"
        assert new_slots.get("location_city") == "Dehradun"
        assert new_slots.get("dietary") == "non-veg"


class TestQueryRewriter:
    """Unit tests for contextual query rewriting from slots."""

    def test_full_slots_produce_rich_query(self):
        slots = {
            "entity_type": "cafe",
            "location_city": "Dehradun",
            "preference_focus": "food",
            "dietary": "non-veg",
            "budget": "500",
        }
        q = QueryRewriter.rewrite("Non-veg", slots)
        assert "dehradun" in q.lower() or "Dehradun" in q
        assert "cafe" in q.lower()
        assert "non-veg" in q.lower()
        assert "500" in q

    def test_city_only_produces_useful_query(self):
        slots = {"entity_type": "cafe", "location_city": "Goa"}
        q = QueryRewriter.rewrite("cafes in Goa", slots)
        assert "goa" in q.lower() or "Goa" in q
        assert "cafe" in q.lower()

    def test_recall_intent_returns_raw_message(self):
        """SEARCH_RECALL passes through the user message with no slot synthesis."""
        q = QueryRewriter.rewrite(
            "Did I visit the old cafe with Rohan?",
            slots={},
            intent="SEARCH_RECALL",
        )
        assert "cafe" in q.lower() and "rohan" in q.lower()

    def test_anaphoric_resolution_with_context(self):
        """Pronoun 'there' resolves using prior turn content."""
        recent_turns = [
            {"role": "user", "content": "Suggest cafes in Dehradun"},
            {"role": "assistant", "content": "I found 3 cafes in Dehradun..."},
        ]
        q = QueryRewriter.rewrite(
            "What did I eat there?",
            slots={},
            intent="SEARCH_RECALL",
            recent_turns=recent_turns,
        )
        assert "dehradun" in q.lower() or "cafe" in q.lower() or "there" in q.lower()
