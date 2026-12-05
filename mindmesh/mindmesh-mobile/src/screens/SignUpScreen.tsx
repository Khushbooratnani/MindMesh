import React, { useState, useEffect, useRef } from 'react';
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  ActivityIndicator,
  Alert,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { MindMeshLogo } from '../components/MindMeshLogo';
import { ScreenId } from '../types';
import { useAuth } from '../auth/AuthContext';
import { authService } from '../auth/authService';

interface SignUpScreenProps {
  onNavigate: (id: ScreenId) => void;
  inviteToken?: string;
}

export const SignUpScreen: React.FC<SignUpScreenProps> = ({ onNavigate, inviteToken }) => {
  const { signInWithGoogle, signInWithApple, isLoading, error, clearError } = useAuth();

  const [step, setStep] = useState<'form' | 'otp'>('form');
  const [name, setName] = useState('');
  const [handle, setHandle] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [successNotice, setSuccessNotice] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isGoogleSubmitting, setIsGoogleSubmitting] = useState(false);
  const [isAppleSubmitting, setIsAppleSubmitting] = useState(false);

  // OTP Verification state
  const [otpCode, setOtpCode] = useState('');
  const [timerSecs, setTimerSecs] = useState(300); // 5 minutes
  const [resendCooldown, setResendCooldown] = useState(60); // 60 seconds
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const displayError = localError || error;

  // Countdown timer for 5m expiration and 60s resend cooldown
  useEffect(() => {
    if (step === 'otp') {
      timerRef.current = setInterval(() => {
        setTimerSecs((prev) => (prev > 0 ? prev - 1 : 0));
        setResendCooldown((prev) => (prev > 0 ? prev - 1 : 0));
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [step]);

  const formatTimer = (totalSecs: number) => {
    const mins = Math.floor(totalSecs / 60);
    const secs = totalSecs % 60;
    return `${mins}:${secs < 10 ? '0' : ''}${secs}`;
  };

  const handleRequestOtp = async () => {
    setLocalError(null);
    clearError();
    setSuccessNotice(null);

    if (!name.trim()) {
      setLocalError('Please enter your full name.');
      return;
    }
    const cleanHandle = handle.trim().replace(/^@/, '');
    if (!cleanHandle) {
      setLocalError('Please choose a unique username.');
      return;
    }
    const handleRegex = /^[a-zA-Z0-9_]{3,30}$/;
    if (!handleRegex.test(cleanHandle)) {
      setLocalError('Username must be 3–30 characters long and contain only letters, numbers, and underscores.');
      return;
    }
    if (!email.trim()) {
      setLocalError('Please enter your email address.');
      return;
    }
    if (!password) {
      setLocalError('Please create a password.');
      return;
    }
    if (password.length < 8) {
      setLocalError('Password must be at least 8 characters long.');
      return;
    }
    if (password !== confirmPassword) {
      setLocalError('Passwords do not match. Please verify your password.');
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await authService.requestSignupOtp({
        name: name.trim(),
        handle: cleanHandle,
        email: email.trim(),
        password,
      });
      setStep('otp');
      setTimerSecs(300);
      setResendCooldown(60);
      setSuccessNotice(res.message || `Verification code sent to ${email.trim()}`);
    } catch (err: any) {
      setLocalError(err.message || 'Could not send verification email. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleVerifyOtp = async () => {
    setLocalError(null);
    clearError();
    setSuccessNotice(null);

    const cleanOtp = otpCode.trim();
    if (!cleanOtp || cleanOtp.length !== 6) {
      setLocalError('Please enter the 6-digit verification code.');
      return;
    }

    setIsSubmitting(true);
    try {
      await authService.verifySignupOtp({
        email: email.trim(),
        otp: cleanOtp,
        invite_token: inviteToken,
      });
      Alert.alert(
        'Account Activated',
        'Your MindMesh account has been verified and activated successfully.',
        [{ text: 'Continue', onPress: () => onNavigate('home') }]
      );
      onNavigate('home');
    } catch (err: any) {
      setLocalError(err.message || 'Invalid or expired verification code.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleResendOtp = async () => {
    if (resendCooldown > 0) return;
    setLocalError(null);
    clearError();
    setSuccessNotice(null);
    setIsSubmitting(true);

    try {
      const res = await authService.resendSignupOtp(email.trim());
      setTimerSecs(300);
      setResendCooldown(60);
      setSuccessNotice(res.message || 'A fresh verification code was sent to your email.');
    } catch (err: any) {
      setLocalError(err.message || 'Failed to resend code. Please try again later.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleGoogleSignUp = async () => {
    setLocalError(null);
    clearError();
    setIsGoogleSubmitting(true);
    try {
      await signInWithGoogle();
      onNavigate('home');
    } catch (err: any) {
      if (err.message === 'AUTH_CANCELLED') return;
      setLocalError(err.message || 'Google Sign-In is unavailable.');
    } finally {
      setIsGoogleSubmitting(false);
    }
  };

  const handleAppleSignUp = async () => {
    setLocalError(null);
    clearError();
    setIsAppleSubmitting(true);
    try {
      await signInWithApple();
      onNavigate('home');
    } catch (err: any) {
      if (err.message === 'AUTH_CANCELLED') return;
      setLocalError(err.message || 'Apple Sign-In is unavailable.');
    } finally {
      setIsAppleSubmitting(false);
    }
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={styles.keyboardView}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
        >
          {/* Header Brand */}
          <View style={styles.brandHeader}>
            <View style={styles.logoBadge}>
              <MindMeshLogo size="lg" />
            </View>
            <Text style={styles.brandTitle}>MindMesh</Text>
            <Text style={styles.tagline}>
              Sovereign multimodal memory intelligence.
            </Text>
          </View>

          {/* Success / Info Banner */}
          {successNotice ? (
            <View style={styles.successCard}>
              <Ionicons name="checkmark-circle" size={18} color="#2F855A" />
              <Text style={styles.successText}>{successNotice}</Text>
            </View>
          ) : null}

          {/* Error Banner */}
          {displayError ? (
            <View style={styles.errorCard}>
              <Ionicons name="alert-circle" size={18} color="#D9534F" style={{ marginTop: 2 }} />
              <View style={styles.errorContent}>
                {displayError.toLowerCase().includes('already exists') ? (
                  <Text style={styles.errorTitle}>Email already exists</Text>
                ) : null}
                <Text style={styles.errorText}>{displayError}</Text>
                {displayError.toLowerCase().includes('already exists') ? (
                  <TouchableOpacity
                    style={styles.errorActionButton}
                    onPress={() => onNavigate('login')}
                  >
                    <Text style={styles.errorActionButtonText}>Sign In</Text>
                  </TouchableOpacity>
                ) : null}
              </View>
            </View>
          ) : null}

          {step === 'form' ? (
            <>
              {/* Social Auth Buttons */}
              <View style={styles.socialGroup}>
                <TouchableOpacity
                  style={styles.socialButton}
                  onPress={handleGoogleSignUp}
                  disabled={isLoading || isSubmitting || isGoogleSubmitting || isAppleSubmitting}
                  activeOpacity={0.85}
                >
                  {isGoogleSubmitting ? (
                    <ActivityIndicator size="small" color="#233529" style={{ marginRight: 8 }} />
                  ) : (
                    <Ionicons name="logo-google" size={18} color="#233529" />
                  )}
                  <Text style={styles.socialButtonText}>
                    {isGoogleSubmitting ? 'Signing in with Google...' : 'Continue with Google'}
                  </Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={styles.socialButton}
                  onPress={handleAppleSignUp}
                  disabled={isLoading || isSubmitting || isGoogleSubmitting || isAppleSubmitting}
                  activeOpacity={0.85}
                >
                  {isAppleSubmitting ? (
                    <ActivityIndicator size="small" color="#233529" style={{ marginRight: 8 }} />
                  ) : (
                    <Ionicons name="logo-apple" size={20} color="#233529" />
                  )}
                  <Text style={styles.socialButtonText}>
                    {isAppleSubmitting ? 'Signing in with Apple...' : 'Continue with Apple'}
                  </Text>
                </TouchableOpacity>
              </View>

              {/* Divider */}
              <View style={styles.dividerRow}>
                <View style={styles.dividerLine} />
                <Text style={styles.dividerText}>or register with email</Text>
                <View style={styles.dividerLine} />
              </View>

              {/* Form Group */}
              <View style={styles.formGroup}>
                <View style={styles.inputContainer}>
                  <Ionicons name="person-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                  <TextInput
                    style={styles.input}
                    placeholder="Full Name"
                    placeholderTextColor="#8A9E8F"
                    value={name}
                    onChangeText={(text) => {
                      setName(text);
                      if (localError) setLocalError(null);
                    }}
                    editable={!isLoading && !isSubmitting}
                  />
                </View>

                <View style={styles.inputContainer}>
                  <Ionicons name="at-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                  <TextInput
                    style={styles.input}
                    placeholder="Username (e.g. parth2048)"
                    placeholderTextColor="#8A9E8F"
                    value={handle}
                    onChangeText={(text) => {
                      setHandle(text);
                      if (localError) setLocalError(null);
                    }}
                    autoCapitalize="none"
                    autoCorrect={false}
                    editable={!isLoading && !isSubmitting}
                  />
                </View>

                <View style={styles.inputContainer}>
                  <Ionicons name="mail-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                  <TextInput
                    style={styles.input}
                    placeholder="Email address"
                    placeholderTextColor="#8A9E8F"
                    value={email}
                    onChangeText={(text) => {
                      setEmail(text);
                      if (localError) setLocalError(null);
                    }}
                    autoCapitalize="none"
                    keyboardType="email-address"
                    autoComplete="email"
                    editable={!isLoading && !isSubmitting}
                  />
                </View>

                <View style={styles.inputContainer}>
                  <Ionicons name="lock-closed-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                  <TextInput
                    style={styles.input}
                    placeholder="Password (min. 8 characters)"
                    placeholderTextColor="#8A9E8F"
                    value={password}
                    onChangeText={(text) => {
                      setPassword(text);
                      if (localError) setLocalError(null);
                    }}
                    secureTextEntry={!showPassword}
                    autoCapitalize="none"
                    editable={!isLoading && !isSubmitting}
                  />
                  <TouchableOpacity
                    onPress={() => setShowPassword((prev) => !prev)}
                    style={styles.eyeBtn}
                    activeOpacity={0.7}
                  >
                    <Ionicons
                      name={showPassword ? 'eye-off-outline' : 'eye-outline'}
                      size={18}
                      color="#5E7A64"
                    />
                  </TouchableOpacity>
                </View>

                <View style={styles.inputContainer}>
                  <Ionicons name="shield-checkmark-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                  <TextInput
                    style={styles.input}
                    placeholder="Confirm Password"
                    placeholderTextColor="#8A9E8F"
                    value={confirmPassword}
                    onChangeText={(text) => {
                      setConfirmPassword(text);
                      if (localError) setLocalError(null);
                    }}
                    secureTextEntry={!showPassword}
                    autoCapitalize="none"
                    editable={!isLoading && !isSubmitting}
                  />
                </View>

                <TouchableOpacity
                  style={[styles.primaryButton, (isLoading || isSubmitting) && styles.disabledButton]}
                  onPress={handleRequestOtp}
                  disabled={isLoading || isSubmitting}
                  activeOpacity={0.85}
                >
                  {isSubmitting ? (
                    <ActivityIndicator color="#FFFFFF" size="small" />
                  ) : (
                    <Text style={styles.primaryButtonText}>Verify Email & Create Account</Text>
                  )}
                </TouchableOpacity>
              </View>
            </>
          ) : (
            /* STEP 2: OTP VERIFICATION */
            <View style={styles.otpCard}>
              <View style={styles.otpIconBadge}>
                <Ionicons name="mail-unread-outline" size={32} color="#4A6B53" />
              </View>
              <Text style={styles.otpTitle}>Verify Your Email</Text>
              <Text style={styles.otpDescription}>
                We sent a 6-digit verification code to{' '}
                <Text style={{ fontWeight: '700', color: '#233529' }}>{email}</Text>.
              </Text>

              <View style={styles.otpTimerRow}>
                <Ionicons name="time-outline" size={16} color="#68806E" />
                <Text style={styles.otpTimerText}>
                  Code expires in: <Text style={{ fontWeight: '700' }}>{formatTimer(timerSecs)}</Text>
                </Text>
              </View>

              <View style={styles.otpInputWrapper}>
                <TextInput
                  style={styles.otpInput}
                  placeholder="000000"
                  placeholderTextColor="#A0AEC0"
                  value={otpCode}
                  onChangeText={(val) => {
                    const cleaned = val.replace(/[^0-9]/g, '').slice(0, 6);
                    setOtpCode(cleaned);
                    if (localError) setLocalError(null);
                  }}
                  keyboardType="number-pad"
                  maxLength={6}
                  autoFocus
                />
              </View>

              <TouchableOpacity
                style={[
                  styles.primaryButton,
                  (isSubmitting || otpCode.length !== 6 || timerSecs <= 0) && styles.disabledButton,
                ]}
                onPress={handleVerifyOtp}
                disabled={isSubmitting || otpCode.length !== 6 || timerSecs <= 0}
                activeOpacity={0.85}
              >
                {isSubmitting ? (
                  <ActivityIndicator color="#FFFFFF" size="small" />
                ) : (
                  <Text style={styles.primaryButtonText}>Activate Account</Text>
                )}
              </TouchableOpacity>

              <View style={styles.otpActionRow}>
                <TouchableOpacity
                  style={styles.resendBtn}
                  onPress={handleResendOtp}
                  disabled={resendCooldown > 0 || isSubmitting}
                >
                  <Text
                    style={[
                      styles.resendBtnText,
                      resendCooldown > 0 && { color: '#8A9E8F' },
                    ]}
                  >
                    {resendCooldown > 0 ? `Resend code in ${resendCooldown}s` : 'Resend Code'}
                  </Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={styles.editEmailBtn}
                  onPress={() => {
                    setStep('form');
                    setLocalError(null);
                    setSuccessNotice(null);
                  }}
                  disabled={isSubmitting}
                >
                  <Text style={styles.editEmailBtnText}>Change Email</Text>
                </TouchableOpacity>
              </View>
            </View>
          )}

          {/* Footer Navigation */}
          <View style={styles.footerRow}>
            <Text style={styles.footerText}>Already have an account?</Text>
            <TouchableOpacity onPress={() => onNavigate('login')}>
              <Text style={styles.footerLink}>Sign In</Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
};

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#F5F7F5',
  },
  keyboardView: {
    flex: 1,
  },
  scrollContent: {
    paddingHorizontal: 24,
    paddingTop: 24,
    paddingBottom: 40,
  },
  brandHeader: {
    alignItems: 'center',
    marginBottom: 24,
  },
  logoBadge: {
    width: 68,
    height: 68,
    borderRadius: 20,
    backgroundColor: '#E6EFE8',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 12,
  },
  brandTitle: {
    fontSize: 26,
    fontWeight: '800',
    color: '#233529',
    letterSpacing: -0.5,
  },
  tagline: {
    fontSize: 13,
    color: '#68806E',
    marginTop: 4,
    textAlign: 'center',
  },
  errorCard: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    backgroundColor: '#FDECEC',
    padding: 12,
    borderRadius: 12,
    marginBottom: 16,
    gap: 8,
    borderWidth: 1,
    borderColor: '#F8B4B4',
  },
  errorContent: {
    flex: 1,
    gap: 4,
  },
  errorTitle: {
    color: '#D9534F',
    fontSize: 13,
    fontWeight: '800',
    letterSpacing: -0.2,
  },
  errorText: {
    color: '#D9534F',
    fontSize: 13,
    fontWeight: '600',
    lineHeight: 18,
  },
  errorActionButton: {
    alignSelf: 'flex-start',
    backgroundColor: '#2D4A36',
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 8,
    marginTop: 4,
  },
  errorActionButtonText: {
    color: '#FFFFFF',
    fontSize: 12,
    fontWeight: '700',
  },
  successCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#E6F4EA',
    padding: 12,
    borderRadius: 12,
    marginBottom: 16,
    gap: 8,
    borderWidth: 1,
    borderColor: '#A8D5B5',
  },
  successText: {
    color: '#2F855A',
    fontSize: 13,
    fontWeight: '600',
    flex: 1,
  },
  socialGroup: {
    gap: 10,
    marginBottom: 16,
  },
  socialButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#FFFFFF',
    paddingVertical: 13,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#D4E0D7',
    gap: 10,
  },
  socialButtonText: {
    fontSize: 14,
    fontWeight: '600',
    color: '#233529',
  },
  dividerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginVertical: 14,
  },
  dividerLine: {
    flex: 1,
    height: 1,
    backgroundColor: '#D4E0D7',
  },
  dividerText: {
    paddingHorizontal: 12,
    fontSize: 12,
    color: '#68806E',
    fontWeight: '500',
  },
  formGroup: {
    gap: 12,
  },
  inputContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#D4E0D7',
    paddingHorizontal: 14,
    height: 52,
  },
  inputIcon: {
    marginRight: 10,
  },
  input: {
    flex: 1,
    fontSize: 15,
    color: '#233529',
    height: '100%',
  },
  eyeBtn: {
    padding: 6,
  },
  primaryButton: {
    backgroundColor: '#4A6B53',
    paddingVertical: 15,
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 8,
  },
  disabledButton: {
    opacity: 0.6,
  },
  primaryButtonText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: '700',
  },
  // OTP Card
  otpCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 20,
    padding: 24,
    alignItems: 'center',
    borderWidth: 1,
    borderColor: '#D4E0D7',
    marginTop: 8,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.05,
    shadowRadius: 8,
    elevation: 3,
  },
  otpIconBadge: {
    width: 60,
    height: 60,
    borderRadius: 30,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 14,
  },
  otpTitle: {
    fontSize: 20,
    fontWeight: '800',
    color: '#233529',
    marginBottom: 6,
  },
  otpDescription: {
    fontSize: 13,
    color: '#68806E',
    textAlign: 'center',
    marginBottom: 14,
    lineHeight: 18,
  },
  otpTimerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginBottom: 16,
  },
  otpTimerText: {
    fontSize: 13,
    color: '#68806E',
  },
  otpInputWrapper: {
    width: '100%',
    marginBottom: 16,
  },
  otpInput: {
    backgroundColor: '#F7FAFC',
    borderWidth: 2,
    borderColor: '#4A6B53',
    borderRadius: 14,
    paddingVertical: 14,
    textAlign: 'center',
    fontSize: 28,
    letterSpacing: 10,
    fontWeight: '800',
    color: '#233529',
    fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace',
  },
  otpActionRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    width: '100%',
    marginTop: 18,
    paddingHorizontal: 4,
  },
  resendBtn: {
    paddingVertical: 8,
  },
  resendBtnText: {
    fontSize: 13,
    color: '#4A6B53',
    fontWeight: '700',
  },
  editEmailBtn: {
    paddingVertical: 8,
  },
  editEmailBtnText: {
    fontSize: 13,
    color: '#68806E',
    fontWeight: '600',
  },
  footerRow: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    gap: 6,
    marginTop: 24,
  },
  footerText: {
    fontSize: 13,
    color: '#68806E',
  },
  footerLink: {
    fontSize: 13,
    fontWeight: '700',
    color: '#4A6B53',
  },
});
