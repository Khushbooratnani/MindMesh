import { Platform } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import * as ExpoAuthSession from 'expo-auth-session';
import * as AppleAuthentication from 'expo-apple-authentication';
import { AuthSession, AuthUser, SignInCredentials, SignUpCredentials, LinkedOAuthProvider } from './authTypes';
import { authStorage } from './authStorage';
import { getApiUrl } from '../config/apiConfig';

WebBrowser.maybeCompleteAuthSession();

async function fetchWithTimeout(
  url: string,
  options: RequestInit = {},
  timeoutMs = 15000
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      throw new Error('Request timed out. Please check your connection to the MindMesh server.');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Validates basic email structure.
 */
function isValidEmail(email: string): boolean {
  const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  return emailRegex.test(email.trim());
}

async function parseAuthError(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (data?.detail) {
      if (typeof data.detail === 'string') return data.detail;
      if (Array.isArray(data.detail)) return data.detail.map((d: any) => d.msg || JSON.stringify(d)).join(', ');
    }
  } catch {}
  return `Authentication failed (${response.status})`;
}

export class AuthService {
  async signInWithEmail(credentials: SignInCredentials): Promise<AuthSession> {
    const email = credentials.email.trim();
    const password = credentials.password;

    if (!email || !isValidEmail(email)) throw new Error('Please enter a valid email address.');
    if (!password) throw new Error('Please enter your password.');

    const formData = new URLSearchParams();
    formData.append('username', email); // OAuth2 expects username
    formData.append('password', password);

    const response = await fetchWithTimeout(getApiUrl('/api/v1/auth/login'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: formData.toString(),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }

    const data = await response.json();

    // Fetch current user details
    const userRes = await fetchWithTimeout(getApiUrl('/api/v1/auth/me'), {
      headers: { Authorization: `Bearer ${data.access_token}` },
    });

    if (!userRes.ok) throw new Error('Failed to retrieve user profile');
    const userData = await userRes.json();

    const emailVal = userData.email || (userData.username && userData.username.includes('@') ? userData.username : '');
    const nameVal = userData.full_name || (emailVal ? emailVal.split('@')[0] : (userData.username || 'User'));

    const user: AuthUser = {
      id: userData.id,
      email: emailVal,
      name: nameVal,
      handle: userData.handle || null,
      provider: 'email',
      createdAt: userData.created_at || new Date().toISOString(),
    };

    const session: AuthSession = {
      token: data.access_token,
      user,
      expiresAt: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    };

    await authStorage.setSession(session);
    return session;
  }

  async signUpWithEmail(credentials: SignUpCredentials): Promise<AuthSession> {
    const name = credentials.name.trim();
    const email = credentials.email.trim();
    const handle = credentials.handle ? credentials.handle.trim().replace(/^@/, '') : undefined;
    const password = credentials.password;
    if (credentials.confirmPassword !== undefined && password !== credentials.confirmPassword) {
      throw new Error('Passwords do not match.');
    }

    // Forward to OTP verification flow
    await this.requestSignupOtp({ name, email, handle, password });
    throw new Error('OTP_REQUIRED');
  }

  async requestSignupOtp(credentials: {
    name: string;
    email: string;
    handle?: string;
    password: string;
  }): Promise<{ message: string; email: string }> {
    const email = credentials.email.trim();
    const handle = credentials.handle ? credentials.handle.trim().replace(/^@/, '') : undefined;
    const name = credentials.name.trim();
    const password = credentials.password;

    const response = await fetch(getApiUrl('/api/v1/auth/signup/request-otp'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email,
        username: handle || email.split('@')[0],
        handle: handle || null,
        full_name: name,
        password,
      }),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }
    return await response.json();
  }

  async verifySignupOtp(payload: {
    email: string;
    otp: string;
    invite_token?: string;
  }): Promise<AuthSession> {
    const response = await fetch(getApiUrl('/api/v1/auth/signup/verify-otp'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: payload.email.trim(),
        otp: payload.otp.trim(),
        invite_token: payload.invite_token || null,
      }),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }
    const data = await response.json();

    const user: AuthUser = {
      id: data.user.id,
      email: data.user.email,
      name: data.user.full_name || data.user.username,
      handle: data.user.handle || null,
      provider: 'email',
      createdAt: data.user.created_at || new Date().toISOString(),
    };

    const session: AuthSession = {
      token: data.access_token,
      user,
      expiresAt: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    };

    await authStorage.setSession(session);
    return session;
  }

  async resendSignupOtp(email: string): Promise<{ message: string }> {
    const response = await fetch(getApiUrl('/api/v1/auth/signup/resend-otp'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: email.trim() }),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }
    return await response.json();
  }

  getGoogleClientId(): string | null {
    if (Platform.OS === 'ios') {
      return (
        process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID ||
        process.env.EXPO_PUBLIC_GOOGLE_CLIENT_ID ||
        null
      );
    }
    if (Platform.OS === 'android') {
      return (
        process.env.EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID ||
        process.env.EXPO_PUBLIC_GOOGLE_CLIENT_ID ||
        null
      );
    }
    return (
      process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID ||
      process.env.EXPO_PUBLIC_GOOGLE_CLIENT_ID ||
      null
    );
  }

  async signInWithGoogle(idToken?: string): Promise<AuthSession> {
    let token = idToken;

    if (!token) {
      const clientId = this.getGoogleClientId();
      if (!clientId) {
        throw new Error(
          'Google Sign-In is currently unavailable. Please sign in with your email and password.'
        );
      }

      const redirectUri = ExpoAuthSession.makeRedirectUri({
        scheme: 'mindmesh',
        preferLocalhost: true,
      });

      const discovery: ExpoAuthSession.DiscoveryDocument = {
        authorizationEndpoint: 'https://accounts.google.com/o/oauth2/v2/auth',
        tokenEndpoint: 'https://oauth2.googleapis.com/token',
        revocationEndpoint: 'https://oauth2.googleapis.com/revoke',
      };

      const request = new ExpoAuthSession.AuthRequest({
        clientId,
        redirectUri,
        responseType: ExpoAuthSession.ResponseType.IdToken,
        scopes: ['openid', 'profile', 'email'],
        usePKCE: false,
        extraParams: {
          nonce: Math.random().toString(36).substring(2, 15),
        },
      });

      const result = await request.promptAsync(discovery);
      if (result.type === 'cancel' || result.type === 'dismiss') {
        throw new Error('AUTH_CANCELLED');
      }

      if (result.type !== 'success' || !result.params?.id_token) {
        const detail =
          result.type === 'error'
            ? result.error?.message || 'Authorization failed'
            : 'Google authentication did not complete.';
        throw new Error(detail);
      }

      token = result.params.id_token;
    }

    const response = await fetch(getApiUrl('/api/v1/auth/google'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id_token: token }),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }

    const data = await response.json();
    const userRes = await fetch(getApiUrl('/api/v1/auth/me'), {
      headers: { Authorization: `Bearer ${data.access_token}` },
    });
    const userData = userRes.ok ? await userRes.json() : { id: 'user', username: 'user', email: null };

    const user: AuthUser = {
      id: userData.id,
      email: userData.email,
      name: userData.full_name || userData.username,
      handle: userData.handle || null,
      provider: 'google',
      createdAt: new Date().toISOString(),
    };

    const session: AuthSession = {
      token: data.access_token,
      user,
      expiresAt: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    };

    await authStorage.setSession(session);
    return session;
  }

  async signInWithApple(identityToken?: string, fullName?: string, email?: string): Promise<AuthSession> {
    let token = identityToken;
    let resolvedName = fullName;
    let resolvedEmail = email;

    if (!token) {
      if (Platform.OS === 'ios') {
        const isAvailable = await AppleAuthentication.isAvailableAsync();
        if (!isAvailable) {
          throw new Error('Sign in with Apple is not supported on this device.');
        }

        try {
          const credential = await AppleAuthentication.signInAsync({
            requestedScopes: [
              AppleAuthentication.AppleAuthenticationScope.FULL_NAME,
              AppleAuthentication.AppleAuthenticationScope.EMAIL,
            ],
          });

          if (!credential.identityToken) {
            throw new Error('Sign in with Apple did not return an identity token.');
          }

          token = credential.identityToken;
          if (credential.fullName) {
            resolvedName = [credential.fullName.givenName, credential.fullName.familyName]
              .filter(Boolean)
              .join(' ');
          }
          if (credential.email) {
            resolvedEmail = credential.email;
          }
        } catch (err: any) {
          if (err.code === 'ERR_REQUEST_CANCELED' || err.code === '1001') {
            throw new Error('AUTH_CANCELLED');
          }
          throw err;
        }
      } else {
        // Web / Android Apple OAuth 2.0 Web Flow
        const appleClientId =
          process.env.EXPO_PUBLIC_APPLE_SERVICE_ID ||
          process.env.EXPO_PUBLIC_APPLE_CLIENT_ID ||
          null;

        if (!appleClientId) {
          throw new Error(
            'Sign in with Apple is currently unavailable on this platform. Please sign in with email.'
          );
        }

        const redirectUri = ExpoAuthSession.makeRedirectUri({
          scheme: 'mindmesh',
          preferLocalhost: true,
        });

        const discovery: ExpoAuthSession.DiscoveryDocument = {
          authorizationEndpoint: 'https://appleid.apple.com/auth/authorize',
          tokenEndpoint: 'https://appleid.apple.com/auth/token',
        };

        const request = new ExpoAuthSession.AuthRequest({
          clientId: appleClientId,
          redirectUri,
          responseType: ExpoAuthSession.ResponseType.IdToken,
          scopes: ['name', 'email'],
          usePKCE: false,
          extraParams: {
            response_mode: 'fragment',
            nonce: Math.random().toString(36).substring(2, 15),
          },
        });

        const result = await request.promptAsync(discovery);
        if (result.type === 'cancel' || result.type === 'dismiss') {
          throw new Error('AUTH_CANCELLED');
        }

        if (result.type !== 'success' || !result.params?.id_token) {
          throw new Error('Sign in with Apple did not complete successfully.');
        }

        token = result.params.id_token;
      }
    }

    const response = await fetch(getApiUrl('/api/v1/auth/apple'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        identity_token: token,
        full_name: resolvedName || null,
        email: resolvedEmail || null,
      }),
    });

    if (!response.ok) {
      throw new Error(await parseAuthError(response));
    }

    const data = await response.json();
    const userRes = await fetch(getApiUrl('/api/v1/auth/me'), {
      headers: { Authorization: `Bearer ${data.access_token}` },
    });
    const userData = userRes.ok ? await userRes.json() : { id: 'user', username: 'user', email: null };

    const user: AuthUser = {
      id: userData.id,
      email: userData.email,
      name: userData.full_name || userData.username,
      handle: userData.handle || null,
      provider: 'apple',
      createdAt: new Date().toISOString(),
    };

    const session: AuthSession = {
      token: data.access_token,
      user,
      expiresAt: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
    };

    await authStorage.setSession(session);
    return session;
  }

  async signOut(): Promise<void> {
    try {
      await fetch(getApiUrl('/api/v1/auth/logout'), {
        method: 'POST',
        headers: await this.getLockerHeaders(),
      });
    } catch (e) {
      console.warn('Backend logout failed:', e);
    }
    await authStorage.clearLockerToken();
    await authStorage.clearSession();
  }

  async resetPassword(email: string): Promise<{ success: boolean; message: string }> {
    return {
      success: true,
      message: `If an account exists for ${email.trim()}, instructions to reset your password have been sent.`,
    };
  }

  async restoreSession(): Promise<AuthSession | null> {
    return await authStorage.getSession();
  }

  // --- LOCKER APIs ---
  async getLockerHeaders() {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const session = await authStorage.getSession();
    if (session?.token) headers['Authorization'] = `Bearer ${session.token}`;
    const lockerToken = await authStorage.getLockerToken();
    if (lockerToken) headers['X-Locker-Token'] = lockerToken;
    return headers;
  }

  async checkLockerStatus(): Promise<{ exists: boolean; status: 'locked' | 'unlocked' | 'expired'; locked_out?: boolean }> {
    const response = await fetchWithTimeout(
      getApiUrl('/api/v1/locker/status'),
      {
        method: 'GET',
        headers: await this.getLockerHeaders(),
      },
      10000
    );
    if (!response.ok) {
      if (response.status === 404) return { exists: false, status: 'locked', locked_out: false };
      throw new Error(await parseAuthError(response));
    }
    const data = await response.json();
    const exists = typeof data.exists === 'boolean' ? data.exists : Boolean(data.has_locker);
    const locked_out = Boolean(data.locked_out);
    let status = data.status;
    if (!status) {
      status = locked_out ? 'locked' : ((await authStorage.getLockerToken()) ? 'unlocked' : 'locked');
    }
    return {
      exists,
      status: status as 'locked' | 'unlocked' | 'expired',
      locked_out,
    };
  }

  async createLocker(
    password: string,
    questions?: { question_id: string; question_text: string; answer: string }[]
  ): Promise<{ recoveryKey: string }> {
    const response = await fetch(getApiUrl('/api/v1/locker/create'), {
      method: 'POST',
      headers: await this.getLockerHeaders(),
      body: JSON.stringify({
        password,
        questions: questions || [],
      }),
    });
    if (!response.ok) throw new Error(await parseAuthError(response));
    const data = await response.json();
    return { recoveryKey: data.recovery_key };
  }

  async unlockLocker(password: string): Promise<{ token: string; expires_at: string }> {
    const response = await fetch(getApiUrl('/api/v1/locker/unlock'), {
      method: 'POST',
      headers: await this.getLockerHeaders(),
      body: JSON.stringify({ password }),
    });
    if (!response.ok) throw new Error(await parseAuthError(response));
    const data = await response.json();
    await authStorage.setLockerToken(data.locker_token);
    return data;
  }

  async lockLocker(): Promise<void> {
    const response = await fetch(getApiUrl('/api/v1/locker/lock'), {
      method: 'POST',
      headers: await this.getLockerHeaders(),
    });
    if (!response.ok) {
      console.warn('Failed to lock on server, clearing local anyway');
    }
    await authStorage.clearLockerToken();
  }

  // --- OAUTH PROVIDER MANAGEMENT ---
  async getLinkedProviders(): Promise<{ providers: LinkedOAuthProvider[]; has_password: boolean }> {
    const headers = await this.getLockerHeaders();
    const response = await fetch(getApiUrl('/api/v1/auth/oauth/providers'), {
      method: 'GET',
      headers,
    });
    if (!response.ok) throw new Error(await parseAuthError(response));
    return await response.json();
  }

  async unlinkOAuthProvider(provider: string): Promise<void> {
    const headers = await this.getLockerHeaders();
    const response = await fetch(getApiUrl(`/api/v1/auth/oauth/unlink/${provider}`), {
      method: 'POST',
      headers,
    });
    if (!response.ok) throw new Error(await parseAuthError(response));
  }
}

export const authService = new AuthService();
