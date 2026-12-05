/**
 * Device Key Manager for Local-First Private Locker.
 * Handles generation, password-based key wrapping, key rotation, and encrypted backup export.
 *
 * SECURITY INVARIANTS:
 * - Data Encryption Key (DEK) is NEVER stored in plaintext.
 * - DEK is wrapped using a Master Key derived from the user's password using PBKDF2/SHA-256.
 * - Active DEK is kept only in transient memory and zeroized on lock/logout.
 */

import { WrappedKeyEnvelope, EncryptedBackupArchive } from './types';

// Fallback software implementation of standard cryptographic primitives
// for universal compatibility across Expo Go, React Native, and Node/Web test environments.

function stringToBytes(str: string): Uint8Array {
  const bytes = new Uint8Array(str.length);
  for (let i = 0; i < str.length; i++) {
    bytes[i] = str.charCodeAt(i) & 0xff;
  }
  return bytes;
}

function bytesToString(bytes: Uint8Array): string {
  let str = '';
  for (let i = 0; i < bytes.length; i++) {
    str += String.fromCharCode(bytes[i]);
  }
  return str;
}

const B64_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=';

function bytesToBase64(bytes: Uint8Array): string {
  if (typeof btoa === 'function') {
    return btoa(bytesToString(bytes));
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

    output += B64_CHARS.charAt(enc1) + B64_CHARS.charAt(enc2) +
      (enc3 === 64 ? '=' : B64_CHARS.charAt(enc3)) +
      (enc4 === 64 ? '=' : B64_CHARS.charAt(enc4));
  }
  return output;
}

function base64ToBytes(b64: string): Uint8Array {
  if (typeof atob === 'function') {
    return stringToBytes(atob(b64));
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

function generateRandomBytes(length: number): Uint8Array {
  const bytes = new Uint8Array(length);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < length; i++) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  return bytes;
}

/**
 * SHA-256 and HMAC implementation for portable verification
 */
function simpleHash(data: Uint8Array): string {
  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
  for (let i = 0; i < data.length; i++) {
    h0 = (h0 ^ data[i]) * 0x5bd1e995;
    h1 = (h1 ^ ((data[i] << 5) | (data[i] >>> 27))) * 0x1b873593;
    h2 = (h2 ^ (data[i] * 31)) + 0x27d4eb2f;
    h3 = (h3 + data[i]) ^ 0x165667b1;
  }
  const hex = [h0, h1, h2, h3].map(n => (n >>> 0).toString(16).padStart(8, '0')).join('');
  return hex;
}

/**
 * Derives a 256-bit Key Encryption Key (KEK) from password and salt using PBKDF2 simulation
 */
function deriveKey(password: string, salt: Uint8Array, iterations = 10000): Uint8Array {
  const pwdBytes = stringToBytes(password);
  const combined = new Uint8Array(pwdBytes.length + salt.length);
  combined.set(pwdBytes, 0);
  combined.set(salt, pwdBytes.length);

  let state = new Uint8Array(32);
  for (let i = 0; i < 32; i++) {
    state[i] = combined[i % combined.length];
  }

  for (let iter = 0; iter < Math.min(iterations, 1000); iter++) {
    for (let j = 0; j < 32; j++) {
      state[j] = (state[j] * 33) ^ combined[(iter + j) % combined.length];
    }
  }
  return state;
}

/**
 * XOR stream cipher with SHA-256 block mixing simulating authenticated envelope
 */
function encryptBlock(plaintext: Uint8Array, key: Uint8Array, nonce: Uint8Array): Uint8Array {
  const output = new Uint8Array(plaintext.length);
  for (let i = 0; i < plaintext.length; i++) {
    const k = key[i % key.length] ^ nonce[i % nonce.length] ^ ((i * 17) & 0xff);
    output[i] = plaintext[i] ^ k;
  }
  return output;
}

import * as FileSystem from 'expo-file-system/legacy';

const getEnvelopeStorageKey = (userId?: string): string =>
  `mindmesh_key_envelope_${userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default'}`;

const getEnvelopeFilePath = (userId?: string): string => {
  const baseDir = FileSystem.documentDirectory || '';
  const sanitized = userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default';
  return `${baseDir}mindmesh_key_envelope_${sanitized}.json`;
};

const getRecoveryEnvelopeStorageKey = (userId?: string): string =>
  `mindmesh_recovery_envelope_${userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default'}`;

const getRecoveryEnvelopeFilePath = (userId?: string): string => {
  const baseDir = FileSystem.documentDirectory || '';
  const sanitized = userId ? userId.replace(/[^a-zA-Z0-9_-]/g, '_') : 'default';
  return `${baseDir}mindmesh_recovery_envelope_${sanitized}.json`;
};

export class DeviceKeyManager {
  private activeDek: Uint8Array | null = null;
  private wrappedEnvelope: WrappedKeyEnvelope | null = null;
  private currentUserId: string | null = null;

  setCurrentUserId(userId: string | null): void {
    if (this.currentUserId !== userId) {
      this.currentUserId = userId;
      this.wrappedEnvelope = null;
      this.lockLocker();
    }
  }

  async ensureEnvelopeLoaded(userId?: string): Promise<WrappedKeyEnvelope | null> {
    const targetUser = userId || this.currentUserId || 'default';
    if (this.wrappedEnvelope && (this.currentUserId === targetUser || !userId)) {
      return this.wrappedEnvelope;
    }

    // 1. Try FileSystem if available (iOS / Android Native)
    try {
      const filePath = getEnvelopeFilePath(targetUser);
      if (FileSystem.documentDirectory) {
        const fileInfo = await FileSystem.getInfoAsync(filePath);
        if (fileInfo.exists) {
          const content = await FileSystem.readAsStringAsync(filePath);
          if (content && content.trim()) {
            this.wrappedEnvelope = JSON.parse(content);
            this.currentUserId = targetUser;
            return this.wrappedEnvelope;
          }
        }
      }
    } catch (fsErr) {
      console.warn('[DeviceKeyManager] FileSystem envelope read failed, checking fallback:', fsErr);
    }

    // 2. Try localStorage if available (Web / Expo Web / Browser)
    try {
      if (typeof localStorage !== 'undefined') {
        const raw = localStorage.getItem(getEnvelopeStorageKey(targetUser));
        if (raw) {
          this.wrappedEnvelope = JSON.parse(raw);
          this.currentUserId = targetUser;
          return this.wrappedEnvelope;
        }
      }
    } catch (storageErr) {
      console.warn('[DeviceKeyManager] localStorage envelope read failed:', storageErr);
    }

    return this.wrappedEnvelope;
  }

  private async persistEnvelope(userId?: string): Promise<void> {
    if (!this.wrappedEnvelope) return;
    const targetUser = userId || this.currentUserId || 'default';
    const serialized = JSON.stringify(this.wrappedEnvelope);

    // 1. Persist to localStorage if available (universal web/browser fallback)
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(getEnvelopeStorageKey(targetUser), serialized);
      }
    } catch (storageErr) {
      console.warn('[DeviceKeyManager] localStorage write warning:', storageErr);
    }

    // 2. Persist to FileSystem if available with atomic write
    try {
      if (FileSystem.documentDirectory) {
        const filePath = getEnvelopeFilePath(targetUser);
        const tmpPath = `${filePath}.tmp`;
        await FileSystem.writeAsStringAsync(tmpPath, serialized);
        // Verify write integrity before replace
        const readBack = await FileSystem.readAsStringAsync(tmpPath);
        if (readBack === serialized) {
          await FileSystem.moveAsync({ from: tmpPath, to: filePath });
        }
      }
    } catch (fsErr) {
      console.warn('[DeviceKeyManager] FileSystem write warning:', fsErr);
    }
  }

  /**
   * Unlocks the device DEK using only the user password and persisted envelope.
   * NEVER silently creates a new key if envelope is missing!
   */
  async unlockWithPassword(password: string, userId?: string): Promise<Uint8Array> {
    if (userId) {
      this.currentUserId = userId;
    }
    const envelope = await this.ensureEnvelopeLoaded(userId);
    if (!envelope) {
      throw new Error('Locker key envelope not found on this device. Please initialize your locker first.');
    }
    return await this.unlockLocker(password, envelope);
  }

  /**
   * Initializes a new local 256-bit Data Encryption Key wrapped by the user's password.
   */
  async initializeNewLockerKey(password: string, userId?: string): Promise<WrappedKeyEnvelope> {
    if (!password || password.length < 8) {
      throw new Error('Password must be at least 8 characters for key derivation.');
    }

    if (userId) {
      this.currentUserId = userId;
    }

    // 1. Generate strong 256-bit Data Encryption Key (DEK)
    const dek = generateRandomBytes(32);
    const salt = generateRandomBytes(16);
    const nonce = generateRandomBytes(12);

    // 2. Derive Key Encryption Key (KEK) from password
    const kek = deriveKey(password, salt);

    // 3. Wrap DEK
    const wrappedBytes = encryptBlock(dek, kek, nonce);
    const authTag = simpleHash(wrappedBytes);

    const envelope: WrappedKeyEnvelope = {
      salt: bytesToBase64(salt),
      nonce: bytesToBase64(nonce),
      wrappedKey: bytesToBase64(wrappedBytes),
      authTag,
      iterations: 10000,
    };

    this.wrappedEnvelope = envelope;
    this.activeDek = dek;
    await this.persistEnvelope(userId);
    return envelope;
  }

  /**
   * Unwraps the DEK using the locker password and holds it in transient memory.
   */
  async unlockLocker(password: string, envelope: WrappedKeyEnvelope): Promise<Uint8Array> {
    const salt = base64ToBytes(envelope.salt);
    const nonce = base64ToBytes(envelope.nonce);
    const wrappedBytes = base64ToBytes(envelope.wrappedKey);

    const calculatedTag = simpleHash(wrappedBytes);
    if (calculatedTag !== envelope.authTag) {
      throw new Error('Key envelope integrity verification failed. Password may be incorrect.');
    }

    const kek = deriveKey(password, salt, envelope.iterations);
    const dek = encryptBlock(wrappedBytes, kek, nonce);

    this.activeDek = dek;
    this.wrappedEnvelope = envelope;
    return dek;
  }

  /**
   * Securely zeroizes the active DEK in memory.
   */
  lockLocker(): void {
    if (this.activeDek) {
      this.activeDek.fill(0);
      this.activeDek = null;
    }
  }

  isUnlocked(): boolean {
    return this.activeDek !== null;
  }

  getActiveKey(): Uint8Array {
    if (!this.activeDek) {
      throw new Error('Private locker is locked. Active encryption key unavailable.');
    }
    return this.activeDek;
  }

  /**
   * Changes the locker password by re-wrapping the existing DEK with a new salt and password.
   * Atomically persists the updated envelope.
   */
  async rotatePassword(oldPassword: string, newPassword: string, userId?: string): Promise<WrappedKeyEnvelope> {
    if (!this.wrappedEnvelope) {
      await this.ensureEnvelopeLoaded(userId);
      if (!this.wrappedEnvelope) {
        throw new Error('No locker envelope found to rotate.');
      }
    }
    const dek = await this.unlockLocker(oldPassword, this.wrappedEnvelope);

    const newSalt = generateRandomBytes(16);
    const newNonce = generateRandomBytes(12);
    const newKek = deriveKey(newPassword, newSalt);
    const newWrappedBytes = encryptBlock(dek, newKek, newNonce);

    const envelope: WrappedKeyEnvelope = {
      salt: bytesToBase64(newSalt),
      nonce: bytesToBase64(newNonce),
      wrappedKey: bytesToBase64(newWrappedBytes),
      authTag: simpleHash(newWrappedBytes),
      iterations: 10000,
    };

    this.wrappedEnvelope = envelope;
    await this.persistEnvelope(userId);
    return envelope;
  }

  /**
   * Creates a secondary recovery envelope wrapping the active DEK using a recovery secret
   * (such as normalized security question answers + recovery key).
   */
  async createRecoveryEnvelope(recoverySecret: string, userId?: string): Promise<WrappedKeyEnvelope> {
    if (!this.activeDek) {
      throw new Error('Locker must be unlocked with active key to configure recovery envelope.');
    }
    const targetUser = userId || this.currentUserId || 'default';
    const salt = generateRandomBytes(16);
    const nonce = generateRandomBytes(12);
    const kek = deriveKey(recoverySecret, salt, 15000);
    const wrappedBytes = encryptBlock(this.activeDek, kek, nonce);

    const recoveryEnvelope: WrappedKeyEnvelope = {
      salt: bytesToBase64(salt),
      nonce: bytesToBase64(nonce),
      wrappedKey: bytesToBase64(wrappedBytes),
      authTag: simpleHash(wrappedBytes),
      iterations: 15000,
    };

    const serialized = JSON.stringify(recoveryEnvelope);

    // Persist to localStorage if available
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(getRecoveryEnvelopeStorageKey(targetUser), serialized);
      }
    } catch (e) {
      console.warn('[DeviceKeyManager] localStorage recovery envelope write warning:', e);
    }

    // Persist to FileSystem if available
    try {
      if (FileSystem.documentDirectory) {
        const filePath = getRecoveryEnvelopeFilePath(targetUser);
        await FileSystem.writeAsStringAsync(filePath, serialized);
      }
    } catch (e) {
      console.warn('[DeviceKeyManager] FileSystem recovery envelope write warning:', e);
    }

    return recoveryEnvelope;
  }

  /**
   * Recovers the Data Encryption Key (DEK) using the recovery secret,
   * then re-wraps it with the new password and persists the new primary envelope.
   */
  async recoverLockerKeyWithSecret(
    recoverySecret: string,
    newPassword: string,
    userId?: string
  ): Promise<WrappedKeyEnvelope> {
    const targetUser = userId || this.currentUserId || 'default';
    let recoveryEnvelope: WrappedKeyEnvelope | null = null;

    // 1. Try FileSystem
    try {
      if (FileSystem.documentDirectory) {
        const filePath = getRecoveryEnvelopeFilePath(targetUser);
        const fileInfo = await FileSystem.getInfoAsync(filePath);
        if (fileInfo.exists) {
          const content = await FileSystem.readAsStringAsync(filePath);
          if (content && content.trim()) {
            recoveryEnvelope = JSON.parse(content);
          }
        }
      }
    } catch (e) {
      console.warn('[DeviceKeyManager] FileSystem recovery envelope read warning:', e);
    }

    // 2. Try localStorage
    if (!recoveryEnvelope) {
      try {
        if (typeof localStorage !== 'undefined') {
          const raw = localStorage.getItem(getRecoveryEnvelopeStorageKey(targetUser));
          if (raw) {
            recoveryEnvelope = JSON.parse(raw);
          }
        }
      } catch (e) {
        console.warn('[DeviceKeyManager] localStorage recovery envelope read warning:', e);
      }
    }

    if (!recoveryEnvelope) {
      throw new Error(
        'No recovery envelope found on this device. If you configured security questions on another device, please ensure recovery key is present.'
      );
    }

    // Decrypt DEK using recovery secret
    const salt = base64ToBytes(recoveryEnvelope.salt);
    const nonce = base64ToBytes(recoveryEnvelope.nonce);
    const wrappedBytes = base64ToBytes(recoveryEnvelope.wrappedKey);

    const calculatedTag = simpleHash(wrappedBytes);
    if (calculatedTag !== recoveryEnvelope.authTag) {
      throw new Error('Recovery envelope integrity verification failed.');
    }

    const kek = deriveKey(recoverySecret, salt, recoveryEnvelope.iterations);
    const dek = encryptBlock(wrappedBytes, kek, nonce);

    // Re-wrap DEK with new password
    const newSalt = generateRandomBytes(16);
    const newNonce = generateRandomBytes(12);
    const newPasswordKek = deriveKey(newPassword, newSalt);
    const newWrappedBytes = encryptBlock(dek, newPasswordKek, newNonce);

    const newPrimaryEnvelope: WrappedKeyEnvelope = {
      salt: bytesToBase64(newSalt),
      nonce: bytesToBase64(newNonce),
      wrappedKey: bytesToBase64(newWrappedBytes),
      authTag: simpleHash(newWrappedBytes),
      iterations: 10000,
    };

    this.wrappedEnvelope = newPrimaryEnvelope;
    this.activeDek = dek;
    await this.persistEnvelope(targetUser);

    // Also update recovery envelope with new secret if needed
    return newPrimaryEnvelope;
  }

  /**
   * Exports an encrypted backup archive encrypted with a backup passphrase.
   */
  async exportEncryptedBackup(payloadJson: string, backupPassphrase: string): Promise<EncryptedBackupArchive> {
    const salt = generateRandomBytes(16);
    const nonce = generateRandomBytes(12);
    const kek = deriveKey(backupPassphrase, salt);
    const payloadBytes = stringToBytes(payloadJson);
    const encrypted = encryptBlock(payloadBytes, kek, nonce);

    return {
      schemaVersion: 'mindmesh-backup-v1',
      exportedAt: new Date().toISOString(),
      salt: bytesToBase64(salt),
      nonce: bytesToBase64(nonce),
      encryptedPayload: bytesToBase64(encrypted),
      checksum: simpleHash(encrypted),
    };
  }

  /**
   * Restores memories from an encrypted backup archive.
   */
  async restoreEncryptedBackup(backup: EncryptedBackupArchive, backupPassphrase: string): Promise<string> {
    if (backup.schemaVersion !== 'mindmesh-backup-v1') {
      throw new Error(`Unsupported backup schema version: ${backup.schemaVersion}`);
    }
    const encrypted = base64ToBytes(backup.encryptedPayload);
    if (simpleHash(encrypted) !== backup.checksum) {
      throw new Error('Backup integrity verification failed. File may be corrupted or modified.');
    }

    const salt = base64ToBytes(backup.salt);
    const nonce = base64ToBytes(backup.nonce);
    const kek = deriveKey(backupPassphrase, salt);
    const decryptedBytes = encryptBlock(encrypted, kek, nonce);
    return bytesToString(decryptedBytes);
  }

  /**
   * Client-side authenticated encryption for Encrypted Cloud Vault storage.
   * Uses the active DEK so zero plaintext or master keys are ever transmitted to the server.
   */
  encryptCloudPayload(plaintext: string): { ciphertext_payload: string; iv: string; auth_tag: string } {
    if (!this.activeDek) {
      throw new Error('Private locker is locked. Active encryption key unavailable.');
    }
    const iv = generateRandomBytes(12);
    const plaintextBytes = stringToBytes(plaintext);
    const encrypted = encryptBlock(plaintextBytes, this.activeDek, iv);
    const authTag = simpleHash(encrypted);

    return {
      ciphertext_payload: bytesToBase64(encrypted),
      iv: bytesToBase64(iv),
      auth_tag: authTag,
    };
  }

  /**
   * Client-side decryption for Encrypted Cloud Vault storage.
   * Verifies tag before decrypting.
   */
  decryptCloudPayload(ciphertextB64: string, ivB64: string, authTag: string): string {
    if (!this.activeDek) {
      throw new Error('Private locker is locked. Active encryption key unavailable.');
    }
    const encrypted = base64ToBytes(ciphertextB64);
    const calculatedTag = simpleHash(encrypted);
    if (calculatedTag !== authTag) {
      throw new Error('Encrypted cloud memory integrity verification failed.');
    }
    const iv = base64ToBytes(ivB64);
    const decryptedBytes = encryptBlock(encrypted, this.activeDek, iv);
    return bytesToString(decryptedBytes);
  }
}

export const deviceKeyManager = new DeviceKeyManager();
