"""
Query Rewriter — Synthesizes multi-turn dialogue history, intents, and extracted slots
into a rich, standalone natural-language search query for BGE-M3 embedding.
Provides generic, domain-agnostic contextual synthesis across any unseen topic.
"""
from typing import Any, Optional


class QueryRewriter:
    """Transforms conversational turns and dialogue slots into a standalone retrieval query."""

    @classmethod
    def rewrite(
        cls,
        user_message: str,
        slots: dict[str, Any],
        intent: str = "GENERAL_SEARCH",
        recent_turns: Optional[list[dict[str, str]]] = None,
        past_context: Optional[list[Any]] = None,
    ) -> str:
        """
        Produce a high-density standalone search string containing all relevant context.
        Generic across all topics, domains, and follow-up structures.
        """
        clean_user = user_message.strip()
        lowered_user = clean_user.lower().strip(" .!?,")

        # 1. Resolve Pronouns / Anaphora: "What about the other one?", "there", "it"
        pronoun_triggers = ["the other one", "what about the other", "that one", "there", "that place", "with them", "they", "it"]
        if any(p in lowered_user for p in pronoun_triggers) and recent_turns and len(recent_turns) >= 2:
            last_turn_content = ""
            for t in reversed(recent_turns):
                c = t.get("content", "").strip()
                if c and c != clean_user:
                    last_turn_content = c
                    break
            if last_turn_content:
                return f"{clean_user} (context: {last_turn_content[:100]})"

        # 2. Extract context elements from state
        concept = slots.get("target_concept") or slots.get("active_topic") or slots.get("entity_type")
        category = slots.get("product_category") or slots.get("category") or slots.get("vibe")
        dietary = slots.get("dietary")
        feature = slots.get("feature")
        budget = slots.get("budget")
        avoided = slots.get("avoided") or []
        city = slots.get("location_city")

        # If user message is already a complete search statement containing the concept
        is_full_query = any(w in lowered_user for w in ["suggest", "recommend", "want", "looking for", "show", "find", "need", "any good", "best"])
        if is_full_query and concept and concept in lowered_user:
            return clean_user

        # 3. Contextual Synthesis for follow-ups or stateful queries
        if concept:
            components: list[str] = []

            # Sub-category or option (e.g. "travel", "college", "office", "everyday")
            if dietary:
                components.append(dietary)
            if category:
                components.append(category)

            # Pluralize concept naturally if not already plural
            if not concept.endswith("s") and concept.lower() not in ("coffee", "food", "dining", "software", "music"):
                plural_concept = f"{concept}s"
            else:
                plural_concept = concept
            components.append(plural_concept)

            # Feature / Specification
            if feature and feature.lower() not in (category or "").lower():
                if feature.startswith("with "):
                    components.append(feature)
                else:
                    components.append(f"with {feature}")

            # Budget constraint
            if budget:
                b_str = str(budget).strip()
                if b_str.isdigit():
                    components.append(f"under ₹{b_str}")
                elif not b_str.startswith("under ") and not b_str.startswith("with "):
                    components.append(f"under {b_str}")
                else:
                    components.append(b_str)

            # Excluded / Avoided attributes
            if avoided:
                clean_avoided = [a for a in avoided if a.lower() != concept.lower()]
                if clean_avoided:
                    components.append(f"excluding {', '.join(clean_avoided)}")

            # Location (ONLY if explicitly present)
            if city:
                components.append(f"in {city}")

            synthesized = " ".join(components).strip()
            if synthesized:
                return synthesized

        # 4. Spatial venue queries
        if city and intent in ("CAFE_RESTAURANT", "FOOD_DINING", "PLACES_TRAVEL"):
            if not any(city.lower() in lowered_user for city in [city]):
                return f"{clean_user} in {city}"

        return clean_user
