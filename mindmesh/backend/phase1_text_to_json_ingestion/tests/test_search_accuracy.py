"""
Phase 2 Tests — Search Accuracy & Evidence Validation Gate
Covers:
  - EvidenceChecker city hard filter (rejects cross-city candidates)
  - EvidenceChecker entity filter (rejects wrong category with low confidence)
  - EvidenceChecker score floor (rejects ambient noise < 0.68)
  - validate_candidates: integrated pipeline with all 3 gates
  - Zero-padding guarantee: no results returned when evidence fails
"""
import pytest
from app.services.evidence_checker import (
    passes_city_filter,
    passes_entity_filter,
    validate_candidates,
)


def _make_memory(summary: str, places: list = None, organizations: list = None) -> dict:
    """Build a minimal MemoryV1 payload for testing."""
    return {
        "content": {"summary": summary, "clean_text": summary},
        "entities": {
            "places": places or [],
            "organizations": organizations or [],
            "people": [],
        },
        "system": {"privacy": "ONLY_ME", "owner_id": "U_TEST"},
    }


class TestCityFilter:
    """Hard city filter: only memories mentioning the required city pass."""

    def test_correct_city_passes(self):
        mem = _make_memory("Had great coffee at a cafe in Dehradun on Rajpur Road")
        assert passes_city_filter(mem, "Dehradun") is True

    def test_wrong_city_rejected(self):
        """Pune cafe memory must NOT pass a Dehradun filter."""
        mem = _make_memory("Visited an amazing cafe in Koregaon Park, Pune")
        assert passes_city_filter(mem, "Dehradun") is False

    def test_city_alias_passes(self):
        """'Rajpur Road' is a Dehradun alias and should pass the Dehradun filter."""
        mem = _make_memory("Cozy coffee spot on Rajpur Road")
        assert passes_city_filter(mem, "Dehradun") is True

    def test_empty_city_filter_allows_all(self):
        """No required city = no filtering."""
        mem = _make_memory("Visited a restaurant somewhere nice")
        assert passes_city_filter(mem, "") is True

    def test_city_in_places_entities_passes(self):
        """City name in entities.places list passes."""
        mem = _make_memory("Great outing!", places=["Dehradun", "FRI campus"])
        assert passes_city_filter(mem, "Dehradun") is True

    def test_bangalore_alias_bengaluru(self):
        """'bangalore' alias maps to Bengaluru canonical city."""
        mem = _make_memory("Best filter coffee place in Indiranagar, Bangalore")
        assert passes_city_filter(mem, "Bengaluru") is True

    def test_mumbai_alias_bombay(self):
        """'bombay' alias maps to Mumbai."""
        mem = _make_memory("Rooftop bar in Bandra, Bombay")
        assert passes_city_filter(mem, "Mumbai") is True


class TestEntityFilter:
    """Entity type filter: wrong-category memories rejected at low confidence."""

    def test_cafe_memory_passes_cafe_filter(self):
        mem = _make_memory("Sat in a cozy coffee shop in Dehradun sipping espresso")
        assert passes_entity_filter(mem, "cafe", similarity_score=0.72) is True

    def test_temple_memory_rejected_for_cafe_query(self):
        """Temple memory should NOT pass a cafe entity filter at low score."""
        mem = _make_memory("Visited the Tapkeshwar Mahadev temple, a peaceful shrine")
        assert passes_entity_filter(mem, "cafe", similarity_score=0.70) is False

    def test_high_similarity_does_not_bypass_entity_mismatch(self):
        """Explicit entity mismatch (temple vs cafe) must be rejected even at high similarity."""
        mem = _make_memory("Tapkeshwar is a beautiful temple in Dehradun")
        # Section 7: A high similarity score must not automatically bypass an explicit entity mismatch
        assert passes_entity_filter(mem, "cafe", similarity_score=0.85) is False

    def test_empty_entity_filter_allows_all(self):
        mem = _make_memory("Random memory about something")
        assert passes_entity_filter(mem, "", similarity_score=0.70) is True


class TestValidateCandidates:
    """Integration tests for the full evidence validation pipeline."""

    def _cafe_in_dehradun(self, score: float) -> dict:
        return {
            "memory_id": "M_dehradun_cafe_01",
            "similarity_score": score,
            "score": score,
            "memory_json": _make_memory(
                "Cozy cafe on Clock Tower Road in Dehradun with amazing cold brew coffee",
                places=["Clock Tower Road", "Dehradun"],
            ),
        }

    def _cafe_in_pune(self, score: float) -> dict:
        return {
            "memory_id": "M_pune_cafe_01",
            "similarity_score": score,
            "score": score,
            "memory_json": _make_memory(
                "Great quiet cafe in Koregaon Park, Pune with good cold brew",
                places=["Koregaon Park", "Pune"],
            ),
        }

    def _temple_in_dehradun(self, score: float) -> dict:
        return {
            "memory_id": "M_dehradun_temple_01",
            "similarity_score": score,
            "score": score,
            "memory_json": _make_memory(
                "Visited Tapkeshwar Mahadev temple in Dehradun — very peaceful",
                places=["Tapkeshwar", "Dehradun"],
            ),
        }

    def _low_score_memory(self, score: float) -> dict:
        return {
            "memory_id": "M_noise_01",
            "similarity_score": score,
            "score": score,
            "memory_json": _make_memory("Went shopping at a mall", places=["Delhi"]),
        }

    def test_correct_city_and_entity_passes(self):
        """Dehradun cafe with sufficient score passes all gates."""
        candidates = [self._cafe_in_dehradun(0.82)]
        validated = validate_candidates(candidates, required_city="Dehradun", required_entity_type="cafe")
        assert len(validated) == 1
        assert validated[0]["memory_id"] == "M_dehradun_cafe_01"

    def test_wrong_city_cafe_rejected(self):
        """Pune cafe must be rejected when querying for Dehradun cafes."""
        candidates = [self._cafe_in_pune(0.81)]
        validated = validate_candidates(candidates, required_city="Dehradun", required_entity_type="cafe")
        assert len(validated) == 0, "Pune cafe must be rejected for Dehradun query"

    def test_cross_city_zero_padding_guarantee(self):
        """When ALL candidates are from wrong city, return empty list — do not pad results."""
        candidates = [
            self._cafe_in_pune(0.82),
            self._cafe_in_pune(0.79),
            self._cafe_in_pune(0.75),
        ]
        validated = validate_candidates(candidates, required_city="Dehradun")
        assert len(validated) == 0, "Must return empty list, never pad with wrong-city memories"

    def test_score_floor_removes_ambient_noise(self):
        """Candidates below 0.68 similarity threshold are dropped."""
        candidates = [self._low_score_memory(0.45)]  # Below floor
        validated = validate_candidates(candidates, required_city=None, min_similarity_score=0.68)
        assert len(validated) == 0

    def test_score_at_floor_passes(self):
        """Candidate exactly at threshold (0.68) passes."""
        candidates = [self._cafe_in_dehradun(0.68)]
        validated = validate_candidates(candidates, required_city="Dehradun", min_similarity_score=0.68)
        assert len(validated) == 1

    def test_mixed_valid_and_cross_city(self):
        """Mix of Dehradun and Pune cafes — only Dehradun passes."""
        candidates = [
            self._cafe_in_dehradun(0.82),
            self._cafe_in_pune(0.80),
            self._cafe_in_dehradun(0.75),
        ]
        validated = validate_candidates(
            candidates, required_city="Dehradun", required_entity_type="cafe"
        )
        assert len(validated) == 2
        ids = {v["memory_id"] for v in validated}
        assert "M_dehradun_cafe_01" in ids
        assert "M_pune_cafe_01" not in ids

    def test_wrong_entity_type_rejected_at_lower_score(self):
        """Temple in Dehradun rejected when querying cafes at score below 0.80."""
        candidates = [self._temple_in_dehradun(0.72)]
        validated = validate_candidates(
            candidates, required_city="Dehradun", required_entity_type="cafe", min_similarity_score=0.68
        )
        assert len(validated) == 0

    def test_no_city_filter_allows_all_cities(self):
        """Without city filter, memories from any city pass."""
        candidates = [self._cafe_in_pune(0.75), self._cafe_in_dehradun(0.80)]
        validated = validate_candidates(candidates, required_city=None, required_entity_type="cafe")
        assert len(validated) == 2



class TestUnknownCityAndThresholdConfiguration:
    """Tests for Fix 1 (Unknown City Handling) and Fix 2 (Configurable Evidence Threshold)."""

    def test_extract_explicit_city_known_and_unknown(self):
        """extract_explicit_city identifies canonical cities, unknown cities, and skips non-cities."""
        from app.services.evidence_checker import extract_explicit_city
        from app.services.dialog_state_tracker import KNOWN_CITIES

        # Canonical city in query
        assert extract_explicit_city("suggest cafes in Pune", KNOWN_CITIES) == "Pune"
        assert extract_explicit_city("best coffee in dehradun", KNOWN_CITIES) == "Dehradun"
        assert extract_explicit_city("places in bidholi", KNOWN_CITIES) == "Dehradun"
        assert extract_explicit_city("hangout in bangalore", KNOWN_CITIES) == "Bengaluru"

        # Unknown city via prepositional syntax
        assert extract_explicit_city("cafes in Chennai", KNOWN_CITIES) == "Chennai"
        assert extract_explicit_city("restaurants near Kolkata", KNOWN_CITIES) == "Kolkata"
        assert extract_explicit_city("hotels around Shimla", KNOWN_CITIES) == "Shimla"

        # Conversational single-word response
        assert extract_explicit_city("Chennai", KNOWN_CITIES) == "Chennai"
        assert extract_explicit_city("kolkata", KNOWN_CITIES) == "Kolkata"

        # Queries without city / prepositional stopword
        assert extract_explicit_city("where did I have coffee?", KNOWN_CITIES) is None
        assert extract_explicit_city("had tea in the morning", KNOWN_CITIES) is None
        assert extract_explicit_city("find memories in town", KNOWN_CITIES) is None

    def test_unknown_city_chennai_rejects_pune_memories(self):
        """FIX 1: Pune memories must NEVER be returned as matches for Chennai searches."""
        pune_cafe = {
            "memory_id": "M_pune_001",
            "similarity_score": 0.85,
            "memory_json": _make_memory("Amazing artisanal pour-over coffee at Blue Tokai in Koregaon Park, Pune"),
        }
        dehradun_cafe = {
            "memory_id": "M_ddn_001",
            "similarity_score": 0.82,
            "memory_json": _make_memory("Lovely cafe in Dehradun on Rajpur Road"),
        }

        # Validate candidates for Chennai
        validated = validate_candidates([pune_cafe, dehradun_cafe], required_city="Chennai")
        assert len(validated) == 0, "Pune and Dehradun memories must be rejected for Chennai search"

    def test_unknown_city_chennai_matches_chennai_memory(self):
        """FIX 1: When a memory actually mentions Chennai, it passes the Chennai filter."""
        chennai_cafe = {
            "memory_id": "M_chn_001",
            "similarity_score": 0.84,
            "memory_json": _make_memory("Traditional South Indian filter coffee in Mylapore, Chennai"),
        }
        pune_cafe = {
            "memory_id": "M_pune_001",
            "similarity_score": 0.82,
            "memory_json": _make_memory("Cafe in Pune"),
        }

        validated = validate_candidates([chennai_cafe, pune_cafe], required_city="Chennai")
        assert len(validated) == 1
        assert validated[0]["memory_id"] == "M_chn_001"

    def test_no_city_requested_preserves_all_memories(self):
        """Queries without any requested city preserve memories across all cities."""
        candidates = [
            {"memory_id": "M_1", "similarity_score": 0.80, "memory_json": _make_memory("Cafe in Pune")},
            {"memory_id": "M_2", "similarity_score": 0.78, "memory_json": _make_memory("Cafe in Dehradun")},
            {"memory_id": "M_3", "similarity_score": 0.75, "memory_json": _make_memory("Cafe in Chennai")},
        ]
        validated = validate_candidates(candidates, required_city=None, required_entity_type="cafe")
        assert len(validated) == 3

    def test_threshold_default_from_settings(self):
        """FIX 2: Default threshold is 0.68 and is read from settings."""
        from app.config import settings
        assert settings.search_evidence_min_score == 0.68

        # When min_similarity_score is None, validate_candidates uses settings.search_evidence_min_score
        candidate_below = {"memory_id": "M_low", "similarity_score": 0.67, "memory_json": _make_memory("Cafe in Dehradun")}
        candidate_at = {"memory_id": "M_at", "similarity_score": 0.68, "memory_json": _make_memory("Cafe in Dehradun")}
        candidate_above = {"memory_id": "M_high", "similarity_score": 0.75, "memory_json": _make_memory("Cafe in Dehradun")}

        validated = validate_candidates([candidate_below, candidate_at, candidate_above], required_city="Dehradun")
        assert len(validated) == 2
        ids = {v["memory_id"] for v in validated}
        assert "M_low" not in ids
        assert "M_at" in ids
        assert "M_high" in ids

    def test_threshold_runtime_and_env_override(self, monkeypatch):
        """FIX 2: Threshold can be overridden via parameter or environment variable."""
        from app.config import Settings

        # Explicit parameter override
        candidates = [
            {"memory_id": "M_mid", "similarity_score": 0.72, "memory_json": _make_memory("Cafe in Dehradun")},
            {"memory_id": "M_high", "similarity_score": 0.82, "memory_json": _make_memory("Cafe in Dehradun")},
        ]
        # At 0.75, M_mid is rejected
        res = validate_candidates(candidates, required_city="Dehradun", min_similarity_score=0.75)
        assert len(res) == 1
        assert res[0]["memory_id"] == "M_high"

        # Environment variable override test
        monkeypatch.setenv("SEARCH_EVIDENCE_MIN_SCORE", "0.74")
        custom_settings = Settings()
        assert custom_settings.search_evidence_min_score == 0.74



class TestMindSeekRetrievalAccuracyBenchmark:
    """
    Search Accuracy Benchmark covering Scenarios A through J from Section 10:
    - Test A: Cafe search ('Suggest cafes in Goa')
    - Test B: General coffee search ('Find my coffee memories in Goa')
    - Test C: Entity mismatch (filter coffee note rejected for cafe search)
    - Test D: Wrong city (Pune rejected for Dehradun)
    - Test E: Unknown city (Dehradun rejected for Chennai)
    - Test F: Geographic radius (only candidates verified within requested radius)
    - Test G: Missing coordinates (candidates with missing coordinates not claimed as verified)
    - Test H: No relevant memory (unrelated notes return 0 supporting memories)
    - Test I: Multiple relevant memories (ranked correctly without duplicates)
    - Test J: Conversational search (preserves Phase 1 conversation context)
    """

    def test_scenario_a_cafe_search_goa(self):
        """Test A: Query 'Suggest cafes in Goa' retrieves ONLY actual cafe visits."""
        cafe_mem = {
            "memory_id": "M_goa_cafe_01",
            "similarity_score": 0.84,
            "memory_json": _make_memory("Visited a lovely artisanal cafe Bistro in Panjim, Goa with delicious pastries"),
        }
        coffee_home_mem = {
            "memory_id": "M_goa_coffee_02",
            "similarity_score": 0.82,
            "memory_json": _make_memory("Had filter coffee with Rohan in Panjim in the morning before leaving"),
        }
        hotel_mem = {
            "memory_id": "M_goa_hotel_03",
            "similarity_score": 0.79,
            "memory_json": _make_memory("Checked into the beach resort in Calangute, Goa for the weekend"),
        }
        pune_cafe_mem = {
            "memory_id": "M_pune_cafe_04",
            "similarity_score": 0.86,
            "memory_json": _make_memory("Cozy cafe in Koregaon Park, Pune with great cold brew"),
        }

        candidates = [cafe_mem, coffee_home_mem, hotel_mem, pune_cafe_mem]
        validated = validate_candidates(candidates, required_city="Goa", required_entity_type="cafe")

        assert len(validated) == 1, "Only the actual cafe in Goa should pass"
        assert validated[0]["memory_id"] == "M_goa_cafe_01"

    def test_scenario_b_coffee_search_goa(self):
        """Test B: Query 'Find my coffee memories in Goa' legitimately retrieves coffee notes."""
        cafe_mem = {
            "memory_id": "M_goa_cafe_01",
            "similarity_score": 0.84,
            "memory_json": _make_memory("Visited a lovely cafe in Panjim, Goa for filter coffee"),
        }
        coffee_home_mem = {
            "memory_id": "M_goa_coffee_02",
            "similarity_score": 0.82,
            "memory_json": _make_memory("Had filter coffee with Rohan in Panjim in the morning before leaving"),
        }
        hotel_mem = {
            "memory_id": "M_goa_hotel_03",
            "similarity_score": 0.79,
            "memory_json": _make_memory("Checked into the beach resort in Calangute, Goa for the weekend"),
        }

        candidates = [cafe_mem, coffee_home_mem, hotel_mem]
        validated = validate_candidates(candidates, required_city="Goa", required_entity_type="coffee")

        assert len(validated) == 2, "Both cafe coffee and home filter coffee memories should pass"
        validated_ids = {v["memory_id"] for v in validated}
        assert "M_goa_cafe_01" in validated_ids
        assert "M_goa_coffee_02" in validated_ids
        assert "M_goa_hotel_03" not in validated_ids

    def test_scenario_c_entity_mismatch_coffee_vs_cafe(self):
        """Test C: Drinking filter coffee must NOT be classified as visiting a cafe."""
        coffee_note = _make_memory("Had filter coffee with Rohan in Panjim in the morning before leaving")
        # Explicit entity mismatch: coffee note fails cafe filter
        assert passes_entity_filter(coffee_note, required_entity_type="cafe", similarity_score=0.83) is False

    def test_scenario_d_wrong_city_rejection(self):
        """Test D: Query 'Find cafes in Dehradun' must reject Pune cafe memory."""
        pune_cafe = {
            "memory_id": "M_pune_01",
            "similarity_score": 0.85,
            "memory_json": _make_memory("Amazing quiet cafe in Koregaon Park, Pune"),
        }
        validated = validate_candidates([pune_cafe], required_city="Dehradun", required_entity_type="cafe")
        assert len(validated) == 0

    def test_scenario_e_unknown_city_rejection(self):
        """Test E: Query 'Find cafes in Chennai' must reject Dehradun cafe memory."""
        dehradun_cafe = {
            "memory_id": "M_ddn_01",
            "similarity_score": 0.85,
            "memory_json": _make_memory("Cozy cafe on Rajpur Road, Dehradun"),
        }
        validated = validate_candidates([dehradun_cafe], required_city="Chennai", required_entity_type="cafe")
        assert len(validated) == 0

    def test_scenario_f_geographic_radius_verification(self):
        """Test F: Geographic radius validation accurately evaluates distances."""
        from app.services.evidence_checker import verify_geographic_radius

        # Center: Goa State Centroid (15.2993, 74.1240) with 10 km radius
        center_lat, center_lon, radius_km = 15.2993, 74.1240, 10.0

        # Candidate 1: Nearby venue at (15.2950, 74.1200) -> ~0.65 km away
        cand_nearby = {
            "memory_id": "M_near",
            "latitude": 15.2950,
            "longitude": 74.1200,
        }
        is_verified_1, dist_1 = verify_geographic_radius(cand_nearby, center_lat, center_lon, radius_km)
        assert is_verified_1 is True
        assert dist_1 is not None and dist_1 < 1000.0  # < 1 km

        # Candidate 2: Panjim venue at (15.4909, 73.8278) -> ~38 km away
        cand_panjim = {
            "memory_id": "M_panjim",
            "latitude": 15.4909,
            "longitude": 73.8278,
        }
        is_verified_2, dist_2 = verify_geographic_radius(cand_panjim, center_lat, center_lon, radius_km)
        assert is_verified_2 is False
        assert dist_2 is not None and dist_2 > 30000.0  # > 30 km

    def test_scenario_g_missing_coordinates_not_claimed_verified(self):
        """Test G: Memory without coordinates is NOT claimed as verified within radius."""
        from app.services.evidence_checker import verify_geographic_radius

        cand_no_coords = {
            "memory_id": "M_unlocated",
            "latitude": None,
            "longitude": None,
            "memory_json": _make_memory("Had breakfast at a cafe"),
        }
        is_verified, dist = verify_geographic_radius(cand_no_coords, 15.2993, 74.1240, 10.0)
        assert is_verified is False
        assert dist is None, "Missing coordinates must never produce an inferred distance"

    def test_scenario_h_no_relevant_memory_returns_zero(self):
        """Test H: When available candidates do not match, return exactly 0 supporting memories."""
        candidates = [
            {"memory_id": "M_1", "similarity_score": 0.79, "memory_json": _make_memory("Had filter coffee with Rohan in Panjim")},
            {"memory_id": "M_2", "similarity_score": 0.77, "memory_json": _make_memory("Sunset walk on Baga beach in Goa")},
            {"memory_id": "M_3", "similarity_score": 0.75, "memory_json": _make_memory("Rented a scooter in Calangute")},
        ]
        validated = validate_candidates(candidates, required_city="Goa", required_entity_type="cafe")
        assert len(validated) == 0, "No false supporting memories should be returned"

    def test_scenario_i_multiple_relevant_memories_deduplicated_and_ranked(self):
        """Test I: Multiple relevant memories are deduplicated and preserved in rank order."""
        from app.services.evidence_checker import deduplicate_candidates

        cand1 = {
            "memory_id": "M_cafe_1",
            "similarity_score": 0.88,
            "memory_json": _make_memory("Best artisanal coffee shop and bakery on Rajpur Road in Dehradun"),
        }
        cand2_duplicate_id = {
            "memory_id": "M_cafe_1",
            "similarity_score": 0.85,
            "memory_json": _make_memory("Best artisanal coffee shop and bakery on Rajpur Road in Dehradun"),
        }
        cand3 = {
            "memory_id": "M_cafe_2",
            "similarity_score": 0.82,
            "memory_json": _make_memory("Charming book cafe near Clock Tower in Dehradun"),
        }

        candidates = [cand1, cand2_duplicate_id, cand3]
        deduped = deduplicate_candidates(candidates)
        assert len(deduped) == 2, "Duplicate memory_id must be removed"
        assert deduped[0]["memory_id"] == "M_cafe_1"
        assert deduped[1]["memory_id"] == "M_cafe_2"

    def test_scenario_j_conversational_search_preserves_context(self):
        """Test J: Multi-turn conversational search preserves dialog context and slot state."""
        from app.services.dialog_state_tracker import DialogStateTracker

        # Turn 1: User asks vague query
        r1 = DialogStateTracker.evaluate("Suggest some cafes", {})
        assert r1.action == "NEED_CLARIFICATION"
        assert r1.updated_slots.get("entity_type") == "cafe"

        # Turn 2: User provides city Goa
        r2 = DialogStateTracker.evaluate("Goa", r1.updated_slots, clarification_count=1)
        assert r2.action == "NEED_CLARIFICATION"
        assert r2.updated_slots.get("location_city") == "Goa"
        assert r2.updated_slots.get("entity_type") == "cafe"

        # Turn 3: User answers preference focus "Coffee"
        r3 = DialogStateTracker.evaluate("Coffee", r2.updated_slots, clarification_count=2)
        assert r3.action == "EXECUTE_SEARCH"
        assert r3.updated_slots.get("location_city") == "Goa"
        assert r3.updated_slots.get("entity_type") == "cafe"
        assert r3.updated_slots.get("preference_focus") == "coffee"

        # Query rewriter generates rich contextual search query
        from app.services.query_rewriter import QueryRewriter
        rewritten = QueryRewriter.rewrite("Coffee", r3.updated_slots)
        assert "Goa" in rewritten
        assert "cafe" in rewritten
