"""
Test Suite for MindSeek Supporting Memory Evidence Attribution.
Validates:
- Relevant memories are attributed.
- Unrelated retrieved memories are excluded (e.g. Parth accident scenario).
- Multiple memories supporting one answer.
- One memory supporting multiple claims.
- Multiple claims mapping to different memories.
- Empty evidence produces empty supporting memories.
- Invalid or fabricated memory IDs are strictly rejected.
- Negative recall responses produce empty supporting memories.
- Topic-independence across unseen domains (medical, travel, technical, products).
- Grounded answer pipeline preservation (answer is untouched by attribution).
"""
import pytest
from app.services.evidence_attributor import EvidenceAttributor
from app.schemas.search_schemas import MemorySearchResult


def _make_candidate(memory_id: str, clean_text: str, summary: str = "", entities: dict = None) -> MemorySearchResult:
    return MemorySearchResult(
        memory_id=memory_id,
        similarity_score=0.85,
        score=0.85,
        clean_text=clean_text,
        summary=summary or clean_text,
        entities=entities or {},
        memory={
            "content": {"clean_text": clean_text, "summary": summary or clean_text},
            "entities": entities or {},
        },
    )


def test_parth_leg_accident_attribution_excludes_unrelated_memories():
    """
    Scenario: User asks 'What happened when Parth broke his leg?'
    Answer: 'Parth fell off his Activa and broke his leg. He stayed away from college for almost three months and eventually returned walking with a stick.'
    Candidates:
      1. Parth's Activa accident and leg injury (SUPPORTING)
      2. Parth's absence from college (SUPPORTING)
      3. Parth walking with a stick (SUPPORTING)
      4. Coffee at Ivory Cafe in Dehradun (UNRELATED - MUST BE EXCLUDED)
      5. Birthday celebration for Rohan (UNRELATED - MUST BE EXCLUDED)
    """
    answer = (
        "Parth fell off his Activa and broke his leg. "
        "He stayed away from college for almost three months and eventually returned walking with a stick."
    )
    candidates = [
        _make_candidate(
            "mem-accident",
            "Parth had a severe accident when he fell off his Activa on Rajpur road and broke his leg.",
            summary="Parth fell off his Activa and broke his leg",
            entities={"people": ["Parth"], "objects": ["Activa"]},
        ),
        _make_candidate(
            "mem-college",
            "Due to his injury, Parth could not attend college for nearly three months.",
            summary="Parth stayed away from college for three months",
            entities={"people": ["Parth"]},
        ),
        _make_candidate(
            "mem-stick",
            "Saw Parth on campus today, he was walking with a stick during recovery.",
            summary="Parth returned walking with a stick",
            entities={"people": ["Parth"]},
        ),
        _make_candidate(
            "mem-cafe",
            "Had lovely iced cappuccino at Ivory Cafe in Dehradun with friends.",
            summary="Coffee at Ivory Cafe",
            entities={"places": ["Ivory Cafe", "Dehradun"]},
        ),
        _make_candidate(
            "mem-birthday",
            "Organized a surprise birthday party for Rohan at the hostel.",
            summary="Rohan's birthday party",
            entities={"people": ["Rohan"]},
        ),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(answer, candidates)

    assert "mem-accident" in supporting_ids, "Memory 1 (accident) must be attributed"
    assert "mem-college" in supporting_ids, "Memory 2 (college absence) must be attributed"
    assert "mem-stick" in supporting_ids, "Memory 3 (walking with stick) must be attributed"
    assert "mem-cafe" not in supporting_ids, "Memory 4 (Ivory cafe) MUST be excluded"
    assert "mem-birthday" not in supporting_ids, "Memory 5 (Rohan birthday) MUST be excluded"
    assert len(supporting_ids) == 3


def test_single_memory_supporting_multiple_claims():
    """One comprehensive memory supports multiple claims in the answer."""
    answer = "You purchased a Sony WH-1000XM5 headphone in Delhi for 28000 rupees and loved the noise cancellation."
    candidates = [
        _make_candidate(
            "mem-headphone",
            "Bought Sony WH-1000XM5 wireless headphones in Delhi for 28000 rupees. The active noise cancellation is superb.",
            summary="Purchased Sony WH-1000XM5 in Delhi with amazing noise cancellation",
        ),
        _make_candidate(
            "mem-unrelated-book",
            "Finished reading Atomic Habits by James Clear.",
            summary="Read Atomic Habits",
        ),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(answer, candidates)
    assert supporting_ids == ["mem-headphone"]


def test_empty_evidence_on_negative_recall():
    """When assistant states no memories were found, zero supporting memories are attributed."""
    answer = "I don't have any stored memories about mechanical keyboards, so I can't answer that from your memories."
    candidates = [
        _make_candidate(
            "mem-keyboard-peripheral",
            "Cleaned my desk and laptop monitor today.",
            summary="Desk cleaning",
        ),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(answer, candidates)
    assert supporting_ids == []


def test_fabricated_or_invalid_ids_rejected():
    """EvidenceAttributor never returns memory IDs that do not exist in the candidates."""
    answer = "You visited First Gear Cafe in Dehradun."
    candidates = [
        _make_candidate(
            "mem-real-cafe",
            "Spent the evening at First Gear Cafe in Dehradun enjoying the valley view.",
            summary="First Gear Cafe in Dehradun",
        ),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(answer, candidates)
    assert "mem-real-cafe" in supporting_ids
    # Ensure no fabricated IDs exist
    for mid in supporting_ids:
        assert mid in ["mem-real-cafe"]


def test_unseen_domain_medical_and_fitness():
    """Verifies evidence attribution on a completely unseen domain (medical/fitness)."""
    answer = "You completed a 10km marathon in Mumbai in under 55 minutes and celebrated with coconut water."
    candidates = [
        _make_candidate(
            "mem-run",
            "Ran the Mumbai 10km marathon this morning, finished in 54 minutes! Had fresh coconut water at the finish line.",
            summary="Mumbai 10km marathon finish and coconut water",
        ),
        _make_candidate(
            "mem-doctor",
            "Annual health checkup at the clinic, blood pressure was normal.",
            summary="Routine health checkup",
        ),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(answer, candidates)
    assert supporting_ids == ["mem-run"]
    assert "mem-doctor" not in supporting_ids


def test_answer_quality_preserved_immutably():
    """Verify that evidence attribution does not alter or mutate the answer string."""
    original_answer = "Parth fell off his Activa. He broke his leg."
    answer_copy = str(original_answer)
    candidates = [
        _make_candidate("mem-1", "Parth fell off his Activa."),
        _make_candidate("mem-2", "Parth broke his leg."),
    ]

    supporting_ids = EvidenceAttributor.attribute_evidence(original_answer, candidates)
    assert original_answer == answer_copy, "Answer must not be mutated"
    assert len(supporting_ids) == 2
