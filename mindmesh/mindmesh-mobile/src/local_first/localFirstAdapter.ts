/**
 * Local-First Private Locker Adapter.
 * Bridges mobile UI with:
 * 1. Isolated authentication database API (/api/v2/locker-auth)
 * 2. Device Key Manager (DEK generation and wrapping)
 * 3. Local Encrypted Storage (AES-256-GCM local storage and local vector search)
 * 4. Consented Ephemeral AI processing (/api/v2/ephemeral-ai)
 */

import { getApiUrl } from '../config/apiConfig';
import { authService } from '../auth/authService';
import {
  DecryptedLocalMemory,
  EphemeralAiConsent,
  LocalFirstLockerStatus,
  LocalSearchResult,
  EncryptedBackupArchive,
} from './types';
import { deviceKeyManager } from './deviceKeyManager';
import { localEncryptedStorage } from './localEncryptedStorage';

export class LocalFirstAdapter {
  /**
   * Fetches the local-first locker status from the isolated auth database.
   */
  async checkStatus(): Promise<LocalFirstLockerStatus> {
    const headers = await authService.getLockerHeaders();
    const res = await fetch(getApiUrl('/api/v2/locker-auth/status'), {
      method: 'GET',
      headers,
    });
    if (!res.ok) {
      if (res.status === 404) {
        return { has_locker: false, exists: false, locked_out: false, status: 'locked' };
      }
      throw new Error(`Failed to check local locker status: ${res.statusText}`);
    }
    const data = await res.json();
    return {
      has_locker: data.has_locker,
      exists: data.exists,
      locked_out: data.locked_out,
      status: deviceKeyManager.isUnlocked() ? 'unlocked' : 'locked',
    };
  }

  /**
   * Registers a new local-first locker on the separate auth database and initializes local DEK.
   */
  async createLocker(password: string): Promise<{ recoveryKey: string }> {
    const headers = await authService.getLockerHeaders();
    // 1. Initialize local key envelope
    await deviceKeyManager.initializeNewLockerKey(password);

    // 2. Register verifier in isolated auth database
    const res = await fetch(getApiUrl('/api/v2/locker-auth/register'), {
      method: 'POST',
      headers,
      body: JSON.stringify({ password }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Locker registration failed on auth server.');
    }

    const data = await res.json();
    return { recoveryKey: data.recovery_key };
  }

  /**
   * Unlocks both the server authentication session and the local encryption key.
   */
  async unlock(password: string): Promise<{ token: string; expires_in_seconds: number }> {
    const headers = await authService.getLockerHeaders();
    const res = await fetch(getApiUrl('/api/v2/locker-auth/unlock'), {
      method: 'POST',
      headers,
      body: JSON.stringify({ password }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Failed to unlock locker.');
    }

    const data = await res.json();

    // If local key is not yet initialized or locked, unlock local envelope safely
    if (!deviceKeyManager.isUnlocked()) {
      try {
        await deviceKeyManager.unlockWithPassword(password);
      } catch (keyErr) {
        // Only if no envelope exists yet on device, initialize with this verified password
        console.log('[LocalFirstAdapter] No local envelope found, initializing key with verified password');
        await deviceKeyManager.initializeNewLockerKey(password);
      }
    }

    return data;
  }

  /**
   * Locks the locker on both the server and locally zeroizes memory keys.
   */
  async lock(): Promise<void> {
    try {
      const headers = await authService.getLockerHeaders();
      await fetch(getApiUrl('/api/v2/locker-auth/lock'), {
        method: 'POST',
        headers,
      });
    } catch (e) {
      console.warn('Server lock notification failed, locking local store anyway:', e);
    } finally {
      deviceKeyManager.lockLocker();
    }
  }

  /**
   * Saves a private memory locally.
   * If consent is granted, runs temporary server-side semantic extraction without persistence.
   */
  async savePrivateMemory(params: {
    id: string;
    text: string;
    title?: string;
    mediaUri?: string;
    mediaType?: 'text' | 'image' | 'audio';
    aiSummary?: string;
    transcript?: string;
    consent?: EphemeralAiConsent;
  }): Promise<DecryptedLocalMemory> {
    if (!deviceKeyManager.isUnlocked()) {
      throw new Error('Locker is locked. Unlock to save private memories.');
    }

    let entities: Record<string, any> = {};
    let semantics: Record<string, any> = {};
    let embedding: number[] | undefined;
    let aiSummary = params.aiSummary;
    let transcript = params.transcript;

    // Optional ephemeral AI processing with verified consent
    if (params.consent && params.consent.consent_granted) {
      const headers = await authService.getLockerHeaders();
      try {
        if (params.consent.purpose === 'semantic_extraction') {
          // Ephemeral Phase 1 extraction
          const extRes = await fetch(getApiUrl('/api/v2/ephemeral-ai/extract'), {
            method: 'POST',
            headers,
            body: JSON.stringify({
              consent: params.consent,
              text: params.text,
            }),
          });
          if (extRes.ok) {
            const extData = await extRes.json();
            entities = extData.entities || {};
            semantics = extData.semantics || {};
          }
        }

        // Ephemeral BGE-M3 embedding for local search
        const embedRes = await fetch(getApiUrl('/api/v2/ephemeral-ai/embed'), {
          method: 'POST',
          headers,
          body: JSON.stringify({
            consent: { ...params.consent, purpose: 'embedding_generation' },
            texts: [params.text],
          }),
        });
        if (embedRes.ok) {
          const embedData = await embedRes.json();
          if (embedData.embeddings && embedData.embeddings.length > 0) {
            embedding = embedData.embeddings[0];
          }
        }
      } catch (aiErr) {
        console.warn('Ephemeral AI processing skipped or failed, saving memory locally:', aiErr);
      }
    }

    await localEncryptedStorage.saveMemory({
      id: params.id,
      text: params.text,
      title: params.title,
      entities,
      semantics,
      localEmbedding: embedding,
      mediaUri: params.mediaUri,
      mediaType: params.mediaType,
      aiSummary,
      transcript,
    });

    const saved = await localEncryptedStorage.getMemory(params.id);
    if (!saved) throw new Error('Failed to retrieve freshly written local memory');
    return saved;
  }

  /**
   * Statelessly summarizes private text via server LLM under explicit user consent.
   */
  async summarizeText(text: string, consent: EphemeralAiConsent): Promise<string> {
    const headers = await authService.getLockerHeaders();
    const res = await fetch(getApiUrl('/api/v2/ephemeral-ai/summarize-text'), {
      method: 'POST',
      headers,
      body: JSON.stringify({
        consent,
        text,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Ephemeral text summarization failed');
    }
    const data = await res.json();
    return data.summary;
  }

  /**
   * Understands and describes a private photo in-memory under explicit user consent.
   */
  async understandImage(
    imageBase64: string,
    consent: EphemeralAiConsent,
    filename = 'photo.jpg',
    contentType = 'image/jpeg'
  ): Promise<{ description: string; summary: string }> {
    const headers = await authService.getLockerHeaders();
    const res = await fetch(getApiUrl('/api/v2/ephemeral-ai/understand-image'), {
      method: 'POST',
      headers,
      body: JSON.stringify({
        consent,
        image_base64: imageBase64,
        filename,
        content_type: contentType,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Ephemeral image understanding failed');
    }
    return await res.json();
  }

  /**
   * Transcribes private audio voice memo via Whisper under explicit user consent.
   */
  async transcribeAudio(
    audioBase64: string,
    consent: EphemeralAiConsent,
    filename = 'voice.m4a',
    contentType = 'audio/m4a'
  ): Promise<string> {
    const headers = await authService.getLockerHeaders();
    const res = await fetch(getApiUrl('/api/v2/ephemeral-ai/transcribe-audio'), {
      method: 'POST',
      headers,
      body: JSON.stringify({
        consent,
        audio_base64: audioBase64,
        filename,
        content_type: contentType,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Ephemeral audio transcription failed');
    }
    const data = await res.json();
    return data.transcript;
  }

  /**
   * Grounded conversational Q&A over selected private memories with citations and multi-turn context.
   */
  async answerQuestion(
    query: string,
    memories: DecryptedLocalMemory[],
    consent: EphemeralAiConsent,
    conversationHistory: Array<{ role: 'user' | 'assistant'; content: string; timestamp?: string }> = [],
    signal?: AbortSignal
  ): Promise<{
    answer: string;
    rewrittenQuery?: string;
    needsClarification?: boolean;
    clarificationQuestion?: string;
    sourceMemoryIds: string[];
    sourceReferences: Array<{ memory_id: string; title?: string; snippet: string }>;
  }> {
    const headers = await authService.getLockerHeaders();
    const formattedMemories = memories.map((m) => ({
      id: m.id,
      title: m.title || 'Private Memory',
      text: m.text,
    }));

    const res = await fetch(getApiUrl('/api/v2/ephemeral-ai/qa'), {
      method: 'POST',
      headers,
      signal,
      body: JSON.stringify({
        consent,
        query,
        memories: formattedMemories,
        conversation_history: conversationHistory.slice(-8),
        max_context_turns: 8,
      }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Ephemeral question answering failed');
    }

    const data = await res.json();
    return {
      answer: data.answer,
      rewrittenQuery: data.rewritten_query,
      needsClarification: data.needs_clarification,
      clarificationQuestion: data.clarification_question,
      sourceMemoryIds: data.source_memory_ids || [],
      sourceReferences: data.source_references || [],
    };
  }

  /**
   * Updates an existing decrypted private memory (e.g. after generating AI summary or transcript).
   */
  async updatePrivateMemory(
    id: string,
    updates: Partial<DecryptedLocalMemory>
  ): Promise<DecryptedLocalMemory> {
    const existing = await localEncryptedStorage.getMemory(id);
    if (!existing) {
      throw new Error(`Private memory ${id} not found.`);
    }

    const updated = await localEncryptedStorage.saveMemory({
      id: existing.id,
      text: updates.text !== undefined ? updates.text : existing.text,
      title: updates.title !== undefined ? updates.title : existing.title,
      entities: updates.entities !== undefined ? updates.entities : existing.entities,
      semantics: updates.semantics !== undefined ? updates.semantics : existing.semantics,
      localEmbedding: updates.localEmbedding !== undefined ? updates.localEmbedding : existing.localEmbedding,
      mediaUri: updates.mediaUri !== undefined ? updates.mediaUri : existing.mediaUri,
      mediaType: updates.mediaType !== undefined ? updates.mediaType : existing.mediaType,
      aiSummary: updates.aiSummary !== undefined ? updates.aiSummary : existing.aiSummary,
      transcript: updates.transcript !== undefined ? updates.transcript : existing.transcript,
    });

    const refreshed = await localEncryptedStorage.getMemory(id);
    if (!refreshed) throw new Error('Failed to retrieve updated private memory');
    return refreshed;
  }

  /**
   * Retrieves all local private memories.
   */
  async listPrivateMemories(): Promise<DecryptedLocalMemory[]> {
    return await localEncryptedStorage.listMemories();
  }

  /**
   * Searches local private memories using local vector similarity or textual fallback.
   */
  async searchPrivateMemories(query: string, consent?: EphemeralAiConsent): Promise<LocalSearchResult[]> {
    if (!deviceKeyManager.isUnlocked()) {
      throw new Error('Locker is locked. Unlock to search private memories.');
    }

    let queryVector: number[] | null = null;
    if (consent && consent.consent_granted) {
      try {
        const headers = await authService.getLockerHeaders();
        const res = await fetch(getApiUrl('/api/v2/ephemeral-ai/embed'), {
          method: 'POST',
          headers,
          body: JSON.stringify({
            consent,
            texts: [query],
          }),
        });
        if (res.ok) {
          const data = await res.json();
          queryVector = data.embeddings[0];
        }
      } catch (e) {
        console.warn('Ephemeral query embedding failed, falling back to local text matching:', e);
      }
    }

    if (queryVector) {
      return await localEncryptedStorage.searchMemories(queryVector);
    }

    // Textual fallback matching if embedding unavailable
    const all = await localEncryptedStorage.listMemories();
    const lowered = query.toLowerCase();
    const matched = all
      .filter(m => m.text.toLowerCase().includes(lowered) || m.title.toLowerCase().includes(lowered))
      .map(m => ({ memory: m, similarityScore: 1.0 }));
    return matched;
  }

  /**
   * Deletes a local memory.
   */
  async deletePrivateMemory(id: string): Promise<boolean> {
    return await localEncryptedStorage.deleteMemory(id);
  }

  /**
   * Exports an encrypted backup of all local private memories.
   */
  async exportBackup(backupPassphrase: string): Promise<EncryptedBackupArchive> {
    const records = localEncryptedStorage.getAllEncryptedRecords();
    const serialized = JSON.stringify(records);
    return await deviceKeyManager.exportEncryptedBackup(serialized, backupPassphrase);
  }

  /**
   * Imports and restores memories from an encrypted backup archive.
   */
  async importBackup(backup: EncryptedBackupArchive, backupPassphrase: string): Promise<number> {
    const decryptedJson = await deviceKeyManager.restoreEncryptedBackup(backup, backupPassphrase);
    const records = JSON.parse(decryptedJson);
    if (!Array.isArray(records)) {
      throw new Error('Malformed backup archive payload.');
    }
    localEncryptedStorage.importEncryptedRecords(records);
    return records.length;
  }
}

export const localFirstAdapter = new LocalFirstAdapter();
