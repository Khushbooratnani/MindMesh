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
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { MindMeshLogo } from '../components/MindMeshLogo';
import { ScreenId } from '../types';
import {
  requestPasswordResetOtp,
  verifyPasswordResetOtp,
  resetPasswordWithOtp,
} from '../services/apiClient';

interface ForgotPasswordScreenProps {
  onNavigate: (id: ScreenId) => void;
}

type ResetStep = 'email' | 'otp' | 'new_password' | 'success';

export const ForgotPasswordScreen: React.FC<ForgotPasswordScreenProps> = ({ onNavigate }) => {
  const [step, setStep] = useState<ResetStep>('email');

  // Step 1: Email
  const [email, setEmail] = useState('');

  // Step 2: OTP
  const [otp, setOtp] = useState('');
  const [resetToken, setResetToken] = useState<string | null>(null);
  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const [expirySeconds, setExpirySeconds] = useState(300);

  // Step 3: Password
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  // UI States
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);

  const cooldownTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const expiryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Cooldown timer effect
  useEffect(() => {
    if (cooldownSeconds > 0) {
      cooldownTimerRef.current = setTimeout(() => {
        setCooldownSeconds((prev) => prev - 1);
      }, 1000);
    }
    return () => {
      if (cooldownTimerRef.current) clearTimeout(cooldownTimerRef.current);
    };
  }, [cooldownSeconds]);

  // OTP expiry countdown effect
  useEffect(() => {
    if (step === 'otp' && expirySeconds > 0) {
      expiryTimerRef.current = setTimeout(() => {
        setExpirySeconds((prev) => prev - 1);
      }, 1000);
    }
    return () => {
      if (expiryTimerRef.current) clearTimeout(expiryTimerRef.current);
    };
  }, [step, expirySeconds]);

  const formatCountdown = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  // -------------------------------------------------------------
  // STEP 1: Request OTP
  // -------------------------------------------------------------
  const handleRequestOtp = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail || !cleanEmail.includes('@')) {
      setErrorMessage('Please enter a valid email address.');
      return;
    }

    setIsLoading(true);
    try {
      const res = await requestPasswordResetOtp(cleanEmail);
      setInfoMessage(res.message);
      setStep('otp');
      setCooldownSeconds(60);
      setExpirySeconds(300);
      setOtp('');
    } catch (err: any) {
      setErrorMessage(err.message || 'Unable to request verification code.');
    } finally {
      setIsLoading(false);
    }
  };

  // -------------------------------------------------------------
  // Resend OTP with 60s cooldown
  // -------------------------------------------------------------
  const handleResendOtp = async () => {
    if (cooldownSeconds > 0 || isLoading) return;
    setErrorMessage(null);
    setInfoMessage(null);

    setIsLoading(true);
    try {
      const res = await requestPasswordResetOtp(email.trim().toLowerCase());
      setInfoMessage(res.message);
      setCooldownSeconds(60);
      setExpirySeconds(300);
      setOtp('');
    } catch (err: any) {
      setErrorMessage(err.message || 'Unable to resend code.');
    } finally {
      setIsLoading(false);
    }
  };

  // -------------------------------------------------------------
  // STEP 2: Verify OTP
  // -------------------------------------------------------------
  const handleVerifyOtp = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    const cleanOtp = otp.trim();
    if (cleanOtp.length !== 6) {
      setErrorMessage('Please enter the 6-digit verification code.');
      return;
    }

    setIsLoading(true);
    try {
      const res = await verifyPasswordResetOtp(email.trim().toLowerCase(), cleanOtp);
      setResetToken(res.reset_token);
      setStep('new_password');
    } catch (err: any) {
      setErrorMessage(err.message || 'Invalid or expired verification code.');
    } finally {
      setIsLoading(false);
    }
  };

  // -------------------------------------------------------------
  // STEP 3: Set New Password
  // -------------------------------------------------------------
  const handleResetPassword = async () => {
    setErrorMessage(null);
    setInfoMessage(null);

    if (newPassword.length < 8) {
      setErrorMessage('Password must be at least 8 characters long.');
      return;
    }
    if (!/[A-Za-z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setErrorMessage('Password must contain at least one letter and one number.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage('Passwords do not match. Please re-enter.');
      return;
    }
    if (!resetToken) {
      setErrorMessage('Reset token expired. Please restart the verification process.');
      setStep('email');
      return;
    }

    setIsLoading(true);
    try {
      await resetPasswordWithOtp(email.trim().toLowerCase(), resetToken, newPassword);
      setStep('success');
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to update password.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        style={styles.container}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
        >
          {/* Header & Logo */}
          <View style={styles.header}>
            <MindMeshLogo size="md" withText={true} />
            <Text style={styles.mainTitle}>
              {step === 'email' && 'Reset Your Password'}
              {step === 'otp' && 'Enter Verification Code'}
              {step === 'new_password' && 'Create New Password'}
              {step === 'success' && 'Password Updated!'}
            </Text>
            <Text style={styles.subtitle}>
              {step === 'email' &&
                'Enter the email address registered with MindMesh to receive a 6-digit verification code.'}
              {step === 'otp' &&
                `We sent a 6-digit code to ${email.trim()}. It will expire in ${formatCountdown(expirySeconds)}.`}
              {step === 'new_password' &&
                'Enter your new account password. It must be at least 8 characters with letters and numbers.'}
              {step === 'success' &&
                'Your account password has been securely updated. You can now log in.'}
            </Text>
          </View>

          {/* Error Banner */}
          {errorMessage ? (
            <View style={styles.errorCard}>
              <Ionicons name="alert-circle" size={18} color="#D9534F" />
              <Text style={styles.errorText}>{errorMessage}</Text>
            </View>
          ) : null}

          {/* Info Banner */}
          {infoMessage ? (
            <View style={styles.infoCard}>
              <Ionicons name="information-circle-outline" size={18} color="#2D4A36" />
              <Text style={styles.infoText}>{infoMessage}</Text>
            </View>
          ) : null}

          {/* ========================================================= */}
          {/* STEP 1: Email Input */}
          {/* ========================================================= */}
          {step === 'email' && (
            <View style={styles.formGroup}>
              <View style={styles.inputContainer}>
                <Ionicons name="mail-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                <TextInput
                  style={styles.input}
                  placeholder="name@example.com"
                  placeholderTextColor="#8A9E8F"
                  value={email}
                  onChangeText={(text) => {
                    setEmail(text);
                    if (errorMessage) setErrorMessage(null);
                  }}
                  autoCapitalize="none"
                  keyboardType="email-address"
                  autoComplete="email"
                  editable={!isLoading}
                />
              </View>

              <TouchableOpacity
                style={[
                  styles.primaryButton,
                  (!email.trim() || isLoading) && styles.primaryButtonDisabled,
                ]}
                onPress={handleRequestOtp}
                disabled={!email.trim() || isLoading}
                activeOpacity={0.88}
              >
                {isLoading ? (
                  <ActivityIndicator size="small" color="#FFFFFF" />
                ) : (
                  <>
                    <Text style={styles.primaryButtonText}>Send Verification Code</Text>
                    <Ionicons name="arrow-forward" size={18} color="#FFFFFF" />
                  </>
                )}
              </TouchableOpacity>

              <TouchableOpacity
                style={styles.backButton}
                onPress={() => onNavigate('login')}
                activeOpacity={0.7}
              >
                <Ionicons name="arrow-back" size={16} color="#5E7A64" />
                <Text style={styles.backButtonText}>Back to Log In</Text>
              </TouchableOpacity>
            </View>
          )}

          {/* ========================================================= */}
          {/* STEP 2: OTP Verification */}
          {/* ========================================================= */}
          {step === 'otp' && (
            <View style={styles.formGroup}>
              <View style={styles.inputContainer}>
                <Ionicons name="key-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                <TextInput
                  style={[styles.input, styles.otpInput]}
                  placeholder="000000"
                  placeholderTextColor="#8A9E8F"
                  value={otp}
                  onChangeText={(text) => {
                    const clean = text.replace(/[^0-9]/g, '').slice(0, 6);
                    setOtp(clean);
                    if (errorMessage) setErrorMessage(null);
                  }}
                  keyboardType="number-pad"
                  maxLength={6}
                  editable={!isLoading}
                />
              </View>

              <View style={styles.resendRow}>
                <Text style={styles.expiryText}>
                  Code expires in: <Text style={styles.expiryBold}>{formatCountdown(expirySeconds)}</Text>
                </Text>

                <TouchableOpacity
                  onPress={handleResendOtp}
                  disabled={cooldownSeconds > 0 || isLoading}
                  activeOpacity={0.7}
                >
                  <Text
                    style={[
                      styles.resendText,
                      (cooldownSeconds > 0 || isLoading) && styles.resendTextDisabled,
                    ]}
                  >
                    {cooldownSeconds > 0 ? `Resend code in ${cooldownSeconds}s` : 'Resend code'}
                  </Text>
                </TouchableOpacity>
              </View>

              <TouchableOpacity
                style={[
                  styles.primaryButton,
                  (otp.length !== 6 || isLoading) && styles.primaryButtonDisabled,
                ]}
                onPress={handleVerifyOtp}
                disabled={otp.length !== 6 || isLoading}
                activeOpacity={0.88}
              >
                {isLoading ? (
                  <ActivityIndicator size="small" color="#FFFFFF" />
                ) : (
                  <>
                    <Text style={styles.primaryButtonText}>Verify Code</Text>
                    <Ionicons name="checkmark-outline" size={18} color="#FFFFFF" />
                  </>
                )}
              </TouchableOpacity>

              <TouchableOpacity
                style={styles.backButton}
                onPress={() => setStep('email')}
                activeOpacity={0.7}
              >
                <Ionicons name="arrow-back" size={16} color="#5E7A64" />
                <Text style={styles.backButtonText}>Change Email Address</Text>
              </TouchableOpacity>
            </View>
          )}

          {/* ========================================================= */}
          {/* STEP 3: Set New Password */}
          {/* ========================================================= */}
          {step === 'new_password' && (
            <View style={styles.formGroup}>
              <View style={styles.inputContainer}>
                <Ionicons name="lock-closed-outline" size={18} color="#5E7A64" style={styles.inputIcon} />
                <TextInput
                  style={styles.input}
                  placeholder="New password (min 8 chars)"
                  placeholderTextColor="#8A9E8F"
                  value={newPassword}
                  onChangeText={(text) => {
                    setNewPassword(text);
                    if (errorMessage) setErrorMessage(null);
                  }}
                  secureTextEntry={!showPassword}
                  autoCapitalize="none"
                  editable={!isLoading}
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
                  placeholder="Confirm new password"
                  placeholderTextColor="#8A9E8F"
                  value={confirmPassword}
                  onChangeText={(text) => {
                    setConfirmPassword(text);
                    if (errorMessage) setErrorMessage(null);
                  }}
                  secureTextEntry={!showPassword}
                  autoCapitalize="none"
                  editable={!isLoading}
                />
              </View>

              {/* Password Requirements Checklist */}
              <View style={styles.requirementsCard}>
                <View style={styles.reqRow}>
                  <Ionicons
                    name={newPassword.length >= 8 ? 'checkmark-circle' : 'ellipse-outline'}
                    size={14}
                    color={newPassword.length >= 8 ? '#16A34A' : '#8B9E90'}
                  />
                  <Text style={styles.reqText}>At least 8 characters</Text>
                </View>
                <View style={styles.reqRow}>
                  <Ionicons
                    name={/[A-Za-z]/.test(newPassword) ? 'checkmark-circle' : 'ellipse-outline'}
                    size={14}
                    color={/[A-Za-z]/.test(newPassword) ? '#16A34A' : '#8B9E90'}
                  />
                  <Text style={styles.reqText}>Contains letters</Text>
                </View>
                <View style={styles.reqRow}>
                  <Ionicons
                    name={/\d/.test(newPassword) ? 'checkmark-circle' : 'ellipse-outline'}
                    size={14}
                    color={/\d/.test(newPassword) ? '#16A34A' : '#8B9E90'}
                  />
                  <Text style={styles.reqText}>Contains at least one number</Text>
                </View>
                <View style={styles.reqRow}>
                  <Ionicons
                    name={
                      newPassword && confirmPassword && newPassword === confirmPassword
                        ? 'checkmark-circle'
                        : 'ellipse-outline'
                    }
                    size={14}
                    color={
                      newPassword && confirmPassword && newPassword === confirmPassword
                        ? '#16A34A'
                        : '#8B9E90'
                    }
                  />
                  <Text style={styles.reqText}>Passwords match</Text>
                </View>
              </View>

              <TouchableOpacity
                style={[
                  styles.primaryButton,
                  (!newPassword || !confirmPassword || isLoading) && styles.primaryButtonDisabled,
                ]}
                onPress={handleResetPassword}
                disabled={!newPassword || !confirmPassword || isLoading}
                activeOpacity={0.88}
              >
                {isLoading ? (
                  <ActivityIndicator size="small" color="#FFFFFF" />
                ) : (
                  <>
                    <Text style={styles.primaryButtonText}>Update Password</Text>
                    <Ionicons name="arrow-forward" size={18} color="#FFFFFF" />
                  </>
                )}
              </TouchableOpacity>
            </View>
          )}

          {/* ========================================================= */}
          {/* STEP 4: Success Confirmation */}
          {/* ========================================================= */}
          {step === 'success' && (
            <View style={styles.successCard}>
              <View style={styles.successIconCircle}>
                <Ionicons name="checkmark-circle" size={44} color="#16A34A" />
              </View>
              <Text style={styles.successTitle}>Password Reset Complete</Text>
              <Text style={styles.successText}>
                Your MindMesh account password has been successfully updated. All previous sessions have been revoked.
              </Text>
              <TouchableOpacity
                style={styles.primaryButton}
                onPress={() => onNavigate('login')}
                activeOpacity={0.88}
              >
                <Text style={styles.primaryButtonText}>Log In with New Password</Text>
                <Ionicons name="arrow-forward" size={18} color="#FFFFFF" />
              </TouchableOpacity>
            </View>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
};

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#FAF7F0',
  },
  container: {
    flex: 1,
  },
  scrollContent: {
    paddingHorizontal: 24,
    paddingVertical: 24,
    justifyContent: 'center',
    minHeight: '100%',
  },
  header: {
    alignItems: 'center',
    marginBottom: 24,
  },
  mainTitle: {
    fontSize: 22,
    fontWeight: '800',
    color: '#233529',
    marginTop: 16,
    letterSpacing: -0.4,
    textAlign: 'center',
  },
  subtitle: {
    fontSize: 13,
    color: '#5E7A64',
    textAlign: 'center',
    marginTop: 8,
    lineHeight: 18,
    paddingHorizontal: 12,
  },
  errorCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FDF2F2',
    borderWidth: 1,
    borderColor: '#F5C6CB',
    borderRadius: 14,
    padding: 12,
    gap: 10,
    marginBottom: 16,
  },
  errorText: {
    flex: 1,
    fontSize: 12,
    fontWeight: '600',
    color: '#D9534F',
    lineHeight: 16,
  },
  infoCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EAF2EC',
    borderWidth: 1,
    borderColor: '#CFE3D3',
    borderRadius: 14,
    padding: 12,
    gap: 10,
    marginBottom: 16,
  },
  infoText: {
    flex: 1,
    fontSize: 12,
    fontWeight: '600',
    color: '#2D4A36',
    lineHeight: 16,
  },
  formGroup: {
    gap: 14,
  },
  inputContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#D5CDBC',
    borderRadius: 18,
    paddingHorizontal: 14,
    paddingVertical: 4,
  },
  inputIcon: {
    marginRight: 10,
  },
  input: {
    flex: 1,
    fontSize: 14,
    color: '#233529',
    paddingVertical: 12,
  },
  otpInput: {
    fontSize: 22,
    letterSpacing: 10,
    fontWeight: '700',
    textAlign: 'center',
  },
  eyeBtn: {
    padding: 8,
  },
  resendRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: 4,
    marginTop: -4,
  },
  expiryText: {
    fontSize: 12,
    color: '#5E7A64',
  },
  expiryBold: {
    fontWeight: '700',
    color: '#233529',
  },
  resendText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#4A6B53',
  },
  resendTextDisabled: {
    color: '#A8BCAD',
  },
  requirementsCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 14,
    padding: 12,
    borderWidth: 1,
    borderColor: '#E2DDD2',
    gap: 6,
  },
  reqRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  reqText: {
    fontSize: 11,
    color: '#5E7A64',
    fontWeight: '600',
  },
  primaryButton: {
    backgroundColor: '#4A6B53',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 16,
    borderRadius: 20,
    gap: 8,
    marginTop: 6,
    shadowColor: '#4A6B53',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.25,
    shadowRadius: 8,
    elevation: 3,
    width: '100%',
  },
  primaryButtonDisabled: {
    backgroundColor: '#A8BCAD',
    shadowOpacity: 0.05,
  },
  primaryButtonText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: '700',
    letterSpacing: 0.3,
  },
  backButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 10,
    marginTop: 4,
  },
  backButtonText: {
    fontSize: 13,
    fontWeight: '700',
    color: '#5E7A64',
  },
  successCard: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#E5DFD5',
    borderRadius: 20,
    padding: 24,
    alignItems: 'center',
    gap: 12,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.04,
    shadowRadius: 6,
    elevation: 2,
  },
  successIconCircle: {
    width: 68,
    height: 68,
    borderRadius: 34,
    backgroundColor: '#DCFCE7',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 4,
  },
  successTitle: {
    fontSize: 18,
    fontWeight: '800',
    color: '#233529',
  },
  successText: {
    fontSize: 13,
    color: '#5E7A64',
    textAlign: 'center',
    lineHeight: 18,
    marginBottom: 8,
  },
});
