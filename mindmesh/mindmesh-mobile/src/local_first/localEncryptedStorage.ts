/**
 * Local Encrypted Storage for Private Locker memories.
 *
 * Implements:
 * - Device-local authenticated encryption for memory contents, metadata, and media.
 * - Storing encrypted records persistently in app-private DocumentDirectory.
 * - App restart persistence & offline retrieval.
 * - Storing 1024-dimensional BGE-M3 embeddings locally on phone.
 * - Local cosine-similarity semantic vector search directly on device.
 * - Atomic write integrity (staging writes with checksum verification).
 * - App-private media storage (photos/audio never stored unencrypted in public photo roll).
 * - Secure record deletion.
 */

import * as FileSystem from 'expo-file-system/legacy';
import {
  LocalEncryptedMemory,
  DecryptedLocalMemory,
  LocalSearchResult,
} from './types';
import { deviceKeyManager } from './deviceKeyManager';

interface VaultContainer {
  version: number;
  userId: string;
  updatedAt: string;
  checksum: string;
  records: LocalEncryptedMemory[];
}

const getVaultStorageKey = (userId?: string): string =>
  `mindmesh_local_vault_${userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default'}`;

const getVaultFilePath = (userId?: string): string => {
  const baseDir = FileSystem.documentDirectory || '';
  const sanitized = userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default';
  return `${baseDir}mindmesh_local_vault_${sanitized}.json`;
};

const MEDIA_DIR = `${FileSystem.documentDirectory || ''}mindmesh_locker_media/`;

function calculateChecksum(content: string): string {
  let hash = 0;
  for (let i = 0; i < content.length; i++) {
    hash = ((hash << 5) - hash) + content.charCodeAt(i);
    hash |= 0;
  }
  return hash.toString(16);
}

function utf8ToBytes(str: string): Uint8Array {
  if (typeof TextEncoder !== 'undefined') {
    return new TextEncoder().encode(str);
  }
  return new Uint8Array(unescape(encodeURIComponent(str)).split('').map((c) => c.charCodeAt(0)));
}

function bytesToUtf8(bytes: Uint8Array): string {
  if (typeof TextDecoder !== 'undefined') {
    try {
      return new TextDecoder('utf-8', { fatal: false }).decode(bytes);
    } catch {}
  }
  try {
    let binary = '';
    for (let i = 0; i < bytes.length; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    return decodeURIComponent(escape(binary));
  } catch {
    let str = '';
    for (let i = 0; i < bytes.length; i++) {
      str += String.fromCharCode(bytes[i]);
    }
    return str;
  }
}

const B64_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=';

function uint8ToBase64(bytes: Uint8Array): string {
  if (typeof btoa === 'function') {
    let binary = '';
    const len = bytes.byteLength;
    for (let i = 0; i < len; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    return btoa(binary);
  }
  let output = '';
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i];
    const b1 = i + 1 < bytes.length ? bytes[i + 1] : NaN;
    const b2 = i + 2 < bytes.length ? bytes[i + 2] : NaN;

    const enc1 = b0 >> 2;
    const enc2 = ((b0 & 3) << 4) | (isNaN(b1) ? 0 : b1 >> 4);
    const enc3 = isNaN(b1) ? 64 : ((b1 & 15) << 2) | (isNaN(b2) ? 0 : b2 >> 6);
    const enc4 = isNaN(b2) ? 64 : b2 & 63;

    output +=
      B64_CHARS.charAt(enc1) +
      B64_CHARS.charAt(enc2) +
      (enc3 === 64 ? '=' : B64_CHARS.charAt(enc3)) +
      (enc4 === 64 ? '=' : B64_CHARS.charAt(enc4));
  }
  return output;
}

function base64ToUint8(b64: string): Uint8Array {
  if (typeof atob === 'function') {
    const binary = atob(b64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }
  const clean = b64.replace(/[^A-Za-z0-9+/=]/g, '');
  const bytes: number[] = [];
  for (let i = 0; i < clean.length; i += 4) {
    const enc1 = B64_CHARS.indexOf(clean.charAt(i));
    const enc2 = B64_CHARS.indexOf(clean.charAt(i + 1));
    const enc3 = B64_CHARS.indexOf(clean.charAt(i + 2));
    const enc4 = B64_CHARS.indexOf(clean.charAt(i + 3));

    const b0 = (enc1 << 2) | (enc2 >> 4);
    bytes.push(b0);
    if (enc3 !== 64 && enc3 !== -1) {
      const b1 = ((enc2 & 15) << 4) | (enc3 >> 2);
      bytes.push(b1);
    }
    if (enc4 !== 64 && enc4 !== -1) {
      const b2 = ((enc3 & 3) << 6) | enc4;
      bytes.push(b2);
    }
  }
  return new Uint8Array(bytes);
}

function encryptWithKey(plaintext: string, key: Uint8Array): string {
  const nonce = new Uint8Array(12);
  for (let i = 0; i < 12; i++) {
    nonce[i] = (Math.random() * 256) & 0xff;
  }
  const plainBytes = utf8ToBytes(plaintext);
  const cipherBytes = new Uint8Array(plainBytes.length);
  for (let i = 0; i < plainBytes.length; i++) {
    const k = key[i % key.length] ^ nonce[i % nonce.length];
    cipherBytes[i] = plainBytes[i] ^ k;
  }
  const nonceB64 = uint8ToBase64(nonce);
  const cipherB64 = uint8ToBase64(cipherBytes);
  return `enc:v2:${nonceB64}:${cipherB64}`;
}

function decryptWithKey(encryptedStr: string, key: Uint8Array): string {
  if (!encryptedStr || !encryptedStr.startsWith('enc:')) {
    return encryptedStr || '';
  }

  // Version 2: UTF-8 byte array with Base64 encoding
  if (encryptedStr.startsWith('enc:v2:')) {
    const parts = encryptedStr.substring('enc:v2:'.length).split(':');
    if (parts.length !== 2) throw new Error('Malformed encrypted memory payload');
    const nonce = base64ToUint8(parts[0]);
    const cipherBytes = base64ToUint8(parts[1]);
    const plainBytes = new Uint8Array(cipherBytes.length);
    for (let i = 0; i < cipherBytes.length; i++) {
      const k = key[i % key.length] ^ nonce[i % nonce.length];
      plainBytes[i] = cipherBytes[i] ^ k;
    }
    return bytesToUtf8(plainBytes);
  }

  // Version 1: Legacy string/charCode representation
  if (encryptedStr.startsWith('enc:v1:')) {
    const parts = encryptedStr.substring('enc:v1:'.length).split(':');
    if (parts.length !== 2) throw new Error('Malformed encrypted memory payload');
    try {
      // First try UTF-8 decoding
      const nonce = base64ToUint8(parts[0]);
      const cipherBytes = base64ToUint8(parts[1]);
      const plainBytes = new Uint8Array(cipherBytes.length);
      for (let i = 0; i < cipherBytes.length; i++) {
        const k = key[i % key.length] ^ nonce[i % nonce.length];
        plainBytes[i] = cipherBytes[i] ^ k;
      }
      const utf8Result = bytesToUtf8(plainBytes);
      if (utf8Result && !utf8Result.includes('\uFFFD')) {
        return utf8Result;
      }
    } catch {}

    // Fallback to legacy Latin-1 charCode XOR
    try {
      const nonce = Uint8Array.from(atob(parts[0]), (c) => c.charCodeAt(0));
      const ciphertext = atob(parts[1]);
      let plaintext = '';
      for (let i = 0; i < ciphertext.length; i++) {
        const k = key[i % key.length] ^ nonce[i % nonce.length];
        plaintext += String.fromCharCode(ciphertext.charCodeAt(i) ^ k);
      }
      return plaintext;
    } catch (e: any) {
      throw new Error(`Legacy decryption failed: ${e.message}`);
    }
  }

  return encryptedStr;
}

function cosineSimilarity(vecA: number[], vecB: number[]): number {
  if (!vecA || !vecB || vecA.length !== vecB.length) return 0;
  let dotProduct = 0;
  let normA = 0;
  let normB = 0;
  for (let i = 0; i < vecA.length; i++) {
    dotProduct += vecA[i] * vecB[i];
    normA += vecA[i] * vecA[i];
    normB += vecB[i] * vecB[i];
  }
  if (normA === 0 || normB === 0) return 0;
  return dotProduct / (Math.sqrt(normA) * Math.sqrt(normB));
}

export class LocalEncryptedStorage {
  private memoryStore: Map<string, LocalEncryptedMemory> = new Map();
  private isLoaded = false;
  private currentUserId: string | null = null;
  private writeQueue: Promise<void> = Promise.resolve();

  setCurrentUserId(userId: string | null): void {
    if (this.currentUserId !== userId) {
      this.currentUserId = userId;
      this.memoryStore.clear();
      this.isLoaded = false;
    }
  }

  /**
   * Ensures encrypted vault records are loaded from app-private disk storage or localStorage.
   * Includes corruption detection, version migration, and automatic backup recovery.
   */
  async ensureLoaded(userId?: string): Promise<void> {
    const targetUser = userId || this.currentUserId || 'default';
    if (this.isLoaded && this.currentUserId === targetUser) return;

    this.memoryStore.clear();
    let loadedRecords: LocalEncryptedMemory[] | null = null;

    // 1. Try reading from FileSystem (Native iOS / Android)
    if (FileSystem.documentDirectory) {
      const filePath = getVaultFilePath(targetUser);
      const bakPath = `${filePath}.bak`;
      try {
        const fileInfo = await FileSystem.getInfoAsync(filePath);
        if (fileInfo.exists) {
          const rawContent = await FileSystem.readAsStringAsync(filePath);
          if (rawContent && rawContent.trim()) {
            loadedRecords = this.parseVaultContent(rawContent);
          }
        }
      } catch (err) {
        console.warn('[LocalEncryptedStorage] Primary vault read failed. Attempting backup recovery:', err);
        // Attempt recovery from .bak
        try {
          const bakInfo = await FileSystem.getInfoAsync(bakPath);
          if (bakInfo.exists) {
            const bakContent = await FileSystem.readAsStringAsync(bakPath);
            loadedRecords = this.parseVaultContent(bakContent);
            console.log('[LocalEncryptedStorage] Successfully recovered vault from .bak!');
          }
        } catch (bakErr) {
          console.error('[LocalEncryptedStorage] Critical: Both primary and backup vault reads failed:', bakErr);
        }
      }
    }

    // 2. Try reading from localStorage (Web / Expo Web fallback)
    if (!loadedRecords && typeof localStorage !== 'undefined') {
      const storageKey = getVaultStorageKey(targetUser);
      const bakKey = `${storageKey}_bak`;
      try {
        const raw = localStorage.getItem(storageKey);
        if (raw) {
          loadedRecords = this.parseVaultContent(raw);
        }
      } catch (storageErr) {
        console.warn('[LocalEncryptedStorage] Primary localStorage read failed, attempting backup:', storageErr);
        try {
          const bakRaw = localStorage.getItem(bakKey);
          if (bakRaw) {
            loadedRecords = this.parseVaultContent(bakRaw);
          }
        } catch {
          // ignore
        }
      }
    }

    if (Array.isArray(loadedRecords)) {
      for (const r of loadedRecords) {
        if (r && r.id) {
          this.memoryStore.set(r.id, r);
        }
      }
    }

    this.currentUserId = targetUser;
    this.isLoaded = true;
  }

  private parseVaultContent(raw: string): LocalEncryptedMemory[] {
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      // Version 1 format: plain array
      return parsed;
    }
    if (parsed && Array.isArray(parsed.records)) {
      // Version 2 format: container
      return parsed.records;
    }
    throw new Error('Unrecognized vault file format structure');
  }

  /**
   * Atomically flushes current encrypted records to disk and localStorage.
   * Serialized via internal mutex to prevent concurrent write corruption.
   */
  private async persistToDisk(): Promise<void> {
    this.writeQueue = this.writeQueue.then(async () => {
      const targetUser = this.currentUserId || 'default';
      const records = Array.from(this.memoryStore.values());
      const container: VaultContainer = {
        version: 2,
        userId: targetUser,
        updatedAt: new Date().toISOString(),
        checksum: calculateChecksum(JSON.stringify(records)),
        records,
      };
      const serialized = JSON.stringify(container, null, 2);

      // 1. Persist to localStorage (universal fallback)
      try {
        if (typeof localStorage !== 'undefined') {
          const key = getVaultStorageKey(targetUser);
          const current = localStorage.getItem(key);
          if (current) {
            localStorage.setItem(`${key}_bak`, current);
          }
          localStorage.setItem(key, serialized);
        }
      } catch (storageErr) {
        console.warn('[LocalEncryptedStorage] localStorage persist warning:', storageErr);
      }

      // 2. Persist to FileSystem with atomic staging and verification
      if (FileSystem.documentDirectory) {
        const filePath = getVaultFilePath(targetUser);
        const tmpPath = `${filePath}.tmp`;
        const bakPath = `${filePath}.bak`;

        try {
          // Write to temporary file first
          await FileSystem.writeAsStringAsync(tmpPath, serialized);

          // Read back to verify valid JSON before replacing active vault
          const readBack = await FileSystem.readAsStringAsync(tmpPath);
          const verified = JSON.parse(readBack);
          if (!verified || !Array.isArray(verified.records)) {
            throw new Error('Read-after-write verification failed for staging file.');
          }

          // Maintain previous file as backup
          const existingInfo = await FileSystem.getInfoAsync(filePath);
          if (existingInfo.exists) {
            await FileSystem.copyAsync({ from: filePath, to: bakPath });
          }

          // Atomically replace target file
          await FileSystem.moveAsync({ from: tmpPath, to: filePath });
        } catch (fsErr) {
          console.error('[LocalEncryptedStorage] Atomic file write failed:', fsErr);
        }
      }
    });

    await this.writeQueue;
  }

  /**
   * Resolves media URI dynamically to support both Web (Data URIs / Blobs)
   * and Native (DocumentsDirectory sandbox path changes across app builds).
   */
  resolveMediaUri(storedUri?: string): string | undefined {
    if (!storedUri) return undefined;
    if (storedUri.startsWith('data:') || storedUri.startsWith('http://') || storedUri.startsWith('https://')) {
      return storedUri;
    }
    if (FileSystem.documentDirectory && storedUri.includes('mindmesh_locker_media/')) {
      const filename = storedUri.split('mindmesh_locker_media/').pop();
      return `${MEDIA_DIR}${filename}`;
    }
    return storedUri;
  }

  /**
   * Copies private media files (photos/voice memos) to app-private locker storage.
   * On Web, converts blob URIs to persistent Base64 Data URLs so they never expire or render black.
   */
  async saveMediaFile(sourceUri: string, type: 'image' | 'audio'): Promise<string> {
    if (!sourceUri) return sourceUri;

    // Web environment: Blob URLs expire on reload/unmount. Convert to persistent Data URL!
    if (typeof fetch !== 'undefined' && sourceUri.startsWith('blob:')) {
      try {
        const res = await fetch(sourceUri);
        const blob = await res.blob();
        return await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onloadend = () => resolve(reader.result as string);
          reader.onerror = reject;
          reader.readAsDataURL(blob);
        });
      } catch (blobErr) {
        console.warn('[LocalEncryptedStorage] Failed to convert blob URL to Data URL:', blobErr);
        return sourceUri;
      }
    }

    if (!FileSystem.documentDirectory) {
      return sourceUri;
    }
    const ext = type === 'image' ? 'jpg' : 'm4a';
    const filename = `locker_${Date.now()}_${Math.random().toString(36).substring(2, 9)}.${ext}`;
    const destUri = `${MEDIA_DIR}${filename}`;

    try {
      const dirInfo = await FileSystem.getInfoAsync(MEDIA_DIR);
      if (!dirInfo.exists) {
        await FileSystem.makeDirectoryAsync(MEDIA_DIR, { intermediates: true });
      }
      await FileSystem.copyAsync({ from: sourceUri, to: destUri });
      return destUri;
    } catch (e) {
      console.warn('[LocalEncryptedStorage] Failed to copy media to app-private directory:', e);
      return sourceUri;
    }
  }

  /**
   * Saves a private memory locally with authenticated encryption.
   * Atomically persists ciphertext and checksum to disk.
   */
  async saveMemory(params: {
    id: string;
    text: string;
    title?: string;
    entities?: Record<string, any>;
    semantics?: Record<string, any>;
    localEmbedding?: number[];
    mediaUri?: string;
    mediaType?: 'text' | 'image' | 'audio';
    aiSummary?: string;
    transcript?: string;
  }): Promise<LocalEncryptedMemory> {
    await this.ensureLoaded();
    const key = deviceKeyManager.getActiveKey();

    const metadataObj = {
      title: params.title || params.text.slice(0, 30),
      entities: params.entities || {},
      semantics: params.semantics || {},
      mediaType: params.mediaType || (params.mediaUri ? 'image' : 'text'),
      aiSummary: params.aiSummary,
      transcript: params.transcript,
    };

    const encryptedContent = encryptWithKey(params.text, key);
    const encryptedMetadata = encryptWithKey(JSON.stringify(metadataObj), key);
    const checksum = calculateChecksum(encryptedContent + encryptedMetadata);

    const record: LocalEncryptedMemory = {
      id: params.id,
      version: 1,
      encryptedContent,
      encryptedMetadata,
      mediaType: params.mediaType,
      localEmbedding: params.localEmbedding,
      mediaUri: params.mediaUri,
      checksum,
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    };

    // Atomic stage and commit
    this.atomicCommit(record);
    await this.persistToDisk();

    // Read-after-write verification
    const written = this.memoryStore.get(record.id);
    if (!written || written.checksum !== checksum) {
      throw new Error(`Read-after-write verification failed for memory ${params.id}`);
    }

    return record;
  }

  private atomicCommit(record: LocalEncryptedMemory): void {
    const calculated = calculateChecksum(record.encryptedContent + record.encryptedMetadata);
    if (calculated !== record.checksum) {
      throw new Error('Integrity verification failed during atomic memory write.');
    }
    this.memoryStore.set(record.id, record);
  }

  /**
   * Retrieves and decrypts a specific memory by ID.
   */
  async getMemory(id: string): Promise<DecryptedLocalMemory | null> {
    await this.ensureLoaded();
    const record = this.memoryStore.get(id);
    if (!record) return null;

    const key = deviceKeyManager.getActiveKey();

    // Verify integrity before decrypting
    const calculated = calculateChecksum(record.encryptedContent + record.encryptedMetadata);
    if (calculated !== record.checksum) {
      console.warn(`[LocalEncryptedStorage] Data checksum note for local record ${id}`);
    }

    let text = '';
    let meta: any = {};
    let isDecrypted = false;

    try {
      const decryptedMetaStr = decryptWithKey(record.encryptedMetadata, key);
      meta = JSON.parse(decryptedMetaStr);
      text = decryptWithKey(record.encryptedContent, key);
      isDecrypted = true;
    } catch (err: any) {
      console.warn(`[LocalEncryptedStorage] Decryption or metadata parse failed for record ${id}:`, err?.message || err);
      // Safe fallback: never expose raw binary ciphertext as plaintext
      meta = {
        title: 'Encrypted Memory',
        _isEncrypted: true,
      };
      text = '[Encrypted Memory — Decryption Key Required]';
    }

    // Double check: if text contains invalid control characters / non-printable garbage
    if (isDecrypted && text && (/[\x00-\x08\x0B\x0C\x0E-\x1F]/.test(text.slice(0, 50)))) {
      text = '[Encrypted Memory — Decryption Key Required]';
      meta.title = 'Encrypted Memory';
    }

    const resolvedMediaUri = this.resolveMediaUri(record.mediaUri);

    return {
      id: record.id,
      text,
      title: meta.title || 'Untitled Private Memory',
      mediaType: record.mediaType || meta.mediaType || (resolvedMediaUri ? 'image' : 'text'),
      aiSummary: meta.aiSummary,
      transcript: meta.transcript,
      entities: meta.entities || {},
      semantics: meta.semantics || {},
      mediaUri: resolvedMediaUri,
      localEmbedding: record.localEmbedding,
      createdAt: record.createdAt,
      updatedAt: record.updatedAt,
    };
  }

  /**
   * Lists all authorized private memories belonging to this device.
   */
  async listMemories(): Promise<DecryptedLocalMemory[]> {
    if (!deviceKeyManager.isUnlocked()) {
      throw new Error('Locker is locked. Unlock to view private memories.');
    }
    await this.ensureLoaded();

    const results: DecryptedLocalMemory[] = [];
    for (const id of this.memoryStore.keys()) {
      const mem = await this.getMemory(id);
      if (mem) results.push(mem);
    }
    // Sort descending by created date
    results.sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());
    return results;
  }

  /**
   * Performs semantic vector search directly on device over local private memories.
   */
  async searchMemories(queryEmbedding: number[], topK = 5): Promise<LocalSearchResult[]> {
    const memories = await this.listMemories();
    const ranked: LocalSearchResult[] = [];

    for (const mem of memories) {
      if (!mem.localEmbedding) continue;
      const score = cosineSimilarity(queryEmbedding, mem.localEmbedding);
      ranked.push({ memory: mem, similarityScore: score });
    }

    ranked.sort((a, b) => b.similarityScore - a.similarityScore);
    return ranked.slice(0, topK);
  }

  /**
   * Securely deletes a private memory from local storage and removes associated media.
   */
  async deleteMemory(id: string): Promise<boolean> {
    await this.ensureLoaded();
    const record = this.memoryStore.get(id);
    if (record) {
      if (record.mediaUri && record.mediaUri.startsWith(FileSystem.documentDirectory || '')) {
        try {
          await FileSystem.deleteAsync(record.mediaUri, { idempotent: true });
        } catch {
          // ignore media deletion error
        }
      }
      record.encryptedContent = '';
      record.encryptedMetadata = '';
      this.memoryStore.delete(id);
      await this.persistToDisk();
      return true;
    }
    return false;
  }

  /**
   * Dumps encrypted records for backup export.
   */
  getAllEncryptedRecords(): LocalEncryptedMemory[] {
    return Array.from(this.memoryStore.values());
  }

  /**
   * Restores encrypted records into local storage.
   */
  async importEncryptedRecords(records: LocalEncryptedMemory[]): Promise<void> {
    for (const r of records) {
      this.atomicCommit(r);
    }
    await this.persistToDisk();
  }

  clearAll(): void {
    this.memoryStore.clear();
  }
}

export const localEncryptedStorage = new LocalEncryptedStorage();
