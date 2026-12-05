"""
Dialogue State Tracker (DST) & Semantic Query Understanding for MindMesh Conversational Search.
Provides generic, domain-agnostic semantic query understanding, context-aware state tracking,
and dynamic clarification across arbitrary unseen topics and domains.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

# Canonical & Backward-Compatible Intents
INTENT_SEARCH_NOW = "SEARCH_NOW"
INTENT_USER_CORRECTION = "USER_CORRECTION"
INTENT_SHOPPING_PRODUCT = "SHOPPING_PRODUCT"
INTENT_PERSONAL_RECALL = "SEARCH_RECALL"
INTENT_SEARCH_RECALL = "SEARCH_RECALL"
INTENT_TEMPORAL_RECALL = "TEMPORAL_RECALL"
INTENT_TECHNICAL_WORK = "TECHNICAL_WORK"
INTENT_PEOPLE_CONVERSATION = "PEOPLE_CONVERSATION"
INTENT_PLACES_TRAVEL = "PLACES_TRAVEL"
INTENT_CAFE_RESTAURANT = "CAFE_RESTAURANT"
INTENT_FOOD_DINING = "FOOD_DINING"
INTENT_MANAGE_MEMORY = "MANAGE_MEMORY"
INTENT_GENERAL_SEARCH = "GENERAL_SEARCH"
INTENT_COMPARISON = "COMPARISON"
INTENT_EXPLANATION = "EXPLANATION"
INTENT_PREFERENCE = "PREFERENCE"

# Canonical Cities & Common Aliases (for spatial verification)
KNOWN_CITIES: dict[str, str] = {
    "dehradun": "Dehradun",
    "doon": "Dehradun",
    "bidholi": "Dehradun",
    "pune": "Pune",
    "goa": "Goa",
    "panjim": "Goa",
    "panaji": "Goa",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mussoorie": "Mussoorie",
    "rishikesh": "Rishikesh",
    "jaipur": "Jaipur",
    "gwalior": "Gwalior",
    "kolkata": "Kolkata",
    "chennai": "Chennai",
    "hyderabad": "Hyderabad",
    "chandigarh": "Chandigarh",
    "shimla": "Shimla",
}

ENTITY_TYPES: list[str] = [
    "cafe", "cafes", "coffee shop", "coffee", "restaurant", "restaurants",
    "eatery", "eateries", "food", "hike", "hikes", "hiking", "temple", "temples",
    "bar", "bars", "pub", "pubs", "bakery", "hotel", "resort", "momos",
    "pizza", "burger", "breakfast", "dinner", "lunch", "places", "place"
]


def _normalize(text: str) -> str:
    """Normalize text: strip combining accents, lowercase, clean extra whitespace."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c)).strip()


@dataclass
class DSTResult:
    """Outcome of Dialogue State Tracking evaluation for a single turn."""
    intent: str
    updated_slots: dict[str, Any]
    action: str  # "EXECUTE_SEARCH" | "NEED_CLARIFICATION"
    clarification_question: Optional[str] = None
    suggested_options: List[str] = field(default_factory=list)
    clarification_count: int = 0


class SemanticQueryAnalyzer:
    """
    Domain-agnostic semantic query analyzer.
    Extracts intents, sentiments, preferences, negations, entities, and constraints.
    """

    @classmethod
    def extract_sentiment_and_polarity(cls, text: str) -> dict[str, Any]:
        """
        Extract sentiment classification and distinguishes:
        - Negative sentiment ("that was terrible", "hated it")
        - Negative preference / avoidance ("avoid leather", "don't want X", "hate noisy places")
        - Uncertainty ("not sure if", "wondering whether")
        - Positive preference ("loved it", "really want", "prefer X")
        """
        lowered = f" {text.lower().strip()} "

        uncertainty_cues = ["not sure", "not certain", "wondering", "maybe", "confused between", "hard to decide"]
        neg_sentiment_cues = ["worst", "terrible", "horrible", "awful", "regret", "waste of money", "disappointed", "poor quality"]
        neg_preference_cues = ["don't want", "dont want", "do not want", "avoid", "never want", "dislike", "hate", "no leather", "not looking for", "exclude"]
        pos_sentiment_cues = ["loved", "love", "great", "amazing", "excellent", "favorite", "favourite", "fantastic", "superb"]
        pos_preference_cues = ["prefer", "looking for", "want", "would like", "need", "interested in"]

        is_uncertain = any(cue in lowered for cue in uncertainty_cues)
        has_neg_sentiment = any(cue in lowered for cue in neg_sentiment_cues)
        has_neg_preference = any(cue in lowered for cue in neg_preference_cues)
        has_pos_sentiment = any(cue in lowered for cue in pos_sentiment_cues)
        has_pos_preference = any(cue in lowered for cue in pos_preference_cues)

        if has_neg_sentiment and has_pos_sentiment:
            sentiment = "MIXED"
        elif has_neg_sentiment:
            sentiment = "NEGATIVE"
        elif has_pos_sentiment:
            sentiment = "POSITIVE"
        elif is_uncertain:
            sentiment = "UNCERTAIN"
        else:
            sentiment = "NEUTRAL"

        return {
            "sentiment": sentiment,
            "is_uncertain": is_uncertain,
            "has_negative_preference": has_neg_preference,
            "has_positive_preference": has_pos_preference,
        }

    @classmethod
    def extract_negations_and_avoidance(cls, text: str) -> list[str]:
        """
        Extracts specific attributes or concepts the user wants to avoid or exclude.
        e.g. "not leather", "don't want backpack", "avoid crowded places" -> ["leather", "backpack", "crowded places"]
        """
        lowered = f" {text.lower().strip()} "
        avoided: list[str] = []

        patterns = [
            r"\b(?:don't want|dont want|do not want|not wanting|avoid|never want|dislike|no)\s+([a-zA-Z0-9_\- ]{2,30}?)(?=[,\.\?!]|\band\b|\bbut\b|$)",
            r"\b(?:not|not a|not an)\s+([a-zA-Z0-9_\-]{2,20})(?=[,\.\?!]|\band\b|\bbut\b|$)",
            r"\b(?:except|excluding|without)\s+([a-zA-Z0-9_\- ]{2,25}?)(?=[,\.\?!]|\band\b|\bbut\b|$)",
        ]

        for pat in patterns:
            for match in re.finditer(pat, lowered):
                val = match.group(1).strip()
                # Exclude purely functional stop words
                if val not in {"sure", "now", "yet", "only", "much", "too", "so", "cafes", "bags"}:
                    avoided.append(val)

        return list(dict.fromkeys(avoided))

    @classmethod
    def extract_budget_or_spec(cls, text: str) -> Optional[str]:
        """Extract budget or price constraints in any currency or format."""
        lowered = text.lower()
        match = re.search(r"(?:budget|under|around|approx|below|less than|max|₹|\$)\s*(\d{1,3}(?:,\d{3})+|\d{2,6})", lowered)
        if not match:
            match = re.search(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s*(?:rs|inr|rupees|bucks|usd|\$)\b", lowered)
        if match:
            return match.group(1).replace(",", "")
        if "cheap" in lowered or "affordable" in lowered:
            return "cheap"
        if "luxury" in lowered or "premium" in lowered or "high end" in lowered:
            return "premium"
        return None

    @classmethod
    def extract_generic_topic(cls, text: str, prior_topic: Optional[str] = None) -> Optional[str]:
        """
        Generic, domain-agnostic extractor for the primary topic/concept of a query.
        Handles unseen topics: telescope, guitar, keyboard, monitor, hiking trail, etc.
        """
        lowered = f" {text.lower().strip()} "

        # 1. Check for common bag forms for seamless backward-compatibility
        if any(w in lowered for w in [" bag ", " bags ", " backpack ", " backpacks ", " rucksack ", " duffel ", " duffle ", " tote "]):
            return "bag"

        # 2. Extract after recommendation or inquiry verbs:
        # e.g. "Suggest me some <TOPIC>", "Recommend a good <TOPIC>", "Looking for a <TOPIC>"
        verb_pat = r"\b(?:suggest|recommend|looking for|want to buy|want|need|find|options for|show me)\s+(?:me\s+)?(?:a|an|some)?\s*(?:good|best|great|nice|new)?\s*([a-zA-Z0-9_\-]{3,25})\b"
        m = re.search(verb_pat, lowered)
        if m:
            cand = m.group(1).strip()
            stopwords = {
                "places", "place", "thing", "things", "option", "options", "idea", "ideas",
                "something", "items", "item", "where", "what", "which", "with", "good", "best", "great", "nice"
            }
            if cand not in stopwords and len(cand) >= 3 and cand not in ENTITY_TYPES:
                return cand

        # 3. Check for specific question subjects: "Where did I have <TOPIC>?", "What did I do in <TOPIC>?"
        memory_subj = re.search(r"\b(?:have|eat|drink|visit|meet|discuss|buy|bought)\s+([a-zA-Z0-9_\-]{3,25})\b", lowered)
        if memory_subj:
            cand = memory_subj.group(1).strip()
            if cand not in {"with", "that", "this", "some", "my", "your", "good", "best", "any"}:
                return cand

        return None




class DialogStateTracker:
    """Tracks dialogue state, extracts slots, and manages intelligent intent-driven clarification."""

    @classmethod
    def extract_target_concept(cls, message: str) -> Optional[str]:
        """Extract generic concept/topic from message."""
        return SemanticQueryAnalyzer.extract_generic_topic(message)

    @classmethod
    def detect_intent(
        cls,
        message: str,
        current_slots: dict[str, Any],
        turns_history: Optional[list[dict[str, str]]] = None,
    ) -> str:
        """Classify message into extensible semantic intent."""
        lowered = f" {message.lower().strip()} "
        prior_intent = current_slots.get("_active_intent")
        if not prior_intent:
            if current_slots.get("entity_type") in ("cafe", "restaurant"):
                prior_intent = INTENT_CAFE_RESTAURANT
            elif current_slots.get("target_concept") or current_slots.get("active_topic") or current_slots.get("product_category"):
                prior_intent = INTENT_SHOPPING_PRODUCT
        prior_concept = current_slots.get("target_concept") or current_slots.get("active_topic")

        # 1. Explicit search-now command
        if any(tr in lowered for tr in ["search now", "just search", "search immediately", "show results", "skip"]):
            return INTENT_SEARCH_NOW

        # 2. User corrections & slot revocations
        correction_cues = [
            "never said", "didn't say", "did not say", "i meant", "meant to say",
            "forget that", "forget previous", "forget location", "that's not what i asked",
            "thats not what i asked", "different topic", "change topic", "not what i want"
        ]
        if any(c in lowered for c in correction_cues):
            return INTENT_USER_CORRECTION

        # 3. Temporal recall cues
        temporal_cues = ["yesterday", "today", "last night", "last week", "this week", "last month", "recently", "this morning", "few days ago"]
        if any(re.search(rf"\b{re.escape(t)}\b", lowered) for t in temporal_cues):
            return INTENT_TEMPORAL_RECALL

        # 4. Personal memory recall cues: "What did I do...", "Where did I have...", "Did I meet..."
        if any(re.search(rf"\b{re.escape(p)}\b", lowered) for p in [
            "did i", "what did i", "where did i", "when did i", "who did i",
            "my trip", "my flight", "my memory", "my notes", "my project",
            "remember", "recall", "i had", "i visited", "i went"
        ]):
            return INTENT_PERSONAL_RECALL

        # 5. Technical / Engineering inquiries
        tech_words = ["architecture", "backend", "frontend", "database", "api", "postgres", "docker", "server", "pr", "bug", "deployment"]
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in tech_words):
            return INTENT_TECHNICAL_WORK


        # 5. Food / Dining cues
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in ["hungry", "food", "dinner", "lunch", "breakfast", "pizza", "burger", "momos", "biryani", "cuisine"]):
            return INTENT_FOOD_DINING

        # 6. Cafe / Restaurant cues
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in ["cafe", "cafes", "coffee shop", "coffeehouse", "bistro", "restaurant", "restaurants"]):
            return INTENT_CAFE_RESTAURANT

        # 7. Travel / Places to visit
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in ["places to visit", "places to see", "tourist", "sightseeing", "trip to", "hike", "hiking", "trekking"]):
            return INTENT_PLACES_TRAVEL

        # 8. Shopping / Recommendation Intent
        extracted_concept = SemanticQueryAnalyzer.extract_generic_topic(message)
        if extracted_concept:
            return INTENT_SHOPPING_PRODUCT

        if prior_intent:
            return prior_intent

        return INTENT_GENERAL_SEARCH

    @classmethod
    def extract_slots(cls, message: str, existing_slots: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Extract generic semantic slots, preferences, and constraints from message."""
        slots = dict(existing_slots or {})
        lowered = f" {message.lower().strip()} "
        active_intent = slots.get("_active_intent")

        # 1. Topic / Concept extraction (for shopping / generic topics)
        # Always check entity_type (cafe, restaurant, etc.)
        for ent in ["cafe", "cafes", "coffee shop", "restaurant", "restaurants", "eatery", "places", "hike", "temple"]:
            if re.search(rf"\b{re.escape(ent)}\b", lowered):
                slots["entity_type"] = "cafe" if ("cafe" in ent or "coffee" in ent) else ("restaurant" if "restaurant" in ent else ent)
                break

        if active_intent not in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL, INTENT_FOOD_DINING):
            prior_concept = slots.get("target_concept") or slots.get("active_topic")
            concept = SemanticQueryAnalyzer.extract_generic_topic(message, prior_concept)
            if concept:
                slots["target_concept"] = concept
                slots["active_topic"] = concept


        # 2. Category / Sub-type extraction (generic matching for follow-ups)
        # e.g., if user says "Travel.", "College.", "Office.", "Everyday."
        common_subcategories = {
            "travel": "travel",
            "college": "college",
            "school": "college",
            "office": "office",
            "work": "office",
            "everyday": "everyday",
            "daily": "everyday",
            "casual": "everyday",
            "hiking": "travel",
            "weekend": "travel",
            "duffel": "travel",
            "formal": "office",
        }
        for sub_k, sub_v in common_subcategories.items():
            if re.search(rf"\b{re.escape(sub_k)}\b", lowered):
                slots["product_category"] = sub_v
                if not slots.get("target_concept"):
                    slots["target_concept"] = "bag"
                    slots["active_topic"] = "bag"
                break

        # 3. Preferences & Avoidance (Negation)
        avoided = SemanticQueryAnalyzer.extract_negations_and_avoidance(message)
        if avoided:
            current_avoided = list(slots.get("avoided", []))
            current_avoided.extend(avoided)
            slots["avoided"] = list(dict.fromkeys(current_avoided))

        # 3b. Vibe & Ambience for cafes and venues
        vibes = ["peaceful", "quiet", "cozy", "outdoor", "lively", "aesthetic", "rooftop", "romantic", "work-friendly"]
        for v in vibes:
            if re.search(rf"\b{re.escape(v)}\b", lowered):
                slots["vibe"] = v
                break

        if "ambience" in lowered or "atmosphere" in lowered:
            slots["preference_focus"] = "ambience"
        elif "specialty coffee" in lowered or "coffee" in lowered:
            slots["preference_focus"] = "coffee"
        elif "food" in lowered or "dining" in lowered:
            slots["preference_focus"] = "food"

        # 3c. Dietary preferences
        if re.search(r"\b(non-veg|non veg|nonvegetarian)\b", lowered):
            slots["dietary"] = "non-veg"
        elif re.search(r"\b(pure veg|veg|vegetarian)\b", lowered):
            slots["dietary"] = "veg"

        # 4. Budget & Constraints
        budget = SemanticQueryAnalyzer.extract_budget_or_spec(message)
        if budget:
            slots["budget"] = budget

        # 5. Features (e.g. waterproof, laptop compartment, leather)
        feature_cues = ["laptop compartment", "laptop sleeve", "waterproof", "water resistant", "leather", "compact", "spacious", "lightweight"]
        for feat in feature_cues:
            if feat in lowered:
                # Check if it was negated: e.g. "not leather"
                if not any(feat in av for av in slots.get("avoided", [])):
                    slots["feature"] = feat
                    break

        # 6. Spatial / Location Extraction (ONLY if explicitly spatial with preposition or recognized city)
        # Never treat arbitrary non-spatial words ("Hungry", "College", "Travel", "Pizza", "Bag") as cities.
        negated_cities = set()
        for neg_prefix in ["never said", "didn't say", "did not say", "forget"]:
            neg_match = re.search(rf"\b{neg_prefix}\s+([A-Za-z]+)\b", lowered)
            if neg_match:
                negated_cities.add(neg_match.group(1).lower())

        if slots.get("location_city", "").lower() in negated_cities:
            slots.pop("location_city", None)

        # Check explicit location markers: "in <City>", "near <City>", "at <City>"
        is_spatial_intent = slots.get("_active_intent") in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL) or any(
            p in lowered for p in [" in ", " near ", " at ", " around "]
        )
        if is_spatial_intent:
            for key, canonical in KNOWN_CITIES.items():
                if key in negated_cities:
                    continue
                pattern = rf"\b{re.escape(key)}\b"
                if re.search(pattern, lowered):
                    slots["location_city"] = canonical
                    break

        # 7. Sentiment
        sentiment_info = SemanticQueryAnalyzer.extract_sentiment_and_polarity(message)
        slots["sentiment"] = sentiment_info["sentiment"]

        return slots

    @classmethod
    def evaluate(
        cls,
        message: str,
        current_slots: dict[str, Any],
        clarification_count: int = 0,
        turns_history: Optional[list[dict[str, str]]] = None,
        client_latitude: Optional[float] = None,
        client_longitude: Optional[float] = None,
        past_context: Optional[list[Any]] = None,
    ) -> DSTResult:
        """
        Evaluate user turn against generic semantic dialogue state tracking rules:
        - Understand user intent, sentiment, preferences, and constraints.
        - Handle short contextual follow-ups without loss of previous state.
        - Dynamic clarification: ONLY ask when query lacks actionable subject; strictly cap at 1 turn.
        - Rule A: If query has sufficient context or is a follow-up -> EXECUTE_SEARCH immediately.
        - Rule B: If critical information is genuinely missing -> ask one relevant question dynamically.
        - Rule C: Clarification cap (>= 1 turn) or explicit "Search now" -> EXECUTE_SEARCH immediately.
        """
        intent = cls.detect_intent(message, current_slots, turns_history)
        prior_intent = current_slots.get("_active_intent")
        if not prior_intent:
            if current_slots.get("entity_type") in ("cafe", "restaurant"):
                prior_intent = INTENT_CAFE_RESTAURANT
            elif current_slots.get("target_concept") or current_slots.get("active_topic") or current_slots.get("product_category"):
                prior_intent = INTENT_SHOPPING_PRODUCT
        working_slots = dict(current_slots)

        # 1. Handle USER_CORRECTION
        if intent == INTENT_USER_CORRECTION:
            lowered = message.lower()
            if any(w in lowered for w in ["never said", "forget location", "forget the location"]):
                working_slots.pop("location_city", None)
                intent = prior_intent or INTENT_GENERAL_SEARCH
            elif any(w in lowered for w in ["not cafe", "not bag", "meant", "different topic", "change topic"]):
                working_slots.clear()
                clarification_count = 0
                return DSTResult(
                    intent=INTENT_GENERAL_SEARCH,
                    updated_slots={},
                    action="NEED_CLARIFICATION",
                    clarification_question="Understood. What would you like to search or ask about?",
                    suggested_options=["Personal memories", "Recommendations", "Places & Travel", "Search now"],
                    clarification_count=0,
                )

        # 2. Domain Switching: clear incompatible slots when moving between venue & shopping or technical/recall
        if prior_intent in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL, INTENT_FOOD_DINING) and intent not in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL, INTENT_FOOD_DINING):
            for k in ["location_city", "entity_type", "vibe", "preference_focus"]:
                working_slots.pop(k, None)
        elif prior_intent == INTENT_SHOPPING_PRODUCT and intent in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL, INTENT_FOOD_DINING):
            for k in ["target_concept", "active_topic", "product_category", "feature", "budget", "avoided"]:
                working_slots.pop(k, None)
        elif prior_intent in (INTENT_CAFE_RESTAURANT, INTENT_PLACES_TRAVEL, INTENT_FOOD_DINING) and intent == INTENT_SHOPPING_PRODUCT:
            for k in ["location_city", "entity_type", "vibe", "preference_focus"]:
                working_slots.pop(k, None)

        updated_slots = cls.extract_slots(message, working_slots)
        updated_slots["_active_intent"] = intent

        # 3. Explicit SEARCH_NOW action: Always execute immediately
        if intent == INTENT_SEARCH_NOW:
            return DSTResult(
                intent=prior_intent or INTENT_GENERAL_SEARCH,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )

        # 4. Direct memory search intents: ALWAYS search immediately with zero clarification
        if intent in (
            INTENT_PERSONAL_RECALL,
            INTENT_TEMPORAL_RECALL,
            INTENT_TECHNICAL_WORK,
            INTENT_PEOPLE_CONVERSATION,
            INTENT_MANAGE_MEMORY,
            INTENT_GENERAL_SEARCH,
        ):
            return DSTResult(
                intent=intent,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )

        # 5. Strict Clarification Cap:
        # Non-venue queries cap at 1 turn. Venue queries cap at 3 turns.
        if intent not in (INTENT_CAFE_RESTAURANT, INTENT_FOOD_DINING, INTENT_PLACES_TRAVEL) and clarification_count >= 1:
            return DSTResult(
                intent=intent,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )
        elif clarification_count >= 3:
            return DSTResult(
                intent=intent,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )

        lowered_msg = message.lower().strip()
        has_category = bool(updated_slots.get("product_category"))
        has_budget = bool(updated_slots.get("budget"))
        has_feature = bool(updated_slots.get("feature"))
        has_city = bool(updated_slots.get("location_city"))
        has_gps = client_latitude is not None and client_longitude is not None
        concept = updated_slots.get("target_concept") or updated_slots.get("active_topic")

        # 6. Venue / Spatial clarification (Cafes, Restaurants, Places)
        if intent in (INTENT_CAFE_RESTAURANT, INTENT_FOOD_DINING, INTENT_PLACES_TRAVEL):
            # If no location provided, ask for city/area
            if not has_city and not has_gps:
                return DSTResult(
                    intent=intent,
                    updated_slots=updated_slots,
                    action="NEED_CLARIFICATION",
                    clarification_question="Which city or area are you looking for cafes in?" if intent == INTENT_CAFE_RESTAURANT else "Which city or area are you interested in?",
                    suggested_options=["Dehradun", "Goa", "Pune", "Delhi", "Search now"],
                    clarification_count=clarification_count + 1,
                )

            # Location is present.
            if intent in (INTENT_CAFE_RESTAURANT, INTENT_FOOD_DINING):
                if has_city and (updated_slots.get("vibe") or updated_slots.get("dietary") or clarification_count >= 3):
                    return DSTResult(
                        intent=intent,
                        updated_slots=updated_slots,
                        action="EXECUTE_SEARCH",
                        clarification_count=clarification_count,
                    )
                if not updated_slots.get("preference_focus"):
                    return DSTResult(
                        intent=intent,
                        updated_slots=updated_slots,
                        action="NEED_CLARIFICATION",
                        clarification_question="What are you looking for most — good ambience, specialty coffee, or food?",
                        suggested_options=["Food", "Ambience", "Coffee", "Search now"],
                        clarification_count=clarification_count + 1,
                    )
                if updated_slots.get("preference_focus") == "food" and not updated_slots.get("dietary"):
                    return DSTResult(
                        intent=intent,
                        updated_slots=updated_slots,
                        action="NEED_CLARIFICATION",
                        clarification_question="Do you prefer vegetarian or non-vegetarian options?",
                        suggested_options=["Veg", "Non-veg", "Any", "Search now"],
                        clarification_count=clarification_count + 1,
                    )
                if not updated_slots.get("vibe"):
                    return DSTResult(
                        intent=intent,
                        updated_slots=updated_slots,
                        action="NEED_CLARIFICATION",
                        clarification_question="What kind of vibe do you prefer — peaceful, outdoor, or lively?",
                        suggested_options=["Peaceful", "Outdoor seating", "Lively", "Search now"],
                        clarification_count=clarification_count + 1,
                    )

            if intent == INTENT_PLACES_TRAVEL:
                if clarification_count == 0 and not updated_slots.get("travel_activity"):
                    return DSTResult(
                        intent=intent,
                        updated_slots=updated_slots,
                        action="NEED_CLARIFICATION",
                        clarification_question="What kind of places do you prefer — nature, sightseeing, adventure, or relaxation?",
                        suggested_options=["Nature", "Sightseeing", "Adventure", "Relaxation", "Search now"],
                        clarification_count=clarification_count + 1,
                    )

            return DSTResult(
                intent=intent,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )

        # 7. Shopping / Concept Clarification
        # Check if query is already specific
        is_already_specific = (
            has_category or has_budget or has_feature
            or any(w in lowered_msg for w in [
                "under", "rs", "₹", "$", "leather", "waterproof",
                "lightweight", "compact", "large", "travel", "college", "office", "casual",
            ])
        )

        if is_already_specific:
            return DSTResult(
                intent=intent,
                updated_slots=updated_slots,
                action="EXECUTE_SEARCH",
                clarification_count=clarification_count,
            )

        if concept:
            # Bag recommendation
            if concept in ("bag", "bags", "backpack", "backpacks"):
                return DSTResult(
                    intent=intent,
                    updated_slots=updated_slots,
                    action="NEED_CLARIFICATION",
                    clarification_question="What kind of bag are you looking for — college, travel, office or everyday use?",
                    suggested_options=["College", "Travel", "Office", "Everyday", "Search now"],
                    clarification_count=clarification_count + 1,
                )
            else:
                # Dynamic generation for ANY other unseen domain/topic
                return DSTResult(
                    intent=intent,
                    updated_slots=updated_slots,
                    action="NEED_CLARIFICATION",
                    clarification_question=f"What kind of {concept} are you looking for — or do you have any specific preferences in mind?",
                    suggested_options=["Everyday / Standard", "Travel / Outdoor", "Professional / Work", "Search now"],
                    clarification_count=clarification_count + 1,
                )

        # Default fallback: Execute search immediately
        return DSTResult(
            intent=intent,
            updated_slots=updated_slots,
            action="EXECUTE_SEARCH",
            clarification_count=clarification_count,
        )
