export interface AuthUser {
  id: string;
  email: string;
  name: string;
  handle?: string | null;
  avatarUrl?: string | null;
  provider: 'email' | 'google' | 'apple';
  createdAt: string;
}

export interface AuthSession {
  token: string;
  user: AuthUser;
  expiresAt: string;
  refreshToken?: string;
}

export interface AuthState {
  user: AuthUser | null;
  session: AuthSession | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  error: string | null;

  // Locker states
  lockerExists: boolean;
  isLockerUnlocked: boolean;
  lockerExpiresAt: string | null;
  isLockerLoading: boolean;
}

export interface SignInCredentials {
  email: string;
  password: string;
}

export interface SignUpCredentials {
  name: string;
  handle?: string;
  email: string;
  password: string;
  confirmPassword?: string;
}

export interface AuthContextType extends AuthState {
  signIn: (credentials: SignInCredentials) => Promise<void>;
  signUp: (credentials: SignUpCredentials) => Promise<void>;
  signInWithGoogle: () => Promise<void>;
  signInWithApple: () => Promise<void>;
  signOut: () => Promise<void>;
  resetPassword: (email: string) => Promise<{ success: boolean; message: string }>;
  clearError: () => void;

  // Locker functions
  createLocker: (
    password: string,
    questions?: { question_id: string; question_text: string; answer: string }[]
  ) => Promise<{ recoveryKey: string } | void>;
  unlockLocker: (password: string) => Promise<void>;
  lockLocker: () => Promise<void>;
  resetLockerTimer: () => void;
  checkLocker: () => Promise<void>;

  // OAuth Provider Linking
  getLinkedProviders: () => Promise<{ providers: LinkedOAuthProvider[]; has_password: boolean }>;
  unlinkOAuthProvider: (provider: string) => Promise<void>;
}

export interface LinkedOAuthProvider {
  provider: string;
  email?: string | null;
  created_at?: string | null;
}
