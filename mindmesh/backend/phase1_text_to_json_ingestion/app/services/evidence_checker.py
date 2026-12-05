"""
Evidence Checker — Phase 2 Precision Retrieval Enhancement.
Validates that candidate supporting memories are actually relevant to the
query's city and entity type before they are shown to the user or fed to the LLM.

Prevents the "Pune Cafe" bug: a Pune café memory appearing in a Dehradun café search.
"""
import logging
import re
import unicodedata
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _fold(text: str) -> str:
    """NFKD-normalize → lowercase → strip combining marks."""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(ch)
    )


# Mapping of canonical city names to their common textual aliases and regions
CITY_ALIASES: dict[str, list[str]] = {
    "dehradun": ["dehradun", "doon", "bidholi", "mussoorie", "rajpur road", "clement town", "uttarakhand"],
    "pune": ["pune", "koregaon park", "baner", "hinjewadi", "wakad", "viman nagar", "maharashtra"],
    "goa": ["goa", "panjim", "panaji", "calangute", "baga", "candolim", "vasco", "mapusa", "anjuna", "morjim", "vagator"],
    "delhi": ["delhi", "new delhi", "connaught place", "cp", "lajpat nagar", "karol bagh", "saket", "hauz khas", "ncr", "noida", "gurgaon", "gurugram"],
    "mumbai": ["mumbai", "bombay", "bandra", "andheri", "juhu", "colaba", "lower parel", "worli", "dadar"],
    "bengaluru": ["bengaluru", "bangalore", "indiranagar", "koramangala", "whitefield", "yelahanka", "jp nagar", "jayanagar", "karnataka"],
    "mussoorie": ["mussoorie", "landour"],
    "rishikesh": ["rishikesh", "haridwar"],
    "jaipur": ["jaipur", "rajasthan"],
    "gwalior": ["gwalior"],
    "kolkata": ["kolkata", "calcutta"],
    "chennai": ["chennai", "madras"],
    "hyderabad": ["hyderabad", "secunderabad"],
    "ahmedabad": ["ahmedabad"],
    "chandigarh": ["chandigarh"],
    "shimla": ["shimla", "manali", "himachal"],
}

ENTITY_ALIASES: dict[str, list[str]] = {
    "cafe": [
        "cafe", "cafes", "coffee shop", "coffeehouse", "coffee house", "bistro",
        "bakery", "espresso bar", "roastery", "tea house", "tearoom",
        "coffee", "filter coffee", "espresso", "latte", "cappuccino", "brew",
    ],
    "coffee": [
        "coffee", "filter coffee", "espresso", "cappuccino", "latte", "americano",
        "cold brew", "pour-over", "pourover", "brew", "macchiato", "mocha", "roastery",
    ],
    "restaurant": [
        "restaurant", "restaurants", "dining", "eatery", "dhaba", "diner", "food joint",
        "food", "bistro", "cuisine", "meal",
    ],
    "places": [
        "place", "places", "visit", "spot", "spots", "attraction", "sightseeing",
        "nature", "viewpoint", "destination", "travel", "view", "monument",
    ],
    "hike": ["hike", "hikes", "hiking", "trek", "trekking", "trail"],
    "temple": ["temple", "mandir", "shrine", "religious site", "ashram"],
    "hotel": ["hotel", "resort", "lodge", "stay", "accommodation", "homestay"],
}

CONCEPT_ALIASES: dict[str, list[str]] = {
    "bag": [
        "bag", "bags", "backpack", "backpacks", "college bag", "college bags",
        "tote", "tote bag", "duffel", "duffle", "satchel", "knapsack", "briefcase",
        "luggage", "travel bag", "handbag", "handbags", "pack", "rucksack", "laptop bag",
        "hrx", "wildcraft", "skybags", "american tourister"
    ],
    "shoe": [
        "shoe", "shoes", "sneaker", "sneakers", "footwear", "boots", "loafers",
        "slides", "sandals", "puma", "caven", "court vision", "nike", "running shoes",
        "adidas", "reebok"
    ],
    "game": [
        "game", "games", "gaming", "rdr2", "red dead redemption", "video game",
        "videogame", "steam", "playstation", "xbox", "pc game", "rpg", "gta",
        "gamer", "gameplay", "console", "rockstar", "witcher", "cyberpunk"
    ],
    "lipstick": [
        "lipstick", "lipsticks", "lip gloss", "lip tint", "shade", "nykaa",
        "mac", "matte", "cosmetics", "makeup", "beauty", "ruby woo", "maybelline", "sugar"
    ],
    "perfume": [
        "perfume", "perfumes", "fragrance", "cologne", "scent", "eau de parfum",
        "edp", "edt", "deodorant", "mist", "attar", "zara", "plum", "body mist"
    ],
    "accident": [
        "accident", "crash", "collision", "hit", "injury", "activa", "scooter",
        "bike", "damage", "repair", "hospital", "police", "scratched"
    ],
    "food": [
        "food", "hungry", "pizza", "burger", "biryani", "snack", "dinner",
        "lunch", "breakfast", "meal", "eat", "eating", "maggi", "noodles",
        "momo", "momos", "cuisine", "dish", "dishes"
    ],
    "movie": [
        "movie", "movies", "film", "cinema", "theatre", "theater", "show",
        "series", "watch", "watching", "netflix", "prime video", "ott"
    ],
    "laptop": ["laptop", "macbook", "notebook", "thinkpad", "computer", "pc"],
    "lamp": ["lamp", "study lamp", "desk light", "table lamp", "light"],
    "tshirt": ["t-shirt", "tshirt", "tee", "shirt", "clothing", "wear", "roadster"],
    "book": ["book", "books", "novel", "novels", "reading", "author"],
    "work": [
        "work", "meeting", "project", "code", "coding", "backend", "frontend",
        "api", "architecture", "presentation", "office", "task", "deployment"
    ],
}

NEGATIVE_SENTIMENT_INDICATORS: list[str] = [
    "worst purchase", "worst purchases", "worst", "terrible", "waste of money",
    "horrible", "hated", "disappointing", "disappointed", "ruined", "didn't like",
    "did not like", "regret", "awful", "poor quality", "useless", "annoying",
    "very bad", "not good", "expected much more"
]

POSITIVE_SENTIMENT_INDICATORS: list[str] = [
    "best", "loved", "love", "amazing", "great", "excellent", "really happy",
    "satisfied", "favorite", "favourite", "fantastic", "superb", "cute and cozy",
    "genuinely enjoyed", "really liked", "beautiful", "really useful"
]


def analyze_memory_sentiment(memory_text: str) -> dict[str, Any]:
    """
    Extract aspect-aware sentiment and negative warning signals from memory text.
    Preserves conflicting experiences and distinguishes negative, mixed, and positive sentiments.
    """
    text_lower = memory_text.lower()

    negative_matches = [neg for neg in NEGATIVE_SENTIMENT_INDICATORS if neg in text_lower]
    positive_matches = [pos for pos in POSITIVE_SENTIMENT_INDICATORS if pos in text_lower]

    has_negative = len(negative_matches) > 0
    has_positive = len(positive_matches) > 0

    if has_negative and has_positive:
        sentiment = "MIXED"
    elif has_negative:
        sentiment = "NEGATIVE"
    elif has_positive:
        sentiment = "POSITIVE"
    else:
        sentiment = "NEUTRAL"

    return {
        "sentiment": sentiment,
        "is_negative": has_negative,
        "is_positive": has_positive,
        "is_mixed": sentiment == "MIXED",
        "negative_matches": negative_matches,
        "positive_matches": positive_matches,
    }


def passes_concept_filter(
    memory_json: dict[str, Any],
    required_concept: str,
) -> bool:
    """
    Return True only if the memory text contains evidence of the required product/concept.
    Prevents unrelated items (e.g. shoes appearing for bag queries) from leaking into results.
    Supports both predefined canonical categories and arbitrary dynamic concepts.
    """
    if not required_concept:
        return True

    concept_lower = _fold(required_concept.strip())
    aliases = [concept_lower]
    # Check singular/plural variants for arbitrary user concepts
    if concept_lower.endswith("s") and len(concept_lower) > 3:
        aliases.append(concept_lower[:-1])
    else:
        aliases.append(f"{concept_lower}s")

    for key, val_list in CONCEPT_ALIASES.items():
        if concept_lower == key or concept_lower in val_list:
            aliases = list(set(aliases + val_list))
            break

    corpus = _fold(_memory_text_corpus(memory_json))

    for token in aliases:
        pattern = rf"\b{re.escape(token)}\b"
        if re.search(pattern, corpus):
            return True

    logger.debug(
        "[EvidenceChecker] Memory rejected for concept mismatch: required=%s, aliases=%s",
        required_concept,
        aliases,
    )
    return False

NON_CITY_PREPOSITION_TOKENS: set[str] = {
    "the", "a", "an", "my", "our", "this", "that", "me", "here", "there",
    "town", "city", "budget", "morning", "evening", "afternoon", "night",
    "summer", "winter", "spring", "autumn", "front", "terms", "order",
    "addition", "advance", "between", "short", "general", "place", "places",
    "area", "cafe", "cafes", "restaurant", "restaurants", "food", "coffee",
    "hike", "temple", "hotel", "walk", "trip", "tour", "journey", "flight",
    "car", "bus", "train", "mind", "memory", "memories", "detail", "details",
    "hungry", "moon", "pizza", "burger", "breakfast", "dinner", "lunch",
    "manya", "rohan", "work", "project", "code", "architecture", "meeting",
    "peaceful", "quiet", "cheap", "expensive", "best", "good", "relaxing",
    "adventure", "hiking", "nature", "decision", "backend", "frontend",
    "system", "app", "yesterday", "today", "tomorrow", "week", "month",
}


def extract_explicit_city(query: str, known_cities: Optional[dict[str, str]] = None) -> Optional[str]:
    """
    Extract an explicitly requested city from query text.
    1. First checks for recognized canonical cities (e.g. Dehradun, Pune, Goa, Delhi).
    2. If none match, looks for prepositional location syntax: 'in <City>', 'near <City>', 'at <City>', 'around <City>'.
    3. If query itself is a single word (e.g. 'Dehradun'), only accepts if recognized in known cities.
       Arbitrary words (e.g. 'Hungry', 'Moon', 'Pizza', 'Manya') are NEVER treated as cities.
    4. Returns None if no explicit city was requested.
    """
    effective_known: dict[str, str] = dict(known_cities) if known_cities else {}
    for canonical, aliases in CITY_ALIASES.items():
        for alias in aliases:
            if alias not in effective_known:
                effective_known[alias] = canonical.title()

    q_lower = f" {query.lower().strip()} "

    # 1. Recognized canonical cities and aliases
    for alias, canonical in effective_known.items():
        pattern = rf"\b{re.escape(alias)}\b"
        if re.search(pattern, q_lower):
            return canonical

    # 2. Prepositional pattern for explicitly named unknown cities: 'in Chennai', 'near Kolkata'
    match = re.search(r"\b(?:in|near|around|at)\s+([A-Za-z]+)\b", query, re.IGNORECASE)
    if match:
        candidate = match.group(1).strip()
        cand_lower = candidate.lower()
        if cand_lower not in NON_CITY_PREPOSITION_TOKENS:
            if cand_lower in effective_known:
                return effective_known[cand_lower]
            if len(candidate) >= 3:
                return candidate.title()

    # 3. Single-word token (e.g. conversational answer 'Dehradun', 'Goa', 'Pune')
    # CRITICAL: Only match if it is recognized in known cities / aliases.
    # Words like 'Hungry', 'Moon', 'Pizza', 'Manya' are NEVER treated as cities.
    stripped = query.strip()
    if len(stripped.split()) == 1 and stripped.isalpha():
        cand_lower = stripped.lower()
        if cand_lower in effective_known:
            return effective_known[cand_lower]

    return None


def _extract_city_tokens(city_name: str) -> list[str]:
    """Get all lowercase alias tokens for the given canonical city name."""
    city_lower = _fold(city_name)
    for canonical, aliases in CITY_ALIASES.items():
        if city_lower == canonical or city_lower in aliases:
            return aliases
    # Unknown city: just use it directly
    return [city_lower]


def _extract_entity_tokens(entity_type: str) -> list[str]:
    """Get all alias tokens for the given entity type."""
    entity_lower = _fold(entity_type)
    for canonical, aliases in ENTITY_ALIASES.items():
        if entity_lower == canonical or entity_lower in aliases:
            return aliases
    return [entity_lower]


def _memory_text_corpus(memory_json: dict[str, Any]) -> str:
    """Extract all searchable text from a MemoryV1 payload for evidence checks."""
    parts: list[str] = []

    content = memory_json.get("content", {}) or {}
    if isinstance(content, dict):
        for key in ("summary", "clean_text", "raw_text", "user_context"):
            if content.get(key):
                parts.append(str(content[key]))

    entities = memory_json.get("entities", {}) or {}
    if isinstance(entities, dict):
        for key in ("places", "organizations", "people"):
            val = entities.get(key)
            if isinstance(val, list):
                parts.extend([str(v) for v in val])
            elif isinstance(val, str):
                parts.append(val)

    # Also check locations attached to the system section or payload root
    system = memory_json.get("system", {}) or {}
    if system.get("location"):
        parts.append(str(system["location"]))

    return " ".join(parts)


def passes_city_filter(
    memory_json: dict[str, Any],
    required_city: str,
) -> bool:
    """
    Return True only if the memory text contains a reference to the required city.
    
    Prevents memories from other cities appearing in city-specific results.
    Cross-city memories are rejected unless the city filter is empty.
    """
    if not required_city:
        return True

    city_tokens = _extract_city_tokens(required_city)
    corpus = _fold(_memory_text_corpus(memory_json))

    for token in city_tokens:
        if token in corpus:
            return True

    logger.debug(
        "[EvidenceChecker] Memory rejected for city mismatch: required=%s, tokens=%s",
        required_city,
        city_tokens,
    )
    return False


def passes_entity_filter(
    memory_json: dict[str, Any],
    required_entity_type: str,
    similarity_score: float = 0.0,
    high_confidence_threshold: float = 0.80,
) -> bool:
    """
    Return True only if the memory text contains evidence of the required entity type.
    
    A high vector similarity score must NEVER automatically bypass an explicit entity mismatch
    (e.g., a general coffee note or temple visit must not masquerade as a cafe).
    """
    if not required_entity_type:
        return True

    entity_tokens = _extract_entity_tokens(required_entity_type)
    corpus = _fold(_memory_text_corpus(memory_json))

    for token in entity_tokens:
        if token in corpus:
            return True

    logger.debug(
        "[EvidenceChecker] Memory rejected for entity mismatch: required=%s, score=%.3f",
        required_entity_type,
        similarity_score,
    )
    return False


def validate_candidates(
    candidates: list[dict[str, Any]],
    required_city: Optional[str] = None,
    required_entity_type: Optional[str] = None,
    required_concept: Optional[str] = None,
    min_similarity_score: Optional[float] = None,
    center_lat: Optional[float] = None,
    center_lon: Optional[float] = None,
    required_radius_km: Optional[float] = None,
) -> list[dict[str, Any]]:
    """
    Apply calibrated evidence validation gate to candidate memories.
    
    Rejects candidates that:
    1. Have similarity_score below min_similarity_score (defaults to calibrated 0.50).
    2. Do NOT mention the required city in their text corpus (applies to both canonical and unknown requested cities).
    3. Do NOT mention the required entity type AND have low vector similarity.
    4. Do NOT mention the required concept/product (e.g. bags vs shoes) when a concept is required.
    5. Fall outside requested geographic radius when spatial filtering is requested.
    
    Attaches sentiment analysis to accepted candidates and returns only validated candidates with safe aggregate diagnostic logging.
    """
    if min_similarity_score is None:
        from app.config import settings
        min_similarity_score = getattr(settings, "search_evidence_min_score", 0.50)

    validated: list[dict[str, Any]] = []
    total_candidates = len(candidates)
    score_drop_count = 0
    city_drop_count = 0
    entity_drop_count = 0
    concept_drop_count = 0
    radius_drop_count = 0
    scores: list[float] = []

    for candidate in candidates:
        score = float(candidate.get("similarity_score") or candidate.get("score") or 0.0)
        scores.append(score)
        memory_json = candidate.get("memory_json") or candidate.get("memory_payload") or candidate.get("memory") or {}

        # Preserve location metadata attached outside nested payload (e.g. DB memory_locations)
        loc_val = candidate.get("location")
        if loc_val and isinstance(memory_json, dict):
            sys_copy = dict(memory_json.get("system") or {})
            if not sys_copy.get("location"):
                sys_copy["location"] = loc_val
                memory_json = {**memory_json, "system": sys_copy}

        # Gate 1: Calibrated score floor (0.50)
        if score < min_similarity_score:
            score_drop_count += 1
            logger.debug(
                "[EvidenceChecker] Dropping candidate memory_id=%s: score=%.3f < threshold=%.3f",
                candidate.get("memory_id"),
                score,
                min_similarity_score,
            )
            continue

        # Gate 2: City hard filter
        if required_city and not passes_city_filter(memory_json, required_city):
            city_drop_count += 1
            logger.info(
                "[EvidenceChecker] Dropping memory_id=%s: city mismatch (required=%s)",
                candidate.get("memory_id"),
                required_city,
            )
            continue

        # Gate 3: Entity type filter (text-verified for lower-confidence candidates)
        if required_entity_type and not passes_entity_filter(memory_json, required_entity_type, score):
            entity_drop_count += 1
            logger.info(
                "[EvidenceChecker] Dropping memory_id=%s: entity mismatch (required=%s, score=%.3f)",
                candidate.get("memory_id"),
                required_entity_type,
                score,
            )
            continue

        # Gate 3b: Concept / Product filter (prevents shoe memories appearing for bag queries)
        if required_concept and not passes_concept_filter(memory_json, required_concept):
            concept_drop_count += 1
            logger.info(
                "[EvidenceChecker] Dropping memory_id=%s: concept mismatch (required=%s)",
                candidate.get("memory_id"),
                required_concept,
            )
            continue

        # Gate 4: Geographic radius validation (if radius is explicitly requested)
        if required_radius_km is not None and center_lat is not None and center_lon is not None:
            is_verified, dist_meters = verify_geographic_radius(candidate, center_lat, center_lon, required_radius_km)
            if not is_verified:
                radius_drop_count += 1
                logger.info(
                    "[EvidenceChecker] Dropping memory_id=%s: outside radius %s km or missing coordinates (dist=%s)",
                    candidate.get("memory_id"),
                    required_radius_km,
                    dist_meters,
                )
                continue
            candidate["distance_meters"] = dist_meters
            candidate["location_match_type"] = "within_requested_radius"
            candidate["search_radius_km"] = required_radius_km

        # Attach aspect-aware sentiment analysis to the accepted candidate
        raw_text = _memory_text_corpus(memory_json)
        candidate["sentiment_analysis"] = analyze_memory_sentiment(raw_text)

        validated.append(candidate)

    min_s = min(scores) if scores else 0.0
    max_s = max(scores) if scores else 0.0
    avg_s = sum(scores) / len(scores) if scores else 0.0

    logger.info(
        "[EvidenceChecker] Safe Aggregate Diagnostics: total=%d, accepted=%d, "
        "score_range=[min=%.3f, max=%.3f, avg=%.3f], threshold=%.2f, "
        "rejections: score=%d, city=%d, entity=%d, concept=%d, radius=%d (req_city=%s, req_entity=%s, req_concept=%s)",
        total_candidates,
        len(validated),
        min_s,
        max_s,
        avg_s,
        min_similarity_score,
        score_drop_count,
        city_drop_count,
        entity_drop_count,
        concept_drop_count,
        radius_drop_count,
        required_city,
        required_entity_type,
        required_concept,
    )
    return validated



def deduplicate_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Deduplicate candidate memories by memory_id.
    Preserves the highest-scoring candidate among duplicates and maintains rank order.
    """
    seen_ids: set[str] = set()
    deduped: list[dict[str, Any]] = []

    for cand in candidates:
        mid = str(cand.get("memory_id") or "")
        if mid:
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
        deduped.append(cand)

    return deduped


def verify_geographic_radius(
    candidate: dict[str, Any],
    center_lat: float,
    center_lon: float,
    radius_km: float,
) -> tuple[bool, Optional[float]]:
    """
    Geographically verify if candidate coordinates are within radius_km of center coordinates.
    Returns (is_verified, distance_meters).
    
    If candidate has missing or invalid coordinates, returns (False, None).
    Never claims a memory is verified within a radius when coordinates are missing.
    """
    lat = candidate.get("latitude")
    lon = candidate.get("longitude")
    if lat is None or lon is None:
        mem_json = candidate.get("memory_json") or {}
        system = mem_json.get("system", {})
        lat = system.get("latitude")
        lon = system.get("longitude")

    if lat is None or lon is None:
        return False, None

    try:
        import math
        R = 6_371_000.0  # Earth radius in metres
        phi1, phi2 = math.radians(center_lat), math.radians(float(lat))
        dphi = math.radians(float(lat) - center_lat)
        dlambda = math.radians(float(lon) - center_lon)
        a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
        dist_m = 2 * R * math.asin(math.sqrt(a))
        radius_m = radius_km * 1000.0
        return dist_m <= radius_m, round(dist_m, 2)
    except Exception:
        return False, None
