"""
Evidence Attributor for MindMesh Conversational Search.
Performs topic-independent, generic evidence attribution to identify which retrieved
memories genuinely provide factual support for the generated grounded answer.

CRITICAL ARCHITECTURAL GUARANTEE:
Executed strictly AFTER answer generation, preserving answer quality and retrieval pipeline integrity.
Never filters candidates before answer generation, and never fabricates memory IDs.
"""
import json
import logging
import re
import unicodedata
from typing import Any, List, Optional, Set

logger = logging.getLogger(__name__)

# Common English stopwords and conversational fillers to exclude from factual claims
COMMON_STOPWORDS: Set[str] = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
    "aren't", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both",
    "but", "by", "can", "can't", "cannot", "could", "couldn't", "did", "didn't", "do", "does",
    "doesn't", "doing", "don't", "down", "during", "each", "few", "for", "from", "further", "had",
    "hadn't", "has", "hasn't", "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her",
    "here", "here's", "hers", "herself", "him", "himself", "his", "how", "how's", "i", "i'd",
    "i'll", "i'm", "i've", "if", "in", "into", "is", "isn't", "it", "it's", "its", "itself", "let's",
    "me", "more", "most", "mustn't", "my", "myself", "no", "nor", "not", "of", "off", "on", "once",
    "only", "or", "other", "ought", "our", "ours", "ourselves", "out", "over", "own", "same",
    "shan't", "she", "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such",
    "than", "that", "that's", "the", "their", "theirs", "them", "themselves", "then", "there",
    "there's", "these", "they", "they'd", "they'll", "they're", "they've", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "wasn't", "we", "we'd",
    "we'll", "we're", "we've", "were", "weren't", "what", "what's", "when", "when's", "where",
    "where's", "which", "while", "who", "who's", "whom", "why", "why's", "with", "won't", "would",
    "wouldn't", "you", "you'd", "you'll", "you're", "you've", "your", "yours", "yourself", "yourselves",
    # Conversational RAG fillers
    "based", "stored", "memories", "memory", "according", "records", "found", "find",
    "mentioned", "mentions", "indicates", "shows", "notes", "reflects",
}

NEGATIVE_RECALL_PATTERNS: list[str] = [
    "don't have any stored memories",
    "do not have any stored memories",
    "no stored memories",
    "no matching personal memories",
    "no matching memories",
    "cannot find any record",
    "could not find any record",
    "no direct answer generated",
    "i couldn't find any memories",
    "i don't recall any",
    "i do not recall any",
]


def _normalize_text(text: str) -> str:
    """Normalize text to lowercase NFKD with punctuation stripped."""
    if not text:
        return ""
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(ch)
    )
    return re.sub(r"[^a-z0-9\s]", " ", folded)


def _extract_memory_corpus(candidate: Any) -> str:
    """Extract complete textual evidence corpus from a candidate memory result."""
    parts: list[str] = []

    # Direct attributes on MemorySearchResult
    for attr in ("clean_text", "summary", "user_context"):
        val = getattr(candidate, attr, None)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
        elif isinstance(candidate, dict) and candidate.get(attr):
            parts.append(str(candidate[attr]).strip())

    # Nested memory dict payload
    raw_mem = getattr(candidate, "memory", None)
    if isinstance(raw_mem, dict):
        content = raw_mem.get("content", {})
        if isinstance(content, dict):
            for k in ("clean_text", "summary", "raw_text", "description"):
                if content.get(k):
                    parts.append(str(content[k]).strip())
        user_ctx = raw_mem.get("user_context")
        if user_ctx:
            parts.append(str(user_ctx).strip())
        entities = raw_mem.get("entities", {})
        if isinstance(entities, dict):
            for k, ev in entities.items():
                if isinstance(ev, list):
                    parts.extend(str(item) for item in ev if item)
                elif ev:
                    parts.append(str(ev))
        system = raw_mem.get("system", {})
        if isinstance(system, dict) and system.get("title"):
            parts.append(str(system["title"]))

    # Additional entities on candidate
    candidate_entities = getattr(candidate, "entities", None)
    if isinstance(candidate_entities, dict):
        for k, ev in candidate_entities.items():
            if isinstance(ev, list):
                parts.extend(str(item) for item in ev if item)
            elif ev:
                parts.append(str(ev))

    return " ".join(parts)


def _split_into_claims(text: str) -> list[str]:
    """Break answer text into constituent factual sentences or bullet claims."""
    # Split on sentence boundaries, newlines, bullet points, or semicolons
    raw_clauses = re.split(r"(?<=[.!?])\s+|\n+|;\s*|[•\-*]\s+", text)
    clean_claims: list[str] = []
    for clause in raw_clauses:
        c = clause.strip()
        if len(c) < 5:
            continue
        # Drop conversational boilerplate
        lowered = c.lower()
        if lowered.startswith(("based on your", "according to your", "here are", "here is", "i found", "let me know")):
            continue
        clean_claims.append(c)
    return clean_claims


class EvidenceAttributor:
    """
    Generic, domain-agnostic evidence attribution engine.
    Ensures that only memories genuinely supporting the generated answer are returned.
    """

    @classmethod
    def attribute_evidence(
        cls,
        answer: str,
        candidates: list[Any],
        llm_service: Optional[Any] = None,
    ) -> list[str]:
        """
        Identify and validate memory IDs from candidates that genuinely support answer.
        
        Guarantees:
        1. Always executed AFTER answer generation.
        2. Never rewrites or alters the answer.
        3. Strictly validates IDs against candidates (zero hallucinated/unauthorized IDs).
        4. Excludes irrelevant retrieved candidates even with high retrieval scores.
        5. Returns empty list if answer expresses lack of knowledge or no memories support claims.
        """
        if not answer or not candidates:
            return []

        # 1. Check for negative recall / lack of knowledge answer
        norm_answer = _normalize_text(answer)
        for neg_pat in NEGATIVE_RECALL_PATTERNS:
            if neg_pat in norm_answer:
                logger.info("[EvidenceAttributor] Answer expresses negative recall / no memories found. Attributing 0 memories.")
                return []

        # Authorized candidate ID universe
        valid_candidate_map: dict[str, Any] = {}
        candidate_corpora: dict[str, str] = {}
        for c in candidates:
            m_id = getattr(c, "memory_id", None) or (c.get("memory_id") if isinstance(c, dict) else None)
            if m_id:
                m_id_str = str(m_id)
                valid_candidate_map[m_id_str] = c
                candidate_corpora[m_id_str] = _normalize_text(_extract_memory_corpus(c))

        if not valid_candidate_map:
            return []

        # 2. Try Structured LLM Attribution if an LLM service is available
        llm_attributed_ids: Optional[list[str]] = None
        if llm_service and getattr(llm_service, "base_url", None):
            try:
                llm_attributed_ids = cls._llm_attribute_claims(
                    answer=answer,
                    valid_candidates=valid_candidate_map,
                    llm_service=llm_service,
                )
            except Exception as e:
                logger.warning("[EvidenceAttributor] LLM attribution failed, falling back to semantic matching: %s", e)

        # If LLM returned valid IDs, validate and cross-check them
        if llm_attributed_ids is not None:
            validated: list[str] = []
            for mid in llm_attributed_ids:
                if mid in valid_candidate_map:
                    # Sanity check: verify memory has non-zero lexical/semantic connection to answer
                    mem_corpus = candidate_corpora.get(mid, "")
                    if cls._has_substantive_overlap(norm_answer, mem_corpus):
                        if mid not in validated:
                            validated.append(mid)
                    else:
                        logger.warning(
                            "[EvidenceAttributor] LLM cited memory_id=%s, but corpus has no overlap with answer. Excluded.",
                            mid,
                        )
            if validated:
                logger.info("[EvidenceAttributor] Successfully attributed %d memories via LLM verification.", len(validated))
                return validated

        # 3. Deterministic High-Precision Semantic Claim Alignment (Tier 1)
        semantic_attributed = cls._semantic_claim_alignment(
            answer=answer,
            candidate_corpora=candidate_corpora,
        )

        logger.info(
            "[EvidenceAttributor] Attributed %d supporting memories from %d candidates via semantic claim alignment.",
            len(semantic_attributed),
            len(valid_candidate_map),
        )
        return semantic_attributed

    @classmethod
    def _semantic_claim_alignment(
        cls,
        answer: str,
        candidate_corpora: dict[str, str],
    ) -> list[str]:
        """
        Extract claims from answer and match them against candidate memory corpora.
        Returns ordered list of memory IDs that support at least one specific claim.
        """
        claims = _split_into_claims(answer)
        if not claims:
            # Fall back to treating entire answer as one claim
            claims = [answer]

        supporting_ids: list[str] = []

        for mid, corpus in candidate_corpora.items():
            if not corpus.strip():
                continue

            corpus_tokens = set(corpus.split())

            for claim in claims:
                claim_norm = _normalize_text(claim)
                claim_tokens = [
                    t for t in claim_norm.split()
                    if len(t) >= 3 and t not in COMMON_STOPWORDS
                ]

                if not claim_tokens:
                    continue

                # Check token overlap
                matched_tokens = [t for t in claim_tokens if t in corpus_tokens]
                match_count = len(matched_tokens)
                overlap_ratio = match_count / len(claim_tokens)

                # Check n-gram / phrase matches (e.g. "broke his leg", "fell off", "blue tokai")
                phrase_match = False
                for n in (2, 3):
                    for i in range(len(claim_tokens) - n + 1):
                        ngram = " ".join(claim_tokens[i:i+n])
                        if ngram in corpus:
                            phrase_match = True
                            break
                    if phrase_match:
                        break

                # Support Criteria:
                # 1. Phrase match of 2+ words, OR
                # 2. Overlap ratio >= 0.35 with at least 2 distinct content words, OR
                # 3. For short claims (<= 3 words), matching at least 2 words or 50%
                is_supported = (
                    phrase_match
                    or (overlap_ratio >= 0.35 and match_count >= 2)
                    or (len(claim_tokens) <= 3 and match_count >= 1 and overlap_ratio >= 0.5)
                    or match_count >= 3
                )

                if is_supported:
                    if mid not in supporting_ids:
                        supporting_ids.append(mid)
                    break

        return supporting_ids

    @classmethod
    def _has_substantive_overlap(cls, norm_answer: str, norm_corpus: str) -> bool:
        """Verify candidate memory shares substantive factual content with answer."""
        if not norm_corpus:
            return False
        ans_tokens = {
            t for t in norm_answer.split()
            if len(t) >= 3 and t not in COMMON_STOPWORDS
        }
        corp_tokens = set(norm_corpus.split())
        shared = ans_tokens.intersection(corp_tokens)
        return len(shared) >= 1

    @classmethod
    def _llm_attribute_claims(
        cls,
        answer: str,
        valid_candidates: dict[str, Any],
        llm_service: Any,
    ) -> Optional[list[str]]:
        """
        Query LLM to attribute factual claims in answer to specific memory IDs.
        Uses low temperature and returns validated ID list.
        """
        import httpx

        candidates_data = []
        for mid, cand in valid_candidates.items():
            summary = getattr(cand, "summary", "") or (cand.get("summary") if isinstance(cand, dict) else "")
            clean = getattr(cand, "clean_text", "") or (cand.get("clean_text") if isinstance(cand, dict) else "")
            candidates_data.append({
                "memory_id": mid,
                "text": (summary or clean)[:300],
            })

        system_prompt = (
            "You are an Evidence Attribution Engine. Given a Generated Answer and a list of Candidate Memories, "
            "identify which Memory IDs directly provide factual evidence for statements made in the Answer.\n"
            "RULES:\n"
            "1. Only include a memory_id if the memory text directly supports a fact in the answer.\n"
            "2. Exclude memories that are merely similar in topic but not mentioned or utilized in the answer.\n"
            "3. If no candidate memory supports the answer, return an empty list.\n"
            "4. Respond with strictly valid JSON only: {\"supporting_memory_ids\": [\"id1\", \"id2\"]}"
        )

        user_prompt = (
            f"Generated Answer:\n{answer}\n\n"
            f"Candidate Memories:\n{json.dumps(candidates_data, indent=2)}\n\n"
            "JSON Response:"
        )

        headers = {"Content-Type": "application/json"}
        api_key = getattr(llm_service, "api_key", None)
        if api_key and api_key != "replace_with_your_api_key":
            headers["Authorization"] = f"Bearer {api_key}"

        base_url = llm_service.base_url.rstrip("/")
        chat_url = f"{base_url}/chat/completions" if not base_url.endswith("/chat/completions") else base_url

        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                chat_url,
                headers=headers,
                json={
                    "model": getattr(llm_service, "model_name", "Qwen/Qwen2.5-7B-Instruct"),
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.0,
                },
            )
            if resp.status_code == 200:
                raw_content = resp.json()["choices"][0]["message"]["content"].strip()
                # Parse JSON block
                json_match = re.search(r"\{.*\}", raw_content, re.DOTALL)
                if json_match:
                    parsed = json.loads(json_match.group(0))
                    ids = parsed.get("supporting_memory_ids")
                    if isinstance(ids, list):
                        return [str(x) for x in ids if str(x) in valid_candidates]

        return None
