import React, { createContext, useContext, useState, useEffect, useCallback, ReactNode, useRef } from 'react';
import { Platform } from 'react-native';
import {
  AuthContextType,
  AuthState,
  SignInCredentials,
  SignUpCredentials,
} from './authTypes';
import { authService } from './authService';
import { deviceKeyManager } from '../local_first/deviceKeyManager';
import { localEncryptedStorage } from '../local_first/localEncryptedStorage';

const initialState: AuthState = {
  user: null,
  session: null,
  isLoading: true,
  isAuthenticated: false,
  error: null,
  lockerExists: false,
  isLockerUnlocked: false,
  lockerExpiresAt: null,
  isLockerLoading: false,
};

const AuthContext = createContext<AuthContextType | undefined>(undefined);

interface AuthProviderProps {
  children: ReactNode;
}

export const AuthProvider: React.FC<AuthProviderProps> = ({ children }) => {
  const [state, setState] = useState<AuthState>(initialState);
  
  const lockerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const checkLocker = useCallback(async () => {
    setState((prev) => ({ ...prev, isLockerLoading: true }));
    try {
      const status = await authService.checkLockerStatus();
      setState((prev) => ({
        ...prev,
        lockerExists: status.exists,
        isLockerUnlocked: status.status === 'unlocked',
        isLockerLoading: false,
      }));
    } catch (err: any) {
      console.warn("Locker status check failed:", err.message);
      setState((prev) => ({ ...prev, isLockerLoading: false }));
    }
  }, []);

  // Restore active session on initial app mount
  useEffect(() => {
    let isMounted = true;
    const initAuth = async () => {
      try {
        const session = await authService.restoreSession();
        if (isMounted) {
          if (session) {
            setState((prev) => ({
              ...prev,
              user: session.user,
              session,
              isLoading: false,
              isAuthenticated: true,
              error: null,
            }));
            checkLocker().catch(() => {});
          } else {
            setState((prev) => ({
              ...prev,
              user: null,
              session: null,
              isLoading: false,
              isAuthenticated: false,
              error: null,
            }));
          }
        }
      } catch {
        if (isMounted) {
          setState((prev) => ({
            ...prev,
            user: null,
            session: null,
            isLoading: false,
            isAuthenticated: false,
            error: null,
          }));
        }
      }
    };

    initAuth();
    return () => {
      isMounted = false;
    };
  }, [checkLocker]);

  const clearError = useCallback(() => {
    setState((prev) => ({ ...prev, error: null }));
  }, []);

  const signIn = useCallback(async (credentials: SignInCredentials) => {
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      const session = await authService.signInWithEmail(credentials);
      setState((prev) => ({
        ...prev,
        user: session.user,
        session,
        isLoading: false,
        isAuthenticated: true,
        error: null,
      }));
      checkLocker().catch(() => {});
    } catch (err: any) {
      setState((prev) => ({
        ...prev,
        isLoading: false,
        error: err.message || 'Authentication failed. Please check your credentials.',
      }));
      throw err;
    }
  }, [checkLocker]);

  const signUp = useCallback(async (credentials: SignUpCredentials) => {
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      const session = await authService.signUpWithEmail(credentials);
      setState((prev) => ({
        ...prev,
        user: session.user,
        session,
        isLoading: false,
        isAuthenticated: true,
        error: null,
      }));
      checkLocker().catch(() => {});
    } catch (err: any) {
      setState((prev) => ({
        ...prev,
        isLoading: false,
        error: err.message || 'Account creation failed. Please try again.',
      }));
      throw err;
    }
  }, [checkLocker]);

  const signInWithGoogle = useCallback(async () => {
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      const session = await authService.signInWithGoogle();
      setState((prev) => ({
        ...prev,
        user: session.user,
        session,
        isLoading: false,
        isAuthenticated: true,
        error: null,
      }));
      checkLocker().catch(() => {});
    } catch (err: any) {
      if (err.message === 'AUTH_CANCELLED') {
        setState((prev) => ({ ...prev, isLoading: false, error: null }));
        throw err;
      }
      setState((prev) => ({
        ...prev,
        isLoading: false,
        error: err.message || 'Google Sign-In failed.',
      }));
      throw err;
    }
  }, [checkLocker]);

  const signInWithApple = useCallback(async () => {
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      const session = await authService.signInWithApple();
      setState((prev) => ({
        ...prev,
        user: session.user,
        session,
        isLoading: false,
        isAuthenticated: true,
        error: null,
      }));
      checkLocker().catch(() => {});
    } catch (err: any) {
      if (err.message === 'AUTH_CANCELLED') {
        setState((prev) => ({ ...prev, isLoading: false, error: null }));
        throw err;
      }
      setState((prev) => ({
        ...prev,
        isLoading: false,
        error: err.message || 'Apple Sign-In failed.',
      }));
      throw err;
    }
  }, [checkLocker]);

  const lockLocker = useCallback(async () => {
    // 1. Immediate local security enforcement
    deviceKeyManager.lockLocker();
    if (lockerTimerRef.current) clearTimeout(lockerTimerRef.current);
    setState((prev) => ({
      ...prev,
      isLockerUnlocked: false,
      lockerExpiresAt: null,
    }));

    // 2. Asynchronous server revocation in background
    authService.lockLocker().catch((err) => {
      console.warn('[AuthContext] Background server locker revocation warning:', err);
    });
  }, []);

  const unlockLocker = useCallback(async (password: string) => {
    setState((prev) => ({ ...prev, isLockerLoading: true, error: null }));
    try {
      const { expires_at } = await authService.unlockLocker(password);
      // Unlock local device encryption key (or initialize envelope on a new browser origin after server password verification)
      try {
        await deviceKeyManager.unlockWithPassword(password, state.user?.id);
      } catch (keyErr: any) {
        if (String(keyErr?.message || '').includes('envelope not found')) {
          await deviceKeyManager.initializeNewLockerKey(password, state.user?.id);
        } else {
          console.warn('[AuthContext] Local device key unlock warning:', keyErr);
        }
      }
      setState((prev) => ({
        ...prev,
        isLockerUnlocked: true,
        lockerExpiresAt: expires_at,
        isLockerLoading: false,
      }));
      // Start rolling 120s inactivity timer
      if (lockerTimerRef.current) clearTimeout(lockerTimerRef.current);
      lockerTimerRef.current = setTimeout(() => {
        lockLocker();
      }, 120 * 1000);
    } catch (err: any) {
      setState((prev) => ({
        ...prev,
        isLockerLoading: false,
        error: err.message || 'Failed to unlock locker.',
      }));
      throw err;
    }
  }, [lockLocker]);

  // Rolling 120s inactivity timer on Web: reset on genuine user interactions while unlocked
  useEffect(() => {
    if (!state.isLockerUnlocked || Platform.OS !== 'web' || typeof window === 'undefined') {
      return;
    }
    let lastReset = Date.now();
    const resetTimer = () => {
      const now = Date.now();
      if (now - lastReset < 1000) return; // throttle to 1s
      lastReset = now;
      if (lockerTimerRef.current) clearTimeout(lockerTimerRef.current);
      lockerTimerRef.current = setTimeout(() => {
        lockLocker();
      }, 120 * 1000);
    };
    const events: Array<keyof WindowEventMap> = ['pointerdown', 'keydown', 'scroll', 'touchstart'];
    events.forEach((ev) => window.addEventListener(ev, resetTimer, { passive: true, capture: true }));
    return () => {
      events.forEach((ev) => window.removeEventListener(ev, resetTimer, { capture: true }));
    };
  }, [state.isLockerUnlocked, lockLocker]);

  const createLocker = useCallback(
    async (
      password: string,
      questions?: { question_id: string; question_text: string; answer: string }[]
    ) => {
      setState((prev) => ({ ...prev, isLockerLoading: true, error: null }));
      try {
        const res = await authService.createLocker(password, questions);
        try {
          await deviceKeyManager.initializeNewLockerKey(password);
        } catch (keyErr) {
          console.warn('[AuthContext] Local device key initialization warning:', keyErr);
        }
        await checkLocker();
        return res;
      } catch (err: any) {
      setState((prev) => ({
        ...prev,
        isLockerLoading: false,
        error: err.message || 'Failed to create locker.',
      }));
      throw err;
    }
  }, [checkLocker]);

  const signOut = useCallback(async () => {
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      await authService.signOut();
      deviceKeyManager.lockLocker();
      if (lockerTimerRef.current) clearTimeout(lockerTimerRef.current);
    } finally {
      setState({
        ...initialState,
        isLoading: false,
      });
    }
  }, []);

  const resetPassword = useCallback(async (email: string) => {
    try {
      return await authService.resetPassword(email);
    } catch (err: any) {
      const msg = err.message || 'Unable to process password reset request.';
      setState((prev) => ({ ...prev, error: msg }));
      throw err;
    }
  }, []);

  const resetLockerTimer = useCallback(() => {
    if (state.isLockerUnlocked) {
      if (lockerTimerRef.current) clearTimeout(lockerTimerRef.current);
      lockerTimerRef.current = setTimeout(() => {
        lockLocker();
      }, 120 * 1000);
    }
  }, [state.isLockerUnlocked, lockLocker]);

  const getLinkedProviders = useCallback(async () => {
    return await authService.getLinkedProviders();
  }, []);

  const unlinkOAuthProvider = useCallback(async (provider: string) => {
    await authService.unlinkOAuthProvider(provider);
  }, []);

  const value: AuthContextType = {
    ...state,
    signIn,
    signUp,
    signInWithGoogle,
    signInWithApple,
    signOut,
    resetPassword,
    clearError,
    checkLocker,
    createLocker,
    unlockLocker,
    lockLocker,
    resetLockerTimer,
    getLinkedProviders,
    unlinkOAuthProvider,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
