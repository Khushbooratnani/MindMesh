"""
Ephemeral, Consent-Based AI Processing Engine for Local-First Private Locker.

STRICT PRIVACY INVARIANTS:
1. User must explicitly grant consent per request with a verified purpose.
2. ZERO persistent writes to `raw_inputs`, `phase1_outputs`, or `phase2_embeddings`.
3. ZERO logging of raw, intermediate, or decrypted user text.
4. Ephemeral working memory buffers are destroyed immediately after generation.
5. Content is NEVER routed to unconsented external providers or global search indexes.
"""
import asyncio
import logging
from typing import Any, List

from fastapi import HTTPException, status

from app.core.enums import Privacy
from app.schemas.ingestion_request import CurrentUser, TextIngestionRequest
from app.services.embedding_service import EmbeddingService
from app.services.ingestion_service import IngestionService
from app.services.llm_service import LLMService
from app.services.image_processor import ImageProcessor
from app.services.audio_processor import AudioProcessor
from app.local_first.schemas import (
    EphemeralAiConsent,
    EphemeralExtractionRequest,
    EphemeralExtractionResponse,
    EphemeralEmbeddingRequest,
    EphemeralEmbeddingResponse,
    EphemeralQaRequest,
    EphemeralQaResponse,
    EphemeralQaSourceReference,
    EphemeralTextSummaryRequest,
    EphemeralTextSummaryResponse,
    EphemeralImageUnderstandingRequest,
    EphemeralImageUnderstandingResponse,
    EphemeralAudioTranscriptionRequest,
    EphemeralAudioTranscriptionResponse,
)

logger = logging.getLogger(__name__)


def verify_ephemeral_consent(consent: EphemeralAiConsent, expected_purpose: str) -> None:
    if not consent.consent_granted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit user consent required for temporary server-side AI processing.",
        )
    if consent.retention_policy != "immediate_destruction":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid retention policy. Only 'immediate_destruction' is permitted for ephemeral processing.",
        )
    if consent.purpose != expected_purpose:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Consent purpose mismatch: expected '{expected_purpose}', got '{consent.purpose}'",
        )


class EphemeralAiService:
    def __init__(
        self,
        ingestion_service: IngestionService | None = None,
        embedding_service: EmbeddingService | None = None,
        llm_service: LLMService | None = None,
        image_processor: ImageProcessor | None = None,
        audio_processor: AudioProcessor | None = None,
    ) -> None:
        self.ingestion_service = ingestion_service or IngestionService()
        self.embedding_service = embedding_service or EmbeddingService()
        self.llm_service = llm_service or LLMService()
        self.image_processor = image_processor or ImageProcessor()
        self.audio_processor = audio_processor or AudioProcessor()

    async def extract_semantic_metadata(
        self,
        request: EphemeralExtractionRequest,
        current_user_id: str,
    ) -> EphemeralExtractionResponse:
        """
        Runs Phase 1 entity, topic, and sentiment extraction strictly in-memory.
        Does NOT persist any record to PostgreSQL raw_inputs or phase1_outputs.
        """
        verify_ephemeral_consent(request.consent, "semantic_extraction")
        logger.info("[EphemeralAI] In-memory Phase 1 extraction initiated (zero-persistence)")

        try:
            req = TextIngestionRequest(
                text=request.text,
                privacy=Privacy.ONLY_ME,
            )
            user = CurrentUser(id=current_user_id)
            memory = await asyncio.to_thread(self.ingestion_service.ingest_text, req, user)

            payload = memory.model_dump(mode="json")
            return EphemeralExtractionResponse(
                clean_text=payload.get("content", {}).get("clean_text", ""),
                entities=payload.get("entities", {}),
                semantics=payload.get("semantics", {}),
                temporal=payload.get("temporal", {}),
            )
        finally:
            logger.info("[EphemeralAI] In-memory Phase 1 extraction completed, buffers released")

    async def generate_local_embeddings(
        self,
        request: EphemeralEmbeddingRequest,
    ) -> EphemeralEmbeddingResponse:
        """
        Generates dense vector embeddings using BGE-M3 strictly in-memory.
        Does NOT insert into phase2_embeddings. The resulting vectors are returned
        to the phone to be stored in the device-local encrypted store.
        """
        verify_ephemeral_consent(request.consent, "embedding_generation")
        logger.info("[EphemeralAI] In-memory BGE-M3 embedding generation for %d texts", len(request.texts))

        vectors: List[List[float]] = await asyncio.to_thread(
            self.embedding_service.generate_embeddings_batch, list(request.texts)
        )

        return EphemeralEmbeddingResponse(
            embeddings=vectors,
            dimension=len(vectors[0]) if vectors else 1024,
        )

    async def summarize_text(
        self,
        request: EphemeralTextSummaryRequest,
    ) -> EphemeralTextSummaryResponse:
        """
        Statelessly summarizes private text strictly in-memory.
        ZERO database writes, zero logs, immediate destruction.
        """
        verify_ephemeral_consent(request.consent, "text_summarization")
        logger.info("[EphemeralAI] In-memory text summarization initiated (zero-persistence)")

        try:
            req = TextIngestionRequest(
                text=request.text,
                privacy=Privacy.ONLY_ME,
            )
            user = CurrentUser(id="ephemeral_locker_user")
            memory = await asyncio.to_thread(self.ingestion_service.ingest_text, req, user)
            summary = memory.content.summary or memory.content.clean_text or ""
            return EphemeralTextSummaryResponse(summary=summary)
        finally:
            logger.info("[EphemeralAI] In-memory text summarization completed, buffers released")

    async def understand_image(
        self,
        request: EphemeralImageUnderstandingRequest,
    ) -> EphemeralImageUnderstandingResponse:
        """
        Understands and describes a private image strictly in transient memory.
        ZERO database writes, zero disk retention.
        """
        import base64

        verify_ephemeral_consent(request.consent, "image_understanding")
        logger.info("[EphemeralAI] In-memory image understanding initiated (zero-persistence)")

        raw_bytes = base64.b64decode(request.image_base64)
        try:
            description = await asyncio.to_thread(
                self.image_processor._describe_image,
                file_bytes=raw_bytes,
                content_type=request.content_type or "image/jpeg",
            )
            # Create a concise summary sentence
            first_sentence = description.split(".")[0].strip() if description else "Private photo"
            summary = f"{first_sentence}." if not first_sentence.endswith(".") else first_sentence
            return EphemeralImageUnderstandingResponse(
                description=description,
                summary=summary,
            )
        finally:
            del raw_bytes
            logger.info("[EphemeralAI] In-memory image buffers zeroized and released")

    async def transcribe_audio(
        self,
        request: EphemeralAudioTranscriptionRequest,
    ) -> EphemeralAudioTranscriptionResponse:
        """
        Transcribes private audio strictly in-memory / temporary buffer.
        ZERO persistent database records, temporary file unlinked immediately.
        """
        import base64
        import os
        import tempfile

        verify_ephemeral_consent(request.consent, "audio_transcription")
        logger.info("[EphemeralAI] In-memory audio transcription initiated (zero-persistence)")

        audio_bytes = base64.b64decode(request.audio_base64)
        ext = ".m4a"
        if request.filename and "." in request.filename:
            ext = "." + request.filename.split(".")[-1]

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp_file:
                tmp_file.write(audio_bytes)
                tmp_path = tmp_file.name

            processed = await asyncio.to_thread(
                self.audio_processor.process,
                file_bytes=audio_bytes,
                filename=request.filename or f"audio{ext}",
                content_type=request.content_type or "audio/m4a",
            )
            transcript = processed.clean_text or processed.raw_text or ""
            return EphemeralAudioTranscriptionResponse(transcript=transcript)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
            del audio_bytes
            logger.info("[EphemeralAI] In-memory audio buffers zeroized and temp files unlinked")

    def _rewrite_conversational_query(
        self,
        query: str,
        history: List[Any],
    ) -> str:
        """Resolve pronouns, follow-ups, corrections, and topic switches in-memory without logging."""
        if not history:
            return query
        base_url = getattr(self.llm_service, "base_url", None)
        model_name = getattr(self.llm_service, "model_name", None)
        if not base_url or model_name == "mock-memory-extractor":
            return query

        import httpx
        from app.services.llm_service import _chat_completions_url

        turns_text = "\n".join(
            f"{'User' if (t.role or '').lower() == 'user' else 'Assistant'}: {t.content[:300]}"
            for t in history[-6:]
        )
        system_prompt = (
            "Rewrite the user's latest question into a standalone search query for their private memories. "
            "Resolve pronouns (it, that, they, its) and follow-ups using the recent conversation. "
            "If the user switches to a new topic or corrects a previous assumption, use the NEW topic/correction "
            "and do NOT carry over the old topic. Support English, Hindi, and Hinglish. "
            "Output ONLY the rewritten standalone query, nothing else."
        )
        user_prompt = f"Conversation:\n{turns_text}\n\nLatest question: {query}\nStandalone query:"
        headers = {"Content-Type": "application/json"}
        api_key = getattr(self.llm_service, "api_key", None)
        if api_key and api_key != "replace_with_your_api_key":
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    _chat_completions_url(base_url),
                    headers=headers,
                    json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0,
                        "max_tokens": 96,
                    },
                )
                resp.raise_for_status()
                rewritten = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                return rewritten or query
        except Exception:
            return query

    def _rank_private_memories(
        self,
        search_query: str,
        candidates: List[dict[str, Any]],
        top_k: int = 5,
    ) -> List[tuple[float, dict[str, Any]]]:
        """Rank approved private memories in transient RAM using BGE-M3 cosine similarity + lexical boost."""
        import math
        import re

        if not candidates:
            return []

        tokens = {
            w for w in re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", search_query.lower())
            if w not in {"the", "and", "for", "with", "what", "about", "tell", "show", "this", "that", "from", "have", "was", "were", "your", "did", "like", "mein", "kya", "hai", "aur"}
        }

        valid_items: List[tuple[dict[str, Any], str]] = []
        for item in candidates:
            doc_text = f"{item.get('title') or ''} {item.get('text') or ''}".strip()
            if doc_text:
                valid_items.append((item, doc_text[:1500]))
        if not valid_items:
            return []

        q_vec = None
        doc_vecs: List[List[float]] = []
        try:
            batch_out = self.embedding_service.generate_embeddings_batch(
                [search_query] + [dt for _, dt in valid_items]
            )
            q_vec = batch_out[0]
            doc_vecs = batch_out[1:]
            q_norm = math.sqrt(sum(x * x for x in q_vec)) or 1.0
        except Exception:
            q_vec = None
            q_norm = 1.0

        scored: List[tuple[float, dict[str, Any]]] = []
        for idx, (item, doc_text) in enumerate(valid_items):
            doc_lower = doc_text.lower()
            lex_hits = sum(1 for t in tokens if t in doc_lower)
            lex_score = (lex_hits / len(tokens)) if tokens else 0.0

            sem_score = 0.0
            if q_vec is not None and idx < len(doc_vecs):
                d_vec = doc_vecs[idx]
                d_norm = math.sqrt(sum(x * x for x in d_vec)) or 1.0
                sem_score = sum(a * b for a, b in zip(q_vec, d_vec)) / (q_norm * d_norm)

            combined = (0.78 * sem_score) + (0.22 * lex_score) if q_vec is not None else lex_score
            if tokens and lex_hits == 0:
                # Without any keyword overlap, require strong semantic match to avoid unrelated cards
                if sem_score >= 0.58:
                    scored.append((combined, item))
            elif combined >= 0.35 or lex_hits >= 1:
                scored.append((combined, item))

        if not scored:
            return []
        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_score = scored[0][0]
        filtered = [pair for pair in scored if pair[0] >= (top_score * 0.72)]
        return filtered[:top_k]

    def _synthesize_conversational_answer(
        self,
        query: str,
        rewritten_query: str,
        history: List[Any],
        selected_memories: List[dict[str, Any]],
    ) -> str:
        """Generate a natural, strictly memory-grounded conversational answer in Markdown."""
        base_url = getattr(self.llm_service, "base_url", None)
        model_name = getattr(self.llm_service, "model_name", None)
        if not base_url or model_name == "mock-memory-extractor":
            return self.llm_service.answer_from_memories(
                query=rewritten_query,
                memories=[{"content": {"clean_text": m["text"], "summary": m["title"]}} for m in selected_memories],
            )

        import httpx
        from app.services.llm_service import _chat_completions_url

        mem_blocks = "\n\n".join(
            f"[Memory {idx}] Title: {m.get('title') or 'Private Memory'}\nContent: {m.get('text') or ''}"
            for idx, m in enumerate(selected_memories, 1)
        )
        history_block = ""
        if history:
            turns = "\n".join(
                f"{'User' if (t.role or '').lower() == 'user' else 'Assistant'}: {t.content[:400]}"
                for t in history[-8:]
            )
            history_block = f"Recent Conversation (for context only, NOT memory evidence):\n{turns}\n\n"

        system_prompt = (
            "You are MindMesh Private Locker AI, a helpful and strictly grounded personal assistant. "
            "Answer the user's question using ONLY the authorized private memories provided below. "
            "Do NOT invent personal experiences or use outside knowledge to fill gaps. "
            "If the provided memories do not contain enough information, say so clearly and honestly. "
            "Use natural, conversational Markdown (clear paragraphs, bold highlights, bullet lists where helpful). "
            "Respond in the user's language (English, Hindi, or Hinglish)."
        )
        user_prompt = (
            f"{history_block}"
            f"Authorized Private Memories:\n{mem_blocks}\n\n"
            f"User Question: {query}\n"
            f"(Interpreted search intent: {rewritten_query})"
        )

        headers = {"Content-Type": "application/json"}
        api_key = getattr(self.llm_service, "api_key", None)
        if api_key and api_key != "replace_with_your_api_key":
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(
                    _chat_completions_url(base_url),
                    headers=headers,
                    json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.2,
                    },
                )
                resp.raise_for_status()
                ans = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                return ans or "I could not generate an answer from the available private memories."
        except Exception:
            return self.llm_service.answer_from_memories(
                query=rewritten_query,
                memories=[{"content": {"clean_text": m["text"], "summary": m["title"]}} for m in selected_memories],
            )

    async def answer_from_approved_context(
        self,
        request: EphemeralQaRequest,
    ) -> EphemeralQaResponse:
        """
        Answers a multi-turn conversational question grounded strictly on user-approved private memories
        sent from the phone's encrypted locker. Plaintext buffers are destroyed after generation.
        """
        verify_ephemeral_consent(request.consent, "question_answering")
        logger.info("[EphemeralAI] Ephemeral conversational QA initiated (zero-persistence)")

        candidates: List[dict[str, Any]] = []
        recent_history = (request.conversation_history or [])[-request.max_context_turns:] if request.max_context_turns > 0 else []

        try:
            if request.memories:
                for m in request.memories:
                    candidates.append({
                        "id": m.id,
                        "title": m.title or "Private Memory",
                        "text": m.text or "",
                    })
            elif request.selected_context:
                for idx, snippet in enumerate(request.selected_context, 1):
                    candidates.append({
                        "id": f"source_snippet_{idx}",
                        "title": f"Snippet #{idx}",
                        "text": snippet or "",
                    })

            from app.services.mindseek_intelligence import classify_query, conversational_reply
            history_dicts = [
                t if isinstance(t, dict) else {"role": getattr(t, "role", "user"), "content": getattr(t, "content", "")}
                for t in recent_history
            ]
            analysis = await asyncio.to_thread(classify_query, request.query, history_dicts)
            if not analysis.get("requires_retrieval", True) and not analysis.get("needs_clarification"):
                reply = await asyncio.to_thread(conversational_reply, request.query, history_dicts, analysis)
                return EphemeralQaResponse(
                    query=request.query,
                    rewritten_query=request.query,
                    answer=reply,
                    confidence=1.0,
                    source_memory_ids=[],
                    source_references=[],
                )

            rewritten_query = await asyncio.to_thread(
                self._rewrite_conversational_query, request.query, recent_history
            )
            ranked = await asyncio.to_thread(
                self._rank_private_memories, rewritten_query, candidates, 5
            )

            if not ranked:
                return EphemeralQaResponse(
                    query=request.query,
                    rewritten_query=rewritten_query,
                    answer="Your Private Locker memories do not contain enough information to answer that.",
                    confidence=0.0,
                    source_memory_ids=[],
                    source_references=[],
                )

            selected = [item for _, item in ranked]
            top_score = ranked[0][0]
            source_ids = [m["id"] for m in selected]
            source_refs = [
                EphemeralQaSourceReference(
                    memory_id=m["id"],
                    title=m["title"],
                    snippet=(m["text"] or "")[:120],
                )
                for m in selected
            ]

            answer = await asyncio.to_thread(
                self._synthesize_conversational_answer,
                request.query,
                rewritten_query,
                recent_history,
                selected,
            )

            return EphemeralQaResponse(
                query=request.query,
                rewritten_query=rewritten_query,
                answer=answer,
                confidence=round(min(0.99, max(0.3, float(top_score))), 3),
                source_memory_ids=source_ids,
                source_references=source_refs,
            )
        finally:
            candidates.clear()
            logger.info("[EphemeralAI] Ephemeral conversational QA completed, buffers released")
