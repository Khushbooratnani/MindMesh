/**
 * Zero-Knowledge Encrypted Conversation History Storage for Private Locker AI.
 * All titles, messages, source references, and metadata are encrypted with AES-256-GCM
 * using the unlocked Locker's DEK before touching localStorage or FileSystem.
 */

import * as FileSystem from 'expo-file-system/legacy';
import { deviceKeyManager } from './deviceKeyManager';
import { encryptAesGcm, decryptAesGcm } from './aesGcmCrypto';

export interface PrivateChatSourceRef {
  memory_id: string;
  title?: string;
  snippet: string;
}

export interface PrivateChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: string;
  rewrittenQuery?: string;
  sourceMemoryIds?: string[];
  sourceReferences?: PrivateChatSourceRef[];
  failed?: boolean;
}

export interface PrivateConversation {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messages: PrivateChatMessage[];
  storageMode: 'device' | 'cloud';
}

interface EncryptedChatContainer {
  version: 1;
  userId: string;
  updatedAt: string;
  ciphertext: string;
}

function sanitizeUserId(userId: string): string {
  return (userId || 'default').replace(/[^a-zA-Z0-9_-]/g, '_');
}

function getStorageKey(userId: string): string {
  return `mindmesh_locker_chats_${sanitizeUserId(userId)}`;
}

function getFilePath(userId: string): string {
  const baseDir = FileSystem.documentDirectory || '';
  return `${baseDir}mindmesh_locker_chats_${sanitizeUserId(userId)}.json`;
}

function hasLocalStorage(): boolean {
  try {
    return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
  } catch {
    return false;
  }
}

export function generateLocalTitle(firstQuestion: string): string {
  const cleaned = firstQuestion.trim().replace(/\s+/g, ' ');
  if (!cleaned) return 'New Private Chat';
  if (cleaned.length <= 42) return cleaned;
  return `${cleaned.slice(0, 39)}...`;
}

class EncryptedChatStorage {
  private memoryCache: PrivateConversation[] = [];

  clearMemoryCache(): void {
    this.memoryCache = [];
  }

  private async readContainer(userId: string): Promise<EncryptedChatContainer | null> {
    if (hasLocalStorage()) {
      const raw = window.localStorage.getItem(getStorageKey(userId));
      if (!raw) return null;
      return JSON.parse(raw) as EncryptedChatContainer;
    }
    const path = getFilePath(userId);
    const info = await FileSystem.getInfoAsync(path);
    if (!info.exists) return null;
    const raw = await FileSystem.readAsStringAsync(path);
    return JSON.parse(raw) as EncryptedChatContainer;
  }

  private async writeContainer(userId: string, container: EncryptedChatContainer): Promise<void> {
    const serialized = JSON.stringify(container);
    if (hasLocalStorage()) {
      window.localStorage.setItem(getStorageKey(userId), serialized);
      return;
    }
    const path = getFilePath(userId);
    const tmp = `${path}.tmp`;
    await FileSystem.writeAsStringAsync(tmp, serialized);
    await FileSystem.moveAsync({ from: tmp, to: path });
  }

  async listConversations(userId: string): Promise<PrivateConversation[]> {
    const key = deviceKeyManager.getActiveKey();
    if (!key) {
      this.memoryCache = [];
      return [];
    }
    const container = await this.readContainer(userId);
    if (!container || !container.ciphertext) {
      this.memoryCache = [];
      return [];
    }
    const plainJson = await decryptAesGcm(container.ciphertext, key);
    const parsed = JSON.parse(plainJson) as PrivateConversation[];
    const sorted = [...parsed].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime()
    );
    this.memoryCache = sorted;
    return sorted;
  }

  private async persistConversations(userId: string, conversations: PrivateConversation[]): Promise<void> {
    const key = deviceKeyManager.getActiveKey();
    if (!key) throw new Error('Locker is locked. Cannot save encrypted chat history.');
    const sorted = [...conversations].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime()
    );
    const ciphertext = await encryptAesGcm(JSON.stringify(sorted), key);
    await this.writeContainer(userId, {
      version: 1,
      userId,
      updatedAt: new Date().toISOString(),
      ciphertext,
    });
    this.memoryCache = sorted;
  }

  createNewConversation(storageMode: 'device' | 'cloud' = 'device'): PrivateConversation {
    const now = new Date().toISOString();
    const rand = Math.random().toString(36).slice(2, 10);
    return {
      id: `chat_${Date.now()}_${rand}`,
      title: 'New Private Chat',
      createdAt: now,
      updatedAt: now,
      messages: [],
      storageMode,
    };
  }

  async saveConversation(userId: string, conversation: PrivateConversation): Promise<PrivateConversation[]> {
    const existing = await this.listConversations(userId);
    const idx = existing.findIndex((c) => c.id === conversation.id);
    const next = [...existing];
    if (idx >= 0) {
      next[idx] = conversation;
    } else {
      next.unshift(conversation);
    }
    await this.persistConversations(userId, next);
    return this.memoryCache;
  }

  async renameConversation(userId: string, chatId: string, newTitle: string): Promise<PrivateConversation[]> {
    const trimmed = newTitle.trim();
    if (!trimmed) return this.memoryCache;
    const existing = await this.listConversations(userId);
    const next = existing.map((c) =>
      c.id === chatId ? { ...c, title: trimmed, updatedAt: new Date().toISOString() } : c
    );
    await this.persistConversations(userId, next);
    return this.memoryCache;
  }

  async deleteConversation(userId: string, chatId: string): Promise<PrivateConversation[]> {
    const existing = await this.listConversations(userId);
    const next = existing.filter((c) => c.id !== chatId);
    await this.persistConversations(userId, next);
    return this.memoryCache;
  }

  async searchConversations(userId: string, query: string): Promise<PrivateConversation[]> {
    const all = await this.listConversations(userId);
    const q = query.trim().toLowerCase();
    if (!q) return all;
    return all.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.messages.some((m) => m.content.toLowerCase().includes(q))
    );
  }
}

export const encryptedChatStorage = new EncryptedChatStorage();
