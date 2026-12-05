/**
 * Authenticated AES-256-GCM AEAD encryption/decryption for Private Locker.
 * Uses WebCrypto `crypto.subtle` when running in a Secure Context, with a pure-JS
 * NIST SP 800-38D AES-256-GCM fallback for non-HTTPS LAN origins and Hermes.
 */

const AES_GCM_PREFIX = 'enc:aesgcm:v1:';

const SBOX = new Uint8Array([
  0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
  0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
  0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
  0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
  0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
  0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
  0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
  0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
  0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
  0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
  0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
  0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
  0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
  0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
  0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
  0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16,
]);

const RCON = new Uint8Array([0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36]);

function utf8ToBytes(str: string): Uint8Array {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(str);
  return new Uint8Array(unescape(encodeURIComponent(str)).split('').map((c) => c.charCodeAt(0)));
}

function bytesToUtf8(bytes: Uint8Array): string {
  if (typeof TextDecoder !== 'undefined') return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return decodeURIComponent(escape(bin));
}

function toB64(bytes: Uint8Array): string {
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

function fromB64(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function randomIv12(): Uint8Array {
  const iv = new Uint8Array(12);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
    crypto.getRandomValues(iv);
  } else {
    throw new Error('Secure random generator unavailable for AES-GCM nonce.');
  }
  return iv;
}

function normalizeKey32(key: Uint8Array): Uint8Array {
  if (key.length === 32) return key;
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i++) out[i] = key[i % key.length];
  return out;
}

function expandKey256(key: Uint8Array): Uint8Array {
  const w = new Uint8Array(240); // 60 * 4 bytes (14 rounds)
  w.set(key.subarray(0, 32), 0);
  let i = 8;
  while (i < 60) {
    let t0 = w[(i - 1) * 4];
    let t1 = w[(i - 1) * 4 + 1];
    let t2 = w[(i - 1) * 4 + 2];
    let t3 = w[(i - 1) * 4 + 3];
    if (i % 8 === 0) {
      const tmp = SBOX[t0];
      t0 = SBOX[t1] ^ RCON[(i / 8) - 1];
      t1 = SBOX[t2];
      t2 = SBOX[t3];
      t3 = tmp;
    } else if (i % 8 === 4) {
      t0 = SBOX[t0]; t1 = SBOX[t1]; t2 = SBOX[t2]; t3 = SBOX[t3];
    }
    w[i * 4] = w[(i - 8) * 4] ^ t0;
    w[i * 4 + 1] = w[(i - 8) * 4 + 1] ^ t1;
    w[i * 4 + 2] = w[(i - 8) * 4 + 2] ^ t2;
    w[i * 4 + 3] = w[(i - 8) * 4 + 3] ^ t3;
    i++;
  }
  return w;
}

function xtime(a: number): number {
  return ((a << 1) ^ ((a & 0x80) ? 0x1b : 0)) & 0xff;
}

function aesEncryptBlock(input: Uint8Array, rk: Uint8Array): Uint8Array {
  const s = new Uint8Array(input);
  for (let i = 0; i < 16; i++) s[i] ^= rk[i];
  for (let round = 1; round <= 14; round++) {
    for (let i = 0; i < 16; i++) s[i] = SBOX[s[i]];
    // ShiftRows
    let t = s[1]; s[1] = s[5]; s[5] = s[9]; s[9] = s[13]; s[13] = t;
    t = s[2]; s[2] = s[10]; s[10] = t; t = s[6]; s[6] = s[14]; s[14] = t;
    t = s[15]; s[15] = s[11]; s[11] = s[7]; s[7] = s[3]; s[3] = t;
    if (round < 14) {
      for (let c = 0; c < 4; c++) {
        const j = c * 4;
        const a0 = s[j], a1 = s[j + 1], a2 = s[j + 2], a3 = s[j + 3];
        const xr = a0 ^ a1 ^ a2 ^ a3;
        s[j] ^= xr ^ xtime(a0 ^ a1);
        s[j + 1] ^= xr ^ xtime(a1 ^ a2);
        s[j + 2] ^= xr ^ xtime(a2 ^ a3);
        s[j + 3] ^= xr ^ xtime(a3 ^ a0);
      }
    }
    const off = round * 16;
    for (let i = 0; i < 16; i++) s[i] ^= rk[off + i];
  }
  return s;
}

function gfMul128(x: Uint8Array, y: Uint8Array): Uint8Array {
  const z = new Uint8Array(16);
  const v = new Uint8Array(y);
  for (let i = 0; i < 128; i++) {
    if ((x[i >> 3] >> (7 - (i & 7))) & 1) {
      for (let j = 0; j < 16; j++) z[j] ^= v[j];
    }
    const lsb = v[15] & 1;
    for (let j = 15; j > 0; j--) v[j] = (v[j] >> 1) | ((v[j - 1] & 1) << 7);
    v[0] >>= 1;
    if (lsb) v[0] ^= 0xe1;
  }
  return z;
}

function ghash(h: Uint8Array, ciphertext: Uint8Array): Uint8Array {
  let y: Uint8Array = new Uint8Array(16);
  for (let off = 0; off < ciphertext.length; off += 16) {
    const blk = new Uint8Array(16);
    blk.set(ciphertext.subarray(off, Math.min(off + 16, ciphertext.length)));
    for (let j = 0; j < 16; j++) y[j] ^= blk[j];
    y = gfMul128(y, h);
  }
  // Length block: 64-bit AAD len (0) || 64-bit ciphertext bit len
  const lenBlk = new Uint8Array(16);
  const bitLen = ciphertext.length * 8;
  lenBlk[12] = (bitLen >>> 24) & 0xff;
  lenBlk[13] = (bitLen >>> 16) & 0xff;
  lenBlk[14] = (bitLen >>> 8) & 0xff;
  lenBlk[15] = bitLen & 0xff;
  for (let j = 0; j < 16; j++) y[j] ^= lenBlk[j];
  return gfMul128(y, h);
}

function inc32(ctr: Uint8Array): void {
  for (let i = 15; i >= 12; i--) {
    ctr[i] = (ctr[i] + 1) & 0xff;
    if (ctr[i] !== 0) break;
  }
}

function aesGcmSoftwareEncrypt(plain: Uint8Array, key32: Uint8Array, iv: Uint8Array): Uint8Array {
  const rk = expandKey256(key32);
  const h = aesEncryptBlock(new Uint8Array(16), rk);
  const j0 = new Uint8Array(16);
  j0.set(iv, 0);
  j0[15] = 1;
  const ctr = new Uint8Array(j0);
  const ct = new Uint8Array(plain.length);
  for (let off = 0; off < plain.length; off += 16) {
    inc32(ctr);
    const ks = aesEncryptBlock(ctr, rk);
    const end = Math.min(off + 16, plain.length);
    for (let i = off; i < end; i++) ct[i] = plain[i] ^ ks[i - off];
  }
  const s = ghash(h, ct);
  const e0 = aesEncryptBlock(j0, rk);
  const out = new Uint8Array(ct.length + 16);
  out.set(ct, 0);
  for (let i = 0; i < 16; i++) out[ct.length + i] = s[i] ^ e0[i];
  return out;
}

function aesGcmSoftwareDecrypt(ctWithTag: Uint8Array, key32: Uint8Array, iv: Uint8Array): Uint8Array {
  if (ctWithTag.length < 16) throw new Error('Invalid AES-GCM ciphertext.');
  const ctLen = ctWithTag.length - 16;
  const ct = ctWithTag.subarray(0, ctLen);
  const tag = ctWithTag.subarray(ctLen);
  const rk = expandKey256(key32);
  const h = aesEncryptBlock(new Uint8Array(16), rk);
  const j0 = new Uint8Array(16);
  j0.set(iv, 0);
  j0[15] = 1;
  const s = ghash(h, ct);
  const e0 = aesEncryptBlock(j0, rk);
  let diff = 0;
  for (let i = 0; i < 16; i++) diff |= tag[i] ^ (s[i] ^ e0[i]);
  if (diff !== 0) throw new Error('AES-GCM authentication tag verification failed.');

  const ctr = new Uint8Array(j0);
  const plain = new Uint8Array(ctLen);
  for (let off = 0; off < ctLen; off += 16) {
    inc32(ctr);
    const ks = aesEncryptBlock(ctr, rk);
    const end = Math.min(off + 16, ctLen);
    for (let i = off; i < end; i++) plain[i] = ct[i] ^ ks[i - off];
  }
  return plain;
}

export async function encryptAesGcm(plaintext: string, rawKey: Uint8Array): Promise<string> {
  const key32 = normalizeKey32(rawKey);
  const iv = randomIv12();
  const plainBytes = utf8ToBytes(plaintext);

  if (typeof crypto !== 'undefined' && crypto.subtle) {
    try {
      const keyBuf = key32.buffer.slice(key32.byteOffset, key32.byteOffset + key32.byteLength) as ArrayBuffer;
      const ivBuf = iv.buffer.slice(iv.byteOffset, iv.byteOffset + iv.byteLength) as ArrayBuffer;
      const plainBuf = plainBytes.buffer.slice(plainBytes.byteOffset, plainBytes.byteOffset + plainBytes.byteLength) as ArrayBuffer;
      const cryptoKey = await crypto.subtle.importKey('raw', keyBuf, 'AES-GCM', false, ['encrypt']);
      const ctBuf = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: ivBuf }, cryptoKey, plainBuf);
      return `${AES_GCM_PREFIX}${toB64(iv)}:${toB64(new Uint8Array(ctBuf))}`;
    } catch {
      // Fallback to software AES-256-GCM if SubtleCrypto is restricted
    }
  }

  const ctWithTag = aesGcmSoftwareEncrypt(plainBytes, key32, iv);
  return `${AES_GCM_PREFIX}${toB64(iv)}:${toB64(ctWithTag)}`;
}

export async function decryptAesGcm(ciphertext: string, rawKey: Uint8Array): Promise<string> {
  if (!ciphertext.startsWith(AES_GCM_PREFIX)) {
    throw new Error('Unsupported encrypted payload format.');
  }
  const rest = ciphertext.slice(AES_GCM_PREFIX.length);
  const parts = rest.split(':');
  if (parts.length !== 2) throw new Error('Malformed AES-GCM envelope.');
  const iv = fromB64(parts[0]);
  const ctWithTag = fromB64(parts[1]);
  const key32 = normalizeKey32(rawKey);

  if (typeof crypto !== 'undefined' && crypto.subtle) {
    try {
      const keyBuf = key32.buffer.slice(key32.byteOffset, key32.byteOffset + key32.byteLength) as ArrayBuffer;
      const ivBuf = iv.buffer.slice(iv.byteOffset, iv.byteOffset + iv.byteLength) as ArrayBuffer;
      const ctBuf = ctWithTag.buffer.slice(ctWithTag.byteOffset, ctWithTag.byteOffset + ctWithTag.byteLength) as ArrayBuffer;
      const cryptoKey = await crypto.subtle.importKey('raw', keyBuf, 'AES-GCM', false, ['decrypt']);
      const plainBuf = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: ivBuf }, cryptoKey, ctBuf);
      return bytesToUtf8(new Uint8Array(plainBuf));
    } catch {
      // Fallback to software AES-256-GCM verification
    }
  }

  const plainBytes = aesGcmSoftwareDecrypt(ctWithTag, key32, iv);
  return bytesToUtf8(plainBytes);
}
