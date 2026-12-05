import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  StyleSheet,
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  useWindowDimensions,
  ScrollView,
  Alert,
  Image,
  Modal,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useAuth } from '../auth/AuthContext';
import { ScreenId } from '../types';
import { FloatingBottomDock } from '../components/FloatingBottomDock';
import {
  getLockerMemories,
  recoverLockerPassword,
  changeLockerPassword,
  getLockerSecurityQuestions,
  setupLockerSecurityQuestions,
  recoverLockerWithQuestions,
  listEncryptedCloudMemories,
  deleteEncryptedCloudMemory,
  deleteMemory,
  fetchEncryptedCloudMediaDataUri,
} from '../services/apiClient';
import { deviceKeyManager } from '../local_first/deviceKeyManager';
import { localFirstAdapter } from '../local_first/localFirstAdapter';
import { ImageViewerModal } from '../components/ImageViewerModal';
import { AuthenticatedMediaImage } from '../components/AuthenticatedMediaImage';
import { AudioMemoryPlayer } from '../components/AudioMemoryPlayer';
import { LockerAiChatModal } from '../components/LockerAiChatModal';
import { ConsentGate } from '../local_first/ConsentGate';
import { EphemeralAiConsent } from '../local_first/types';
import { resolveMediaUrl } from '../services/memoryAdapter';
import { createAudioPlayer } from 'expo-audio';

export const STANDARD_SECURITY_QUESTIONS = [
  { id: 'q1', text: 'What was the name of your first school?' },
  { id: 'q2', text: 'What was your childhood nickname?' },
  { id: 'q3', text: 'What was the name of your first pet?' },
  { id: 'q4', text: 'What was your first teacher\'s name?' },
  { id: 'q5', text: 'What is a memorable place from your childhood?' },
];

interface LockerProps {
  onNavigate: (id: ScreenId, params?: any) => void;
}

interface LockerMemoryItem {
  id: string;
  raw_payload: string;
  media_type: 'text' | 'image' | 'audio';
  media_uri?: string;
  media_blob_id?: string;
  ai_summary?: string;
  transcript?: string;
  title?: string;
  received_at?: string;
  user_context?: string;
  is_local_first: boolean;
  storage_mode?: 'DEVICE' | 'ENCRYPTED_CLOUD';
}

export const LockerScreen: React.FC<LockerProps> = ({ onNavigate }) => {
  const { width: windowWidth } = useWindowDimensions();
  const isMobile = Platform.OS !== 'web' || windowWidth < 768;
  const {
    user,
    lockerExists,
    isLockerUnlocked,
    isLockerLoading,
    error,
    clearError,
    checkLocker,
    createLocker,
    unlockLocker,
    lockLocker,
  } = useAuth();

  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [localError, setLocalError] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  // Private memory state
  const [memories, setMemories] = useState<LockerMemoryItem[]>([]);
  const [allMemories, setAllMemories] = useState<LockerMemoryItem[]>([]);
  const [loadingMemories, setLoadingMemories] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');

  // Detail view state
  const [selectedDetailMemory, setSelectedDetailMemory] = useState<LockerMemoryItem | null>(null);

  // Full-screen image viewer state
  const [viewerImageUri, setViewerImageUri] = useState<string | null>(null);
  const [viewerImageTitle, setViewerImageTitle] = useState<string | undefined>(undefined);

  // Audio player state
  const [isPlayingAudio, setIsPlayingAudio] = useState(false);
  const audioPlayerRef = useRef<any>(null);

  // Conversational Q&A state
  const [qaQuery, setQaQuery] = useState('');
  const [isAnsweringQa, setIsAnsweringQa] = useState(false);
  const [qaAnswer, setQaAnswer] = useState<string | null>(null);
  const [qaSourceRefs, setQaSourceRefs] = useState<Array<{ memory_id: string; title?: string; snippet: string }>>([]);
  const [showQaPanel, setShowQaPanel] = useState(false);
  const [isAiChatModalOpen, setIsAiChatModalOpen] = useState(false);

  // Consent Gate modal state
  const [consentModalVisible, setConsentModalVisible] = useState(false);
  const [consentPurpose, setConsentPurpose] = useState<
    | 'semantic_extraction'
    | 'embedding_generation'
    | 'question_answering'
    | 'image_understanding'
    | 'audio_transcription'
    | 'text_summarization'
  >('question_answering');
  const [consentPreviewText, setConsentPreviewText] = useState('');
  const [pendingAiAction, setPendingAiAction] = useState<(() => Promise<void>) | null>(null);

  // Recovery state
  const [isRecoveryMode, setIsRecoveryMode] = useState(false);
  const [recoveryKey, setRecoveryKey] = useState('');
  const [newRecoveryPassword, setNewRecoveryPassword] = useState('');

  // Change password state
  const [showChangePassword, setShowChangePassword] = useState(false);
  const [oldPassword, setOldPassword] = useState('');
  const [newPasswordVal, setNewPasswordVal] = useState('');
  const [confirmNewPasswordVal, setConfirmNewPasswordVal] = useState('');

  // Security questions state
  const [showSecurityQuestionRecovery, setShowSecurityQuestionRecovery] = useState(false);
  const [showSecurityQuestionSetup, setShowSecurityQuestionSetup] = useState(false);
  const [loadingQuestions, setLoadingQuestions] = useState(false);
  const [configuredQuestions, setConfiguredQuestions] = useState<{ question_id: string; question_text: string }[]>([]);
  const [recoveryAnswers, setRecoveryAnswers] = useState<{ [qId: string]: string }>({});
  const [recoveryNewPassword, setRecoveryNewPassword] = useState('');
  const [recoveryConfirmPassword, setRecoveryConfirmPassword] = useState('');

  // Initial setup & settings questions configuration state
  const [setupAnswers, setSetupAnswers] = useState<{ [qId: string]: string }>({});
  const [selectedQuestionIds, setSelectedQuestionIds] = useState<string[]>(['q1', 'q2', 'q3']);
  const [showSetupSecurityQuestionsFold, setShowSetupSecurityQuestionsFold] = useState(false);
  const [setupCurrentPassword, setSetupCurrentPassword] = useState('');

  useEffect(() => {
    checkLocker();
  }, [checkLocker]);

  // Load private memories whenever the locker is unlocked
  const loadPrivateMemories = useCallback(async () => {
    if (!isLockerUnlocked) return;
    setLoadingMemories(true);
    setLocalError('');
    try {
      // 1. Load phone-local encrypted memories (PATH A: Device-Only persistence)
      let localItems: LockerMemoryItem[] = [];
      try {
        const localMems = await localFirstAdapter.listPrivateMemories();
        localItems = localMems.map((m) => ({
          id: m.id,
          raw_payload: m.text,
          media_type: m.mediaType || (m.mediaUri ? 'image' : 'text'),
          media_uri: m.mediaUri,
          ai_summary: m.aiSummary,
          transcript: m.transcript,
          title: m.title,
          received_at: m.createdAt,
          user_context: m.title ? `Title: ${m.title}` : undefined,
          is_local_first: true,
        }));
      } catch (localErr) {
        console.warn('[LockerScreen] Could not read local encrypted vault:', localErr);
      }

      // 2. Load encrypted cloud memories from separate PostgreSQL database
      let cloudItems: LockerMemoryItem[] = [];
      try {
        const cloudMems = await listEncryptedCloudMemories();
        for (const cm of cloudMems) {
          let decryptedText = cm.ciphertext_payload;
          let decryptedTitle = 'Cloud Memory';
          if (deviceKeyManager.isUnlocked()) {
            try {
              const plain = deviceKeyManager.decryptCloudPayload(cm.ciphertext_payload, cm.iv, cm.auth_tag);
              const parsed = JSON.parse(plain);
              decryptedText = parsed.text || plain;
              decryptedTitle = parsed.title || decryptedTitle;
            } catch (decErr: any) {
              console.warn('[LockerScreen] Could not decrypt cloud memory payload:', decErr?.message || 'Decryption failed');
              decryptedText = '[Encrypted Memory — Decryption Key Required]';
            }
          }

          let cloudMediaUri: string | undefined = undefined;
          if (cm.media_blob_id && (cm.media_type === 'image' || cm.media_type === 'audio') && deviceKeyManager.isUnlocked()) {
            try {
              cloudMediaUri = await fetchEncryptedCloudMediaDataUri(cm.media_blob_id);
            } catch (mediaErr: any) {
              console.warn(`[LockerScreen] Could not fetch encrypted cloud media ${cm.media_blob_id}:`, mediaErr?.message || mediaErr);
            }
          }

          cloudItems.push({
            id: cm.id,
            raw_payload: decryptedText,
            media_type: cm.media_type || 'text',
            media_uri: cloudMediaUri,
            media_blob_id: cm.media_blob_id,
            title: decryptedTitle,
            received_at: cm.created_at,
            storage_mode: 'ENCRYPTED_CLOUD',
            is_local_first: false,
          });
        }
      } catch (cloudErr) {
        console.warn('[LockerScreen] Encrypted cloud vault fetch warning:', cloudErr);
      }

      // 3. Load legacy server private memories (Package A fallback)
      let legacyItems: LockerMemoryItem[] = [];
      try {
        const data = await getLockerMemories();
        legacyItems = (data.items || []).map((item: any) => ({
          id: item.id,
          raw_payload: item.raw_payload,
          media_type: item.media_type || 'note',
          media_uri: resolveMediaUrl(item.media_url, item.storage_key),
          received_at: item.received_at,
          user_context: item.user_context,
          is_local_first: false,
        }));
      } catch (legacyErr: any) {
        console.warn('[LockerScreen] Legacy server locker unavailable:', legacyErr);
      }

      const merged = [...localItems, ...cloudItems, ...legacyItems];
      setAllMemories(merged);
      setMemories(merged);
    } catch (e: any) {
      if (e.message && (e.message.includes('401') || e.message.includes('403') || e.message.includes('timeout'))) {
        await lockLocker();
        setLocalError('Locker session expired. Please unlock again.');
      } else {
        setLocalError(e.message || 'Failed to load private memories');
      }
    } finally {
      setLoadingMemories(false);
    }
  }, [isLockerUnlocked, lockLocker]);

  // Filter memories locally when searchQuery changes
  useEffect(() => {
    if (!searchQuery.trim()) {
      setMemories(allMemories);
      return;
    }
    const q = searchQuery.toLowerCase();
    const filtered = allMemories.filter((m) => {
      const textMatch = (m.raw_payload || '').toLowerCase().includes(q);
      const ctxMatch = (m.user_context || '').toLowerCase().includes(q);
      const titleMatch = (m.title || '').toLowerCase().includes(q);
      const summaryMatch = (m.ai_summary || '').toLowerCase().includes(q);
      return textMatch || ctxMatch || titleMatch || summaryMatch;
    });
    setMemories(filtered);
  }, [searchQuery, allMemories]);

  // Immediate state cleanup when locker locks
  useEffect(() => {
    if (isLockerUnlocked) {
      loadPrivateMemories();
    } else {
      setMemories([]);
      setAllMemories([]);
      setSearchQuery('');
      setSelectedDetailMemory(null);
      setQaAnswer(null);
      setQaQuery('');
      setQaSourceRefs([]);
      if (audioPlayerRef.current) {
        try {
          audioPlayerRef.current.pause();
        } catch {}
        audioPlayerRef.current = null;
      }
      setIsPlayingAudio(false);
    }
  }, [isLockerUnlocked, loadPrivateMemories]);

  // Immediate Lock Now handler
  const handleLockNow = async () => {
    // 1. Immediately wipe all decrypted state from memory
    setMemories([]);
    setAllMemories([]);
    setSelectedDetailMemory(null);
    setQaAnswer(null);
    setQaQuery('');
    setQaSourceRefs([]);
    if (audioPlayerRef.current) {
      try {
        audioPlayerRef.current.pause();
      } catch {}
      audioPlayerRef.current = null;
    }
    setIsPlayingAudio(false);

    // 2. Enforce local security lock immediately
    await lockLocker();
  };

  const handleAction = async () => {
    setLocalError('');
    setSuccessMessage('');
    clearError();

    try {
      if (!lockerExists) {
        if (!password || password.length < 8) {
          setLocalError('Password must be at least 8 characters');
          return;
        }
        if (password !== confirmPassword) {
          setLocalError('Passwords do not match');
          return;
        }

        // Validate mandatory security questions enrollment (minimum 3 required)
        const selectedQ = STANDARD_SECURITY_QUESTIONS.filter((q) =>
          selectedQuestionIds.includes(q.id)
        );
        const filledAnswers = selectedQ
          .map((q) => ({
            question_id: q.id,
            question_text: q.text,
            answer: (setupAnswers[q.id] || '').trim(),
          }))
          .filter((q) => q.answer.length > 0);

        if (filledAnswers.length < 3) {
          setLocalError('Security Questions enrollment is mandatory. Please select and answer at least 3 security questions.');
          return;
        }

        const res = await createLocker(password, filledAnswers);
        setPassword('');
        setConfirmPassword('');

        try {
          await setupLockerSecurityQuestions(filledAnswers);
          if (deviceKeyManager.isUnlocked()) {
            const combinedSecret = filledAnswers
              .map((a) => a.answer.toLowerCase())
              .sort()
              .join('::');
            await deviceKeyManager.createRecoveryEnvelope(combinedSecret, user?.id);
          }
        } catch (secErr: any) {
          console.warn('[LockerScreen] Security question setup note during creation:', secErr?.message || 'Setup error');
        }

        const key = (res as any)?.recoveryKey;
        if (key) {
          Alert.alert(
            'Locker Initialized',
            `IMPORTANT: Save your recovery key securely. If you ever forget your locker password, this is the emergency way to restore access:\n\n${key}`,
            [{ text: 'I Have Saved It' }]
          );
        }
      } else if (!isLockerUnlocked) {
        if (!password) {
          setLocalError('Please enter password');
          return;
        }
        await unlockLocker(password);
        setPassword('');
      } else {
        await handleLockNow();
      }
    } catch (e: any) {
      setLocalError(e.message || 'Operation failed');
    }
  };

  const handleRecover = async () => {
    setLocalError('');
    setSuccessMessage('');
    if (!recoveryKey.trim() || !newRecoveryPassword.trim()) {
      setLocalError('Please fill in both your recovery key and new password');
      return;
    }
    if (newRecoveryPassword.length < 8) {
      setLocalError('New password must be at least 8 characters');
      return;
    }

    try {
      const res = await recoverLockerPassword(recoveryKey.trim(), newRecoveryPassword.trim());
      setIsRecoveryMode(false);
      setRecoveryKey('');
      setNewRecoveryPassword('');
      Alert.alert(
        'Password Recovered',
        `Your password has been reset! A new rotated recovery key has been generated:\n\n${res.new_recovery_key}\n\nPlease store this new key in a safe place. Your old key is now invalidated.`,
        [{ text: 'OK' }]
      );
      setSuccessMessage('Password recovered successfully. You may now unlock.');
    } catch (e: any) {
      setLocalError(e.message || 'Recovery failed. Check your recovery key.');
    }
  };

  const handleChangePassword = async () => {
    setLocalError('');
    setSuccessMessage('');
    if (!oldPassword || !newPasswordVal || !confirmNewPasswordVal) {
      setLocalError('Please fill in current password, new password, and confirm new password.');
      return;
    }
    if (newPasswordVal.length < 8) {
      setLocalError('New password must be at least 8 characters long.');
      return;
    }
    if (newPasswordVal !== confirmNewPasswordVal) {
      setLocalError('New password and confirm password do not match.');
      return;
    }

    try {
      await changeLockerPassword(oldPassword, newPasswordVal);
      try {
        await deviceKeyManager.rotatePassword(oldPassword, newPasswordVal, user?.id);
      } catch (keyErr: any) {
        console.warn('[LockerScreen] Local device key rotation warning:', keyErr?.message || 'Key rotation failed');
      }
      setShowChangePassword(false);
      setOldPassword('');
      setNewPasswordVal('');
      setConfirmNewPasswordVal('');
      lockLocker();
      Alert.alert(
        'Password Updated',
        'Your Private Locker password has been updated. Please unlock with your new password.',
        [{ text: 'OK' }]
      );
      setSuccessMessage('Locker password updated successfully. Please unlock.');
    } catch (e: any) {
      setLocalError(e.message || 'Failed to change password. Verify your current password.');
    }
  };

  const handleOpenSecurityQuestionRecovery = async () => {
    setLocalError('');
    setSuccessMessage('');
    setLoadingQuestions(true);
    try {
      const qList = await getLockerSecurityQuestions();
      if (!qList || qList.length === 0) {
        Alert.alert(
          'No Security Questions Configured',
          'You have not configured security questions for your locker yet. Please use your Emergency Recovery Key to regain access.',
          [
            {
              text: 'Use Recovery Key',
              onPress: () => {
                setShowChangePassword(false);
                setIsRecoveryMode(true);
              },
            },
            { text: 'Cancel', style: 'cancel' },
          ]
        );
        return;
      }
      setConfiguredQuestions(qList);
      setRecoveryAnswers({});
      setRecoveryNewPassword('');
      setRecoveryConfirmPassword('');
      setShowSecurityQuestionRecovery(true);
      setShowChangePassword(false);
    } catch (e: any) {
      setLocalError(e.message || 'Failed to load configured security questions.');
    } finally {
      setLoadingQuestions(false);
    }
  };

  const handleRecoverWithSecurityQuestions = async () => {
    setLocalError('');
    setSuccessMessage('');
    if (!recoveryNewPassword || !recoveryConfirmPassword) {
      setLocalError('Please enter new password and confirmation.');
      return;
    }
    if (recoveryNewPassword.length < 8) {
      setLocalError('New password must be at least 8 characters long.');
      return;
    }
    if (recoveryNewPassword !== recoveryConfirmPassword) {
      setLocalError('New password and confirmation do not match.');
      return;
    }

    const answersPayload = configuredQuestions.map((q) => ({
      question_id: q.question_id,
      answer: (recoveryAnswers[q.question_id] || '').trim(),
    }));

    const missing = answersPayload.some((a) => !a.answer);
    if (missing) {
      setLocalError('Please provide an answer for every security question.');
      return;
    }

    try {
      await recoverLockerWithQuestions(answersPayload, recoveryNewPassword);
      // Attempt device recovery envelope unwrap to restore DEK
      const combinedSecret = answersPayload
        .map((a) => a.answer.toLowerCase())
        .sort()
        .join('::');
      try {
        await deviceKeyManager.recoverLockerKeyWithSecret(
          combinedSecret,
          recoveryNewPassword,
          user?.id
        );
      } catch (envErr: any) {
        console.warn('[LockerScreen] Device recovery envelope restoration note:', envErr?.message || 'Envelope restoration failed');
      }
      setShowSecurityQuestionRecovery(false);
      setRecoveryAnswers({});
      setRecoveryNewPassword('');
      setRecoveryConfirmPassword('');
      lockLocker();
      Alert.alert(
        'Password Recovered',
        'Your locker password has been successfully reset using your verified security questions! Please unlock your locker with your new password.',
        [{ text: 'OK' }]
      );
      setSuccessMessage('Password reset successfully. Please log in with your new password.');
    } catch (e: any) {
      setLocalError(e.message || 'Security question verification failed. Please check your answers.');
    }
  };

  const handleSaveSecurityQuestions = async () => {
    setLocalError('');
    setSuccessMessage('');
    if (!setupCurrentPassword) {
      setLocalError('Please enter your current locker password to verify identity.');
      return;
    }
    const selectedQuestions = STANDARD_SECURITY_QUESTIONS.filter((q) =>
      selectedQuestionIds.includes(q.id)
    );

    if (selectedQuestions.length < 3 || selectedQuestions.length > 5) {
      setLocalError('Please select between 3 and 5 security questions.');
      return;
    }

    const payload = selectedQuestions.map((q) => ({
      question_id: q.id,
      question_text: q.text,
      answer: (setupAnswers[q.id] || '').trim(),
    }));

    if (payload.some((q) => !q.answer)) {
      setLocalError('Please enter an answer for every selected security question.');
      return;
    }

    try {
      await setupLockerSecurityQuestions(payload, setupCurrentPassword);
      if (deviceKeyManager.isUnlocked()) {
        const combinedSecret = payload
          .map((a) => a.answer.toLowerCase())
          .sort()
          .join('::');
        await deviceKeyManager.createRecoveryEnvelope(combinedSecret, user?.id);
      }
      setShowSecurityQuestionSetup(false);
      setSetupCurrentPassword('');
      setSuccessMessage('Security questions successfully configured!');
      Alert.alert(
        'Security Questions Configured',
        `Successfully configured ${payload.length} security questions without resetting your password or encrypted memories.`,
        [{ text: 'OK' }]
      );
    } catch (e: any) {
      setLocalError(e.message || 'Failed to configure security questions.');
    }
  };

  // Audio Playback
  const handleToggleAudio = (audioUri?: string) => {
    if (!audioUri) return;
    if (audioPlayerRef.current) {
      if (isPlayingAudio) {
        audioPlayerRef.current.pause();
        setIsPlayingAudio(false);
      } else {
        audioPlayerRef.current.play();
        setIsPlayingAudio(true);
      }
      return;
    }

    try {
      const player = createAudioPlayer(audioUri);
      audioPlayerRef.current = player;
      player.play();
      setIsPlayingAudio(true);
      player.addListener('playbackStatusUpdate', (status: any) => {
        if (status.didJustFinish) {
          setIsPlayingAudio(false);
        }
      });
    } catch (err) {
      console.warn('[LockerScreen] Audio player error:', err);
      Alert.alert('Playback Error', 'Could not play private audio recording.');
    }
  };

  // Delete Private Memory End-to-End
  const handleDeletePrivateMemory = async (mem: LockerMemoryItem) => {
    const executeDelete = async () => {
      try {
        if (mem.storage_mode === 'ENCRYPTED_CLOUD') {
          await deleteEncryptedCloudMemory(mem.id);
        } else if (mem.is_local_first) {
          await localFirstAdapter.deletePrivateMemory(mem.id);
        } else {
          await deleteMemory(mem.id);
        }

        setSelectedDetailMemory(null);
        setAllMemories((prev) => prev.filter((m) => m.id !== mem.id));
        setMemories((prev) => prev.filter((m) => m.id !== mem.id));

        if (Platform.OS === 'web') {
          alert('Private memory deleted successfully.');
        } else {
          Alert.alert('Deleted', 'Private memory securely removed.');
        }
      } catch (delErr: any) {
        if (Platform.OS === 'web') {
          alert(delErr.message || 'Failed to delete memory.');
        } else {
          Alert.alert('Error', delErr.message || 'Failed to delete memory.');
        }
      }
    };

    if (Platform.OS === 'web') {
      const confirmed = window.confirm(
        'Are you sure you want to permanently delete this encrypted memory? This cannot be undone.'
      );
      if (confirmed) {
        await executeDelete();
      }
    } else {
      Alert.alert(
        'Delete Private Memory',
        'Are you sure you want to permanently delete this encrypted memory? This cannot be undone.',
        [
          { text: 'Cancel', style: 'cancel' },
          {
            text: 'Delete',
            style: 'destructive',
            onPress: executeDelete,
          },
        ]
      );
    }
  };

  // AI Summary Trigger
  const handleRequestAiSummary = (mem: LockerMemoryItem) => {
    const isImage = mem.media_type === 'image';
    setConsentPurpose(isImage ? 'image_understanding' : 'text_summarization');
    setConsentPreviewText(mem.raw_payload.slice(0, 150) || (isImage ? '[Private Image]' : '[Private Note]'));

    setPendingAiAction(() => async () => {
      try {
        let summaryText = '';
        if (isImage && mem.media_uri) {
          // Read base64
          const consentObj: EphemeralAiConsent = {
            consent_granted: true,
            purpose: 'image_understanding',
            retention_policy: 'immediate_destruction',
          };
          // Call understandImage
          const res = await localFirstAdapter.understandImage(mem.media_uri, consentObj);
          summaryText = res.summary || res.description;
        } else {
          const consentObj: EphemeralAiConsent = {
            consent_granted: true,
            purpose: 'text_summarization',
            retention_policy: 'immediate_destruction',
          };
          summaryText = await localFirstAdapter.summarizeText(mem.raw_payload, consentObj);
        }

        // Persist update in encrypted local storage
        await localFirstAdapter.updatePrivateMemory(mem.id, {
          aiSummary: summaryText,
        });

        // Update detail memory and list
        setSelectedDetailMemory((prev) => (prev ? { ...prev, ai_summary: summaryText } : null));
        await loadPrivateMemories();
      } catch (err: any) {
        Alert.alert('AI Processing Error', err.message || 'Could not generate AI summary.');
      }
    });

    setConsentModalVisible(true);
  };

  // Audio Transcription Trigger
  const handleRequestTranscription = (mem: LockerMemoryItem) => {
    if (!mem.media_uri) return;
    setConsentPurpose('audio_transcription');
    setConsentPreviewText('Audio voice recording');

    setPendingAiAction(() => async () => {
      try {
        const consentObj: EphemeralAiConsent = {
          consent_granted: true,
          purpose: 'audio_transcription',
          retention_policy: 'immediate_destruction',
        };
        const transcript = await localFirstAdapter.transcribeAudio(mem.media_uri!, consentObj);

        await localFirstAdapter.updatePrivateMemory(mem.id, {
          transcript,
        });

        setSelectedDetailMemory((prev) => (prev ? { ...prev, transcript } : null));
        await loadPrivateMemories();
      } catch (err: any) {
        Alert.alert('Transcription Error', err.message || 'Could not transcribe voice recording.');
      }
    });

    setConsentModalVisible(true);
  };

  // Conversational Q&A Trigger
  const handleAskLockerQa = async () => {
    if (!qaQuery.trim()) return;
    if (allMemories.length === 0) {
      setQaAnswer('Your Private Locker has no saved memories to answer from.');
      return;
    }

    setConsentPurpose('question_answering');
    setConsentPreviewText(`Question: "${qaQuery.trim()}"`);

    setPendingAiAction(() => async () => {
      setIsAnsweringQa(true);
      setQaAnswer(null);
      setQaSourceRefs([]);
      try {
        const consentObj: EphemeralAiConsent = {
          consent_granted: true,
          purpose: 'question_answering',
          retention_policy: 'immediate_destruction',
        };

        // Select candidate memories
        const candidateMemories = allMemories.map((m) => ({
          id: m.id,
          title: m.title || m.raw_payload.slice(0, 30),
          text: m.raw_payload,
          entities: {},
          semantics: {},
          createdAt: m.received_at || new Date().toISOString(),
          updatedAt: m.received_at || new Date().toISOString(),
        }));

        const result = await localFirstAdapter.answerQuestion(qaQuery.trim(), candidateMemories, consentObj);
        setQaAnswer(result.answer);
        setQaSourceRefs(result.sourceReferences || []);
      } catch (qaErr: any) {
        setQaAnswer(`Could not complete Q&A: ${qaErr.message || 'Server error'}`);
      } finally {
        setIsAnsweringQa(false);
      }
    });

    setConsentModalVisible(true);
  };

  // Handle Consent Modal Approval
  const handleConsentApproved = async (consent: EphemeralAiConsent) => {
    setConsentModalVisible(false);
    if (pendingAiAction) {
      const action = pendingAiAction;
      setPendingAiAction(null);
      await action();
    }
  };

  // -------------------------------------------------------------
  // RENDER DEDICATED PRIVATE MEMORY DETAIL VIEW
  // -------------------------------------------------------------
  const renderDetailModal = () => {
    if (!selectedDetailMemory || !isLockerUnlocked) return null;

    const mem = selectedDetailMemory;
    const isImage = mem.media_type === 'image' || Boolean(mem.media_uri && !mem.media_uri.includes('.m4a'));
    const isAudio = mem.media_type === 'audio' || Boolean(mem.media_uri && mem.media_uri.includes('.m4a'));

    return (
      <Modal
        visible={Boolean(selectedDetailMemory)}
        animationType="slide"
        onRequestClose={() => setSelectedDetailMemory(null)}
      >
        <SafeAreaView style={styles.detailContainer}>
          {/* Header */}
          <View style={styles.detailHeader}>
            <TouchableOpacity
              style={styles.detailBackBtn}
              onPress={() => setSelectedDetailMemory(null)}
              activeOpacity={0.8}
            >
              <Ionicons name="arrow-back" size={20} color="#4A6B53" />
              <Text style={styles.detailBackText}>Locker</Text>
            </TouchableOpacity>

            <View style={styles.detailHeaderTitleBox}>
              <Text style={styles.detailHeaderTitle} numberOfLines={1}>
                {mem.title || 'Private Memory'}
              </Text>
              <Text style={styles.detailHeaderSub}>Zero-Knowledge Encrypted</Text>
            </View>

            <TouchableOpacity
              style={styles.detailDeleteBtn}
              onPress={() => handleDeletePrivateMemory(mem)}
              activeOpacity={0.8}
            >
              <Ionicons name="trash-outline" size={20} color="#DC2626" />
            </TouchableOpacity>
          </View>

          <ScrollView style={styles.detailScroll} showsVerticalScrollIndicator={false}>
            {/* Badges Row */}
            <View style={styles.detailBadgeRow}>
              <View style={mem.is_local_first ? styles.deviceBadge : styles.privateBadge}>
                <Ionicons
                  name={mem.is_local_first ? 'phone-portrait-outline' : 'shield'}
                  size={13}
                  color={mem.is_local_first ? '#1D4ED8' : '#4A6B53'}
                />
                <Text style={mem.is_local_first ? styles.deviceBadgeText : styles.badgeText}>
                  {mem.is_local_first ? 'On-Device Storage' : 'Server Vault'}
                </Text>
              </View>

              <View style={styles.detailModalityBadge}>
                <Text style={styles.detailModalityText}>{mem.media_type.toUpperCase()}</Text>
              </View>

              <Text style={styles.detailDateText}>
                {mem.received_at ? new Date(mem.received_at).toLocaleString() : 'Recently Saved'}
              </Text>
            </View>

            {/* Image Preview with Zoom Trigger */}
            {mem.media_uri && isImage && (
              <View style={styles.detailImageSection}>
                <AuthenticatedMediaImage
                  uri={mem.media_uri}
                  title={mem.title || 'Private Image'}
                  onPress={() => {
                    setViewerImageUri(mem.media_uri!);
                    setViewerImageTitle(mem.title || 'Private Image');
                  }}
                  showZoomBadge
                  zoomLabel="Tap to Zoom Fullscreen"
                  minHeight={200}
                  maxHeight={380}
                />
              </View>
            )}

            {/* Audio Player */}
            {isAudio && mem.media_uri && (
              <AudioMemoryPlayer
                uri={mem.media_uri}
                title={mem.title || 'Private Voice Memo'}
              />
            )}

            {/* Full Text Content */}
            <View style={styles.detailSectionCard}>
              <Text style={styles.detailSectionLabel}>CONTENT</Text>
              <Text style={styles.detailMainContent} selectable>
                {mem.raw_payload || '[No Text Content]'}
              </Text>
            </View>

            {/* AI Summary Section */}
            <View style={styles.detailSectionCard}>
              <View style={styles.detailAiHeaderRow}>
                <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                  <Ionicons name="sparkles" size={16} color="#6366F1" style={{ marginRight: 6 }} />
                  <Text style={styles.detailSectionLabel}>AI SUMMARY</Text>
                </View>
                {!mem.ai_summary && (
                  <TouchableOpacity
                    style={styles.generateAiBtn}
                    onPress={() => handleRequestAiSummary(mem)}
                    activeOpacity={0.8}
                  >
                    <Ionicons name="bulb-outline" size={13} color="#6366F1" style={{ marginRight: 4 }} />
                    <Text style={styles.generateAiBtnText}>Generate</Text>
                  </TouchableOpacity>
                )}
              </View>

              {mem.ai_summary ? (
                <View style={styles.aiSummaryBox}>
                  <Text style={styles.aiSummaryText} selectable>
                    {mem.ai_summary}
                  </Text>
                </View>
              ) : (
                <Text style={styles.detailEmptyAiText}>
                  No AI summary generated yet. Tap Generate to run temporary in-memory analysis with your explicit consent.
                </Text>
              )}
            </View>

            {/* Audio Transcript Section */}
            {isAudio && (
              <View style={styles.detailSectionCard}>
                <View style={styles.detailAiHeaderRow}>
                  <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                    <Ionicons name="mic-outline" size={16} color="#4A6B53" style={{ marginRight: 6 }} />
                    <Text style={styles.detailSectionLabel}>TRANSCRIPT</Text>
                  </View>
                  {!mem.transcript && (
                    <TouchableOpacity
                      style={styles.generateAiBtn}
                      onPress={() => handleRequestTranscription(mem)}
                      activeOpacity={0.8}
                    >
                      <Ionicons name="text-outline" size={13} color="#6366F1" style={{ marginRight: 4 }} />
                      <Text style={styles.generateAiBtnText}>Transcribe</Text>
                    </TouchableOpacity>
                  )}
                </View>

                {mem.transcript ? (
                  <View style={styles.aiSummaryBox}>
                    <Text style={styles.aiSummaryText} selectable>
                      {mem.transcript}
                    </Text>
                  </View>
                ) : (
                  <Text style={styles.detailEmptyAiText}>
                    No transcript available. Tap Transcribe to run Whisper speech recognition.
                  </Text>
                )}
              </View>
            )}

            <View style={{ height: 40 }} />
          </ScrollView>
        </SafeAreaView>
      </Modal>
    );
  };

  // -------------------------------------------------------------
  // RENDER CONTENT
  // -------------------------------------------------------------
  const renderContent = () => {
    if (isLockerLoading) {
      return (
        <View style={styles.centerContainer}>
          <ActivityIndicator size="large" color="#4A6B53" />
          <Text style={styles.loadingText}>Accessing Secure Enclave...</Text>
        </View>
      );
    }

    // SECURITY QUESTION RECOVERY MODE
    if (showSecurityQuestionRecovery) {
      return (
        <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
          <View style={styles.iconCircle}>
            <Ionicons name="shield-checkmark" size={32} color="#4A6B53" />
          </View>
          <Text style={styles.title}>Recover Locker Password</Text>
          <Text style={styles.subtitle}>
            Answer your previously configured security questions to reset your master passphrase.
          </Text>

          <View style={styles.inputCard}>
            {loadingQuestions ? (
              <ActivityIndicator size="small" color="#4A6B53" style={{ marginVertical: 20 }} />
            ) : (
              configuredQuestions.map((q, idx) => (
                <View key={q.question_id} style={{ marginBottom: 12 }}>
                  <Text style={styles.inputLabel}>{`Q${idx + 1}: ${q.question_text}`}</Text>
                  <TextInput
                    style={styles.input}
                    placeholder="Enter your answer"
                    placeholderTextColor="#999"
                    value={recoveryAnswers[q.question_id] || ''}
                    onChangeText={(val) =>
                      setRecoveryAnswers((prev) => ({ ...prev, [q.question_id]: val }))
                    }
                    autoCapitalize="none"
                    autoCorrect={false}
                  />
                </View>
              ))
            )}

            <Text style={styles.inputLabel}>New Password (min 8 chars)</Text>
            <TextInput
              style={styles.input}
              placeholder="Enter new master password"
              placeholderTextColor="#999"
              secureTextEntry
              value={recoveryNewPassword}
              onChangeText={setRecoveryNewPassword}
            />

            <Text style={styles.inputLabel}>Confirm New Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Re-enter new password"
              placeholderTextColor="#999"
              secureTextEntry
              value={recoveryConfirmPassword}
              onChangeText={setRecoveryConfirmPassword}
            />

            {(error || localError) ? (
              <Text style={styles.errorText}>{error || localError}</Text>
            ) : null}

            <TouchableOpacity
              style={styles.button}
              onPress={handleRecoverWithSecurityQuestions}
            >
              <Text style={styles.buttonText}>Verify & Reset Password</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={styles.textButton}
              onPress={() => {
                setShowSecurityQuestionRecovery(false);
                setLocalError('');
                setSuccessMessage('');
              }}
            >
              <Text style={styles.textButtonText}>Back to Change Password</Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      );
    }

    // RECOVERY MODE (EMERGENCY RECOVERY KEY)
    if (isRecoveryMode) {
      return (
        <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
          <View style={styles.iconCircle}>
            <Ionicons name="key" size={32} color="#4A6B53" />
          </View>
          <Text style={styles.title}>Recover Private Locker</Text>
          <Text style={styles.subtitle}>
            Enter the emergency recovery key you saved during setup to regain access.
          </Text>

          <View style={styles.inputCard}>
            <Text style={styles.inputLabel}>Recovery Key</Text>
            <TextInput
              style={[styles.input, styles.monoInput]}
              placeholder="e.g. 4a8f...39c"
              placeholderTextColor="#999"
              value={recoveryKey}
              onChangeText={setRecoveryKey}
              autoCapitalize="none"
              autoCorrect={false}
            />

            <Text style={styles.inputLabel}>New Password (min 8 chars)</Text>
            <TextInput
              style={styles.input}
              placeholder="Enter new password"
              placeholderTextColor="#999"
              secureTextEntry
              value={newRecoveryPassword}
              onChangeText={setNewRecoveryPassword}
            />

            {(error || localError) ? (
              <Text style={styles.errorText}>{error || localError}</Text>
            ) : null}

            <TouchableOpacity style={styles.button} onPress={handleRecover}>
              <Text style={styles.buttonText}>Reset Password with Key</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={styles.textButton}
              onPress={() => {
                setIsRecoveryMode(false);
                setLocalError('');
                setSuccessMessage('');
              }}
            >
              <Text style={styles.textButtonText}>Back to Locker Unlock</Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      );
    }

    // INITIAL SETUP STATE
    if (!lockerExists) {
      return (
        <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
          <View style={styles.iconCircle}>
            <Ionicons name="shield-checkmark" size={36} color="#4A6B53" />
          </View>
          <Text style={styles.title}>Initialize Private Locker</Text>
          <Text style={styles.subtitle}>
            Set a master passphrase for local AES-256-GCM zero-knowledge encryption.
          </Text>

          <View style={styles.inputCard}>
            <Text style={styles.inputLabel}>Locker Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Min 8 characters"
              placeholderTextColor="#999"
              secureTextEntry
              value={password}
              onChangeText={setPassword}
            />

            <Text style={styles.inputLabel}>Confirm Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Re-enter password"
              placeholderTextColor="#999"
              secureTextEntry
              value={confirmPassword}
              onChangeText={setConfirmPassword}
            />

            {/* Mandatory Security Questions Setup Section */}
            <View style={{ marginTop: 14, paddingTop: 12, borderTopWidth: 1, borderTopColor: '#E2E8F0' }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                <Ionicons name="shield-checkmark" size={17} color="#4A6B53" />
                <Text style={{ fontSize: 14, fontWeight: '800', color: '#233529' }}>
                  Mandatory Security Questions (Select at least 3)
                </Text>
              </View>
              <Text style={[styles.subtitleSmall, { marginTop: 4, color: '#68806E' }]}>
                To safeguard your zero-knowledge locker encryption key, select and answer at least 3 security questions.
              </Text>

              <View style={{ marginTop: 12, gap: 10 }}>
                {STANDARD_SECURITY_QUESTIONS.map((q) => {
                  const isSelected = selectedQuestionIds.includes(q.id);
                  return (
                    <View key={q.id} style={styles.questionItemCard}>
                      <TouchableOpacity
                        style={styles.questionCheckboxRow}
                        onPress={() => {
                          if (isSelected) {
                            setSelectedQuestionIds(selectedQuestionIds.filter((id) => id !== q.id));
                          } else {
                            setSelectedQuestionIds([...selectedQuestionIds, q.id]);
                          }
                        }}
                      >
                        <Ionicons
                          name={isSelected ? 'checkbox' : 'square-outline'}
                          size={20}
                          color={isSelected ? '#4A6B53' : '#94A3B8'}
                        />
                        <Text style={styles.questionTextTitle}>{q.text}</Text>
                      </TouchableOpacity>

                      {isSelected && (
                        <TextInput
                          style={[styles.input, { marginTop: 8, backgroundColor: '#FFFFFF' }]}
                          placeholder="Your secret answer (case-insensitive)"
                          placeholderTextColor="#A0AEC0"
                          value={setupAnswers[q.id] || ''}
                          onChangeText={(val) =>
                            setSetupAnswers((prev) => ({ ...prev, [q.id]: val }))
                          }
                          autoCapitalize="none"
                          autoCorrect={false}
                        />
                      )}
                    </View>
                  );
                })}
              </View>
            </View>

            {(error || localError) ? (
              <Text style={styles.errorText}>{error || localError}</Text>
            ) : null}

            <TouchableOpacity style={[styles.button, { marginTop: 14 }]} onPress={handleAction}>
              <Text style={styles.buttonText}>Create Private Locker</Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      );
    }

    // LOCKED STATE
    if (!isLockerUnlocked) {
      return (
        <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
          <View style={styles.iconCircle}>
            <Ionicons name="lock-closed" size={36} color="#4A6B53" />
          </View>
          <Text style={styles.title}>Private Locker Locked</Text>
          <Text style={styles.subtitle}>
            Encrypted with zero-knowledge on this device. Enter password to unlock.
          </Text>

          <View style={styles.inputCard}>
            <TextInput
              style={styles.input}
              placeholder="Enter Locker Password"
              placeholderTextColor="#999"
              secureTextEntry
              value={password}
              onChangeText={setPassword}
            />

            {(error || localError) ? (
              <Text style={styles.errorText}>{error || localError}</Text>
            ) : null}
            {successMessage ? (
              <Text style={styles.successText}>{successMessage}</Text>
            ) : null}

            <TouchableOpacity style={styles.button} onPress={handleAction}>
              <Text style={styles.buttonText}>Unlock Locker</Text>
            </TouchableOpacity>
          </View>

          <View style={{ gap: 8, marginTop: 4 }}>
            <TouchableOpacity
              style={styles.textButton}
              onPress={handleOpenSecurityQuestionRecovery}
            >
              <Ionicons name="help-buoy-outline" size={15} color="#4A6B53" style={{ marginRight: 6 }} />
              <Text style={styles.textButtonText}>Forgot Password? Recover with Security Questions</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={styles.textButton}
              onPress={() => {
                setIsRecoveryMode(true);
                setLocalError('');
                setSuccessMessage('');
              }}
            >
              <Text style={[styles.textButtonText, { fontSize: 11, color: '#6B8071' }]}>
                Or Use Emergency Recovery Key
              </Text>
            </TouchableOpacity>
          </View>
        </ScrollView>
      );
    }

    // UNLOCKED STATE
    return (
      <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
        {/* Unlocked Banner */}
        <View style={styles.statusCard}>
          <View style={styles.statusRow}>
            <Ionicons name="lock-open" size={28} color="#2D5A27" />
            <View style={styles.statusTextContainer}>
              <Text style={styles.statusTitle}>Private Locker Active</Text>
              <Text style={styles.statusSubtitle}>
                Protected memories are visible. Auto-locks after 120s of inactivity.
              </Text>
            </View>
          </View>

          <View style={styles.actionRow}>
            <TouchableOpacity style={[styles.smallButton, styles.lockButton]} onPress={handleLockNow}>
              <Ionicons name="lock-closed-outline" size={16} color="#FFF" style={{ marginRight: 6 }} />
              <Text style={styles.buttonText}>Lock Now</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.smallButton, styles.captureButton]}
              onPress={() => onNavigate('composer', { destination: 'locker', origin: 'locker' })}
            >
              <Ionicons name="add-circle-outline" size={16} color="#FFF" style={{ marginRight: 6 }} />
              <Text style={styles.buttonText}>Add Memory</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.smallButton, styles.secondaryButton]}
              onPress={() => {
                setShowChangePassword(!showChangePassword);
                setShowSecurityQuestionSetup(false);
              }}
            >
              <Ionicons name="key-outline" size={16} color="#4A6B53" style={{ marginRight: 6 }} />
              <Text style={styles.secondaryButtonText}>
                {showChangePassword ? 'Cancel' : 'Change Key'}
              </Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.smallButton, styles.secondaryButton]}
              onPress={() => {
                setShowSecurityQuestionSetup(!showSecurityQuestionSetup);
                setShowChangePassword(false);
              }}
            >
              <Ionicons name="shield-checkmark-outline" size={16} color="#4A6B53" style={{ marginRight: 6 }} />
              <Text style={styles.secondaryButtonText}>
                {showSecurityQuestionSetup ? 'Close Questions' : 'Security Questions'}
              </Text>
            </TouchableOpacity>
          </View>
        </View>

        {/* Security Questions Setup / Update Card for Existing Users */}
        {showSecurityQuestionSetup && (
          <View style={styles.changePasswordCard}>
            <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 6 }}>
              <Ionicons name="shield-checkmark" size={18} color="#2D5A27" style={{ marginRight: 6 }} />
              <Text style={styles.sectionTitle}>Add / Update Security Questions</Text>
            </View>
            <Text style={[styles.subtitle, { textAlign: 'left', marginBottom: 12 }]}>
              Configure recovery questions without resetting your existing password or encrypted memories.
            </Text>

            <Text style={styles.inputLabel}>Verify Current Locker Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Enter current locker password"
              placeholderTextColor="#999"
              secureTextEntry
              value={setupCurrentPassword}
              onChangeText={setSetupCurrentPassword}
            />

            <Text style={[styles.inputLabel, { marginTop: 8 }]}>Select Questions & Provide Answers (Min 3):</Text>
            {STANDARD_SECURITY_QUESTIONS.map((q) => {
              const isSelected = selectedQuestionIds.includes(q.id);
              return (
                <View key={q.id} style={{ marginBottom: 10, padding: 10, backgroundColor: '#FAF7F0', borderRadius: 10, borderWidth: 1, borderColor: isSelected ? '#4A6B53' : '#E5DFD5' }}>
                  <TouchableOpacity
                    style={{ flexDirection: 'row', alignItems: 'center' }}
                    onPress={() => {
                      if (isSelected) {
                        setSelectedQuestionIds(selectedQuestionIds.filter((id) => id !== q.id));
                      } else {
                        setSelectedQuestionIds([...selectedQuestionIds, q.id]);
                      }
                    }}
                  >
                    <Ionicons
                      name={isSelected ? 'checkbox' : 'square-outline'}
                      size={18}
                      color={isSelected ? '#4A6B53' : '#8A9E8F'}
                      style={{ marginRight: 6 }}
                    />
                    <Text style={{ fontSize: 12, fontWeight: '700', color: isSelected ? '#233529' : '#5E7A64', flex: 1 }}>
                      {q.text}
                    </Text>
                  </TouchableOpacity>

                  {isSelected && (
                    <TextInput
                      style={[styles.input, { marginTop: 8, backgroundColor: '#FFFFFF' }]}
                      placeholder="Your secure answer"
                      placeholderTextColor="#999"
                      value={setupAnswers[q.id] || ''}
                      onChangeText={(val) => setSetupAnswers((prev) => ({ ...prev, [q.id]: val }))}
                      autoCapitalize="none"
                      autoCorrect={false}
                    />
                  )}
                </View>
              );
            })}

            <TouchableOpacity style={styles.button} onPress={handleSaveSecurityQuestions}>
              <Text style={styles.buttonText}>Save Security Questions</Text>
            </TouchableOpacity>
          </View>
        )}

        {/* Change Password Dropdown */}
        {showChangePassword && (
          <View style={styles.changePasswordCard}>
            <Text style={styles.sectionTitle}>Change Locker Password</Text>
            <Text style={styles.inputLabel}>Current Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Current Password"
              placeholderTextColor="#999"
              secureTextEntry
              value={oldPassword}
              onChangeText={setOldPassword}
            />
            <Text style={styles.inputLabel}>New Password</Text>
            <TextInput
              style={styles.input}
              placeholder="New Password (min 8 chars)"
              placeholderTextColor="#999"
              secureTextEntry
              value={newPasswordVal}
              onChangeText={setNewPasswordVal}
            />
            <Text style={styles.inputLabel}>Confirm New Password</Text>
            <TextInput
              style={styles.input}
              placeholder="Confirm New Password"
              placeholderTextColor="#999"
              secureTextEntry
              value={confirmNewPasswordVal}
              onChangeText={setConfirmNewPasswordVal}
            />
            <TouchableOpacity style={styles.button} onPress={handleChangePassword}>
              <Text style={styles.buttonText}>Change Password</Text>
            </TouchableOpacity>

            <View style={styles.forgotPasswordDivider}>
              <Text style={styles.forgotPasswordPrompt}>Forgot your current password?</Text>
              <TouchableOpacity
                style={styles.recoverQuestionsBtn}
                onPress={handleOpenSecurityQuestionRecovery}
              >
                <Ionicons name="shield-checkmark-outline" size={15} color="#4A6B53" style={{ marginRight: 6 }} />
                <Text style={styles.recoverQuestionsBtnText}>Recover Using Security Questions</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}

        {(error || localError) ? (
          <Text style={styles.errorText}>{error || localError}</Text>
        ) : null}
        {successMessage ? (
          <Text style={styles.successText}>{successMessage}</Text>
        ) : null}

        {/* Conversational Locker AI Chat Launcher */}
        <View style={styles.qaCard}>
          <TouchableOpacity
            style={styles.qaHeaderToggle}
            onPress={() => setIsAiChatModalOpen(true)}
            activeOpacity={0.85}
          >
            <View style={{ flexDirection: 'row', alignItems: 'center', flex: 1 }}>
              <Ionicons name="chatbubbles-outline" size={20} color="#2D5A27" style={{ marginRight: 10 }} />
              <View style={{ flex: 1 }}>
                <Text style={[styles.qaTitle, { color: '#1F2923' }]}>Ask Locker AI</Text>
                <Text style={{ fontSize: 12, color: '#5E7A64', marginTop: 2 }}>
                  Continuous encrypted private conversations with your memories
                </Text>
              </View>
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <View style={[styles.aiBadge, { backgroundColor: '#E8F5E9' }]}>
                <Text style={[styles.aiBadgeText, { color: '#2D5A27' }]}>Open Chat</Text>
              </View>
              <Ionicons name="chevron-forward" size={18} color="#2D5A27" />
            </View>
          </TouchableOpacity>
        </View>

        {/* Private Memory Section */}
        <View style={styles.memoriesHeaderRow}>
          <Text style={styles.memoriesTitle}>
            Private Memories ({memories.length})
          </Text>
          <TouchableOpacity onPress={loadPrivateMemories} disabled={loadingMemories}>
            <Ionicons
              name="refresh-outline"
              size={20}
              color={loadingMemories ? '#999' : '#4A6B53'}
            />
          </TouchableOpacity>
        </View>

        {/* Private Search Bar */}
        <View style={styles.searchBarContainer}>
          <Ionicons name="search" size={16} color="#718096" style={{ marginRight: 8 }} />
          <TextInput
            style={styles.searchBarInput}
            placeholder="Search private memories locally..."
            placeholderTextColor="#A0AEC0"
            value={searchQuery}
            onChangeText={setSearchQuery}
            clearButtonMode="while-editing"
          />
          {searchQuery ? (
            <TouchableOpacity onPress={() => setSearchQuery('')}>
              <Ionicons name="close-circle" size={16} color="#A0AEC0" />
            </TouchableOpacity>
          ) : null}
        </View>

        {loadingMemories ? (
          <View style={styles.loadingBox}>
            <ActivityIndicator size="small" color="#4A6B53" />
            <Text style={styles.loadingText}>Decrypting private memories...</Text>
          </View>
        ) : memories.length === 0 ? (
          <View style={styles.emptyCard}>
            <Ionicons name="folder-open-outline" size={48} color="#A0AEC0" />
            <Text style={styles.emptyTitle}>
              {searchQuery ? 'No Matching Private Memories' : 'No Private Memories Yet'}
            </Text>
            <Text style={styles.emptySubtitle}>
              {searchQuery
                ? 'Try a different search query for your local locker memories.'
                : 'Memories saved to Private Locker are encrypted and stored only on this device.'}
            </Text>
          </View>
        ) : (
          memories.map((item, index) => {
            const dateStr = item.received_at
              ? new Date(item.received_at).toLocaleDateString('en-US', {
                  month: 'short',
                  day: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })
              : 'Recently added';

            return (
              <TouchableOpacity
                key={item.id || `locker-mem-${index}`}
                style={styles.memoryCard}
                activeOpacity={0.8}
                onPress={() => setSelectedDetailMemory(item)}
              >
                <View style={styles.cardHeader}>
                  <View style={styles.badgeRow}>
                    <View style={item.storage_mode === 'ENCRYPTED_CLOUD' ? styles.cloudBadge : (item.is_local_first ? styles.deviceBadge : styles.privateBadge)}>
                      <Ionicons
                        name={item.storage_mode === 'ENCRYPTED_CLOUD' ? 'cloud-done-outline' : (item.is_local_first ? 'phone-portrait-outline' : 'shield')}
                        size={12}
                        color={item.storage_mode === 'ENCRYPTED_CLOUD' ? '#7C3AED' : (item.is_local_first ? '#1D4ED8' : '#4A6B53')}
                      />
                      <Text style={item.storage_mode === 'ENCRYPTED_CLOUD' ? styles.cloudBadgeText : (item.is_local_first ? styles.deviceBadgeText : styles.badgeText)}>
                        {item.storage_mode === 'ENCRYPTED_CLOUD' ? 'Encrypted Cloud' : (item.is_local_first ? 'On-Device' : 'Server Vault')}
                      </Text>
                    </View>
                    <Text style={styles.mediaTypeBadge}>{String(item.media_type || 'note').toUpperCase()}</Text>
                  </View>
                  <Text style={styles.cardDate}>{dateStr}</Text>
                </View>

                <View style={{
                  flexDirection: (isMobile && item.media_type === 'audio' && item.media_uri) ? 'column' : 'row',
                  gap: isMobile ? 10 : 14,
                  alignItems: (isMobile && item.media_type === 'audio' && item.media_uri) ? 'stretch' : 'flex-start',
                  marginTop: 8,
                }}>
                  <View style={
                    isMobile
                      ? (item.media_type === 'audio' && item.media_uri
                          ? { width: '100%' }
                          : { width: '38%', maxWidth: 130, flexShrink: 0, overflow: 'hidden', borderRadius: 12 })
                      : { width: 220, flexShrink: 0, overflow: 'hidden', borderRadius: 12 }
                  }>
                    {item.media_uri && item.media_type === 'image' ? (
                      <AuthenticatedMediaImage
                        uri={item.media_uri}
                        title={item.title || 'Private Image'}
                        onPress={() => {
                          setViewerImageUri(item.media_uri!);
                          setViewerImageTitle(item.title || 'Private Image');
                        }}
                        showZoomBadge
                        zoomLabel="Full View"
                        minHeight={isMobile ? 100 : 145}
                        maxHeight={isMobile ? 140 : 175}
                      />
                    ) : item.media_uri && item.media_type === 'audio' ? (
                      <AudioMemoryPlayer
                        uri={item.media_uri}
                        title={item.title || 'Private Voice Memo'}
                        compact
                      />
                    ) : (
                      <View style={{ height: isMobile ? 84 : 110, borderRadius: 12, backgroundColor: '#F3F7F4', borderWidth: 1, borderColor: '#DCE6DF', alignItems: 'center', justifyContent: 'center' }}>
                        <Ionicons name="lock-closed-outline" size={26} color="#4A6B53" />
                      </View>
                    )}
                  </View>

                  <View style={{ flex: 1, minWidth: 0 }}>
                    <Text style={styles.cardTitle} numberOfLines={1}>
                      {item.title || item.raw_payload.slice(0, 40) || 'Private Note'}
                    </Text>

                    <Text style={styles.cardContent} numberOfLines={3}>
                      {item.raw_payload || '[No Text Content]'}
                    </Text>

                    {item.ai_summary ? (
                      <View style={styles.cardAiSummaryRow}>
                        <Ionicons name="sparkles" size={12} color="#6366F1" style={{ marginRight: 4 }} />
                        <Text style={styles.cardAiSummaryText} numberOfLines={1}>
                          AI: {item.ai_summary}
                        </Text>
                      </View>
                    ) : null}

                    <View style={styles.cardFooterRow}>
                      <TouchableOpacity
                        onPress={(e) => {
                          e.stopPropagation();
                          handleDeletePrivateMemory(item);
                        }}
                        style={styles.cardDeleteBtn}
                        hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
                      >
                        <Ionicons name="trash-outline" size={14} color="#DC2626" />
                        <Text style={styles.cardDeleteBtnText}>Delete</Text>
                      </TouchableOpacity>
                      <Text style={styles.tapDetailsText}>View Details â†’</Text>
                    </View>
                  </View>
                </View>
              </TouchableOpacity>
            );
          })
        )}
      </ScrollView>
    );
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        style={styles.container}
      >
        {/* Top Header with Back to Stream button */}
        <View style={styles.topHeader}>
          <TouchableOpacity
            style={styles.backButton}
            onPress={() => onNavigate('home')}
            activeOpacity={0.8}
          >
            <Ionicons name="arrow-back" size={18} color="#4A6B53" />
            <Text style={styles.backButtonText}>Stream</Text>
          </TouchableOpacity>
          <View style={styles.headerTitleGroup}>
            <Text style={styles.headerMainTitle}>Private Locker</Text>
            <Text style={styles.headerSubtitleText}>Zero-Knowledge Encrypted</Text>
          </View>
        </View>

        <View style={styles.content}>
          {renderContent()}
        </View>

        {/* Private Memory Detail Modal */}
        {renderDetailModal()}

        {/* Zoomable Image Viewer Modal */}
        <ImageViewerModal
          visible={Boolean(viewerImageUri)}
          imageUri={viewerImageUri}
          title={viewerImageTitle}
          onClose={() => setViewerImageUri(null)}
        />

        {/* Security Questions Recovery Modal (Section 14) */}
        <Modal
          visible={showSecurityQuestionRecovery}
          animationType="slide"
          transparent={false}
          onRequestClose={() => setShowSecurityQuestionRecovery(false)}
        >
          <SafeAreaView style={{ flex: 1, backgroundColor: '#FAF7F0' }}>
            <View style={styles.modalHeaderBar}>
              <TouchableOpacity
                style={styles.modalCloseBtn}
                onPress={() => setShowSecurityQuestionRecovery(false)}
              >
                <Ionicons name="close" size={24} color="#233529" />
              </TouchableOpacity>
              <Text style={styles.modalHeaderTitle}>Recover Locker Password</Text>
              <View style={{ width: 40 }} />
            </View>

            <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
              <View style={styles.iconCircle}>
                <Ionicons name="help-buoy" size={36} color="#4A6B53" />
              </View>
              <Text style={styles.title}>Security Question Recovery</Text>
              <Text style={styles.subtitle}>
                Answer your configured questions to verify ownership and reset your locker password.
              </Text>

              <View style={styles.inputCard}>
                {loadingQuestions ? (
                  <ActivityIndicator size="small" color="#4A6B53" style={{ marginVertical: 20 }} />
                ) : (
                  configuredQuestions.map((q, idx) => (
                    <View key={q.question_id} style={{ marginBottom: 14 }}>
                      <Text style={styles.inputLabel}>
                        {idx + 1}. {q.question_text}
                      </Text>
                      <TextInput
                        style={styles.input}
                        placeholder="Your answer"
                        placeholderTextColor="#999"
                        value={recoveryAnswers[q.question_id] || ''}
                        onChangeText={(txt) =>
                          setRecoveryAnswers({ ...recoveryAnswers, [q.question_id]: txt })
                        }
                        autoCapitalize="none"
                      />
                    </View>
                  ))
                )}

                <Text style={styles.inputLabel}>New Locker Password</Text>
                <TextInput
                  style={styles.input}
                  placeholder="Min 8 characters"
                  placeholderTextColor="#999"
                  secureTextEntry
                  value={recoveryNewPassword}
                  onChangeText={setRecoveryNewPassword}
                />

                <Text style={styles.inputLabel}>Confirm New Password</Text>
                <TextInput
                  style={styles.input}
                  placeholder="Re-enter new password"
                  placeholderTextColor="#999"
                  secureTextEntry
                  value={recoveryConfirmPassword}
                  onChangeText={setRecoveryConfirmPassword}
                />

                {(error || localError) ? (
                  <Text style={styles.errorText}>{error || localError}</Text>
                ) : null}

                <TouchableOpacity style={styles.button} onPress={handleRecoverWithSecurityQuestions}>
                  <Text style={styles.buttonText}>Recover Locker Password</Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={styles.textButton}
                  onPress={() => {
                    setShowSecurityQuestionRecovery(false);
                    setShowChangePassword(true);
                  }}
                >
                  <Text style={styles.textButtonText}>Back to Change Password</Text>
                </TouchableOpacity>

                <TouchableOpacity
                  style={[styles.textButton, { marginTop: 4 }]}
                  onPress={() => setShowSecurityQuestionRecovery(false)}
                >
                  <Text style={[styles.textButtonText, { color: '#888' }]}>Cancel</Text>
                </TouchableOpacity>
              </View>
            </ScrollView>
          </SafeAreaView>
        </Modal>

        {/* Dedicated ChatGPT-Style Private Locker AI Chat */}
        <LockerAiChatModal
          visible={isAiChatModalOpen}
          isUnlocked={isLockerUnlocked}
          userId={user?.id || 'default'}
          memories={allMemories}
          onClose={() => setIsAiChatModalOpen(false)}
          onOpenMemory={(m) => {
            const match = allMemories.find((item) => item.id === m.id);
            if (match) setSelectedDetailMemory(match);
          }}
        />

        {/* Explicit Consent Gate Modal */}
        <ConsentGate
          visible={consentModalVisible}
          purpose={consentPurpose}
          previewContent={consentPreviewText}
          onConsent={handleConsentApproved}
          onCancel={() => {
            setConsentModalVisible(false);
            setPendingAiAction(null);
          }}
        />

        <FloatingBottomDock activeScreenId="locker" onNavigate={onNavigate} />
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
};

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: '#FAF7F0' },
  container: { flex: 1 },
  topHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 20,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#E5DFD5',
  },
  backButton: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 6,
    paddingHorizontal: 10,
    backgroundColor: 'rgba(74, 107, 83, 0.1)',
    borderRadius: 8,
  },
  backButtonText: {
    marginLeft: 4,
    color: '#4A6B53',
    fontWeight: '600',
    fontSize: 14,
  },
  headerTitleGroup: {
    marginLeft: 16,
  },
  headerMainTitle: {
    fontSize: 18,
    fontWeight: '700',
    color: '#2D3748',
  },
  headerSubtitleText: {
    fontSize: 11,
    color: '#718096',
  },
  content: {
    flex: 1,
  },
  scrollContent: {
    padding: 20,
    paddingBottom: 120,
  },
  centerContainer: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  iconCircle: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: '#E8F0EA',
    justifyContent: 'center',
    alignItems: 'center',
    alignSelf: 'center',
    marginBottom: 16,
  },
  title: {
    fontSize: 22,
    fontWeight: '700',
    color: '#2D3748',
    textAlign: 'center',
    marginBottom: 8,
  },
  subtitle: {
    fontSize: 14,
    color: '#718096',
    textAlign: 'center',
    marginBottom: 24,
    paddingHorizontal: 16,
    lineHeight: 20,
  },
  inputCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 20,
    borderWidth: 1,
    borderColor: '#E2E8F0',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.05,
    shadowRadius: 8,
    elevation: 2,
    marginBottom: 20,
  },
  inputLabel: {
    fontSize: 13,
    fontWeight: '600',
    color: '#4A5568',
    marginBottom: 6,
    marginTop: 10,
  },
  input: {
    backgroundColor: '#F7FAFC',
    borderWidth: 1,
    borderColor: '#E2E8F0',
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
    fontSize: 15,
    color: '#2D3748',
  },
  monoInput: {
    fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace',
    fontSize: 13,
  },
  button: {
    backgroundColor: '#4A6B53',
    borderRadius: 10,
    paddingVertical: 14,
    alignItems: 'center',
    marginTop: 16,
  },
  buttonText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: '600',
  },
  secondaryButton: {
    backgroundColor: 'transparent',
    borderWidth: 1,
    borderColor: '#4A6B53',
  },
  secondaryButtonText: {
    color: '#4A6B53',
    fontSize: 12,
    fontWeight: '600',
  },
  textButton: {
    alignSelf: 'center',
    paddingVertical: 10,
  },
  textButtonText: {
    color: '#4A6B53',
    fontSize: 14,
    fontWeight: '600',
  },
  errorText: {
    color: '#E53E3E',
    fontSize: 13,
    marginTop: 10,
    textAlign: 'center',
  },
  successText: {
    color: '#38A169',
    fontSize: 13,
    marginTop: 10,
    textAlign: 'center',
  },
  statusCard: {
    backgroundColor: '#E8F5E9',
    borderRadius: 16,
    padding: 16,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#C8E6C9',
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    marginBottom: 14,
  },
  statusTextContainer: {
    marginLeft: 12,
    flex: 1,
  },
  statusTitle: {
    fontSize: 16,
    fontWeight: '700',
    color: '#2E7D32',
  },
  statusSubtitle: {
    fontSize: 12,
    color: '#4B6B4E',
    marginTop: 2,
    lineHeight: 16,
  },
  actionRow: {
    flexDirection: 'row',
    gap: 8,
  },
  smallButton: {
    flex: 1,
    flexDirection: 'row',
    paddingVertical: 10,
    borderRadius: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lockButton: {
    backgroundColor: '#C53030',
  },
  captureButton: {
    backgroundColor: '#4A6B53',
  },
  changePasswordCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 16,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#E2E8F0',
    marginTop: 12,
    gap: 10,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.05,
    shadowRadius: 4,
    elevation: 2,
  },
  sectionTitle: {
    fontSize: 15,
    fontWeight: '700',
    color: '#2D3748',
    marginBottom: 10,
  },
  // QA Section
  qaCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 14,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#E0E7FF',
    shadowColor: '#6366F1',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.06,
    shadowRadius: 6,
    elevation: 2,
  },
  qaHeaderToggle: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  qaTitle: {
    fontSize: 15,
    fontWeight: '700',
    color: '#312E81',
  },
  aiBadge: {
    backgroundColor: '#EEF2FF',
    borderRadius: 6,
    paddingHorizontal: 6,
    paddingVertical: 2,
    marginLeft: 8,
  },
  aiBadgeText: {
    color: '#6366F1',
    fontSize: 10,
    fontWeight: '700',
  },
  qaBody: {
    marginTop: 12,
  },
  qaDescription: {
    fontSize: 12,
    color: '#6B7280',
    marginBottom: 10,
    lineHeight: 16,
  },
  qaInputRow: {
    flexDirection: 'row',
    gap: 8,
  },
  qaInput: {
    flex: 1,
    backgroundColor: '#F8FAFC',
    borderWidth: 1,
    borderColor: '#E2E8F0',
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 13,
    color: '#1E293B',
  },
  qaAskBtn: {
    backgroundColor: '#6366F1',
    borderRadius: 10,
    paddingHorizontal: 16,
    justifyContent: 'center',
    alignItems: 'center',
  },
  qaAnswerBox: {
    backgroundColor: '#F5F3FF',
    borderRadius: 12,
    padding: 12,
    marginTop: 12,
    borderLeftWidth: 3,
    borderLeftColor: '#6366F1',
  },
  qaAnswerHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    marginBottom: 6,
  },
  qaAnswerLabel: {
    fontSize: 12,
    fontWeight: '700',
    color: '#4F46E5',
    textTransform: 'uppercase',
  },
  qaAnswerText: {
    fontSize: 14,
    color: '#1F2937',
    lineHeight: 20,
  },
  qaSourcesContainer: {
    marginTop: 10,
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: '#E9D5FF',
  },
  qaSourcesLabel: {
    fontSize: 11,
    fontWeight: '600',
    color: '#6B21A8',
    marginBottom: 4,
  },
  qaSourcePill: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 4,
    marginVertical: 2,
    borderWidth: 1,
    borderColor: '#E9D5FF',
  },
  qaSourceText: {
    fontSize: 12,
    color: '#4A6B53',
    fontWeight: '500',
  },
  // Memories List
  memoriesHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 10,
  },
  memoriesTitle: {
    fontSize: 16,
    fontWeight: '700',
    color: '#2D3748',
  },
  searchBarContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderWidth: 1,
    borderColor: '#E2E8F0',
    marginBottom: 16,
  },
  searchBarInput: {
    flex: 1,
    fontSize: 14,
    color: '#2D3748',
  },
  loadingBox: {
    padding: 30,
    alignItems: 'center',
  },
  loadingText: {
    marginTop: 10,
    color: '#718096',
    fontSize: 13,
  },
  emptyCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 30,
    alignItems: 'center',
    borderWidth: 1,
    borderColor: '#E2E8F0',
  },
  emptyTitle: {
    fontSize: 16,
    fontWeight: '700',
    color: '#4A5568',
    marginTop: 12,
  },
  emptySubtitle: {
    fontSize: 13,
    color: '#718096',
    textAlign: 'center',
    marginTop: 6,
    lineHeight: 18,
  },
  memoryCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 14,
    padding: 16,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: '#E2E8F0',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.05,
    shadowRadius: 4,
    elevation: 1,
  },
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 8,
  },
  badgeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  deviceBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EFF6FF',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
    gap: 4,
  },
  deviceBadgeText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#1D4ED8',
  },
  cloudBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#F5F3FF',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
    gap: 4,
  },
  cloudBadgeText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#7C3AED',
  },
  privateBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(74, 107, 83, 0.12)',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
    gap: 4,
  },
  badgeText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
  },
  mediaTypeBadge: {
    fontSize: 10,
    fontWeight: '700',
    color: '#64748B',
    backgroundColor: '#F1F5F9',
    borderRadius: 4,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  cardDate: {
    fontSize: 11,
    color: '#94A3B8',
  },
  imageContainer: {
    borderRadius: 10,
    overflow: 'hidden',
    minHeight: 180,
    maxHeight: 320,
    backgroundColor: '#0F172A',
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: 8,
  },
  memoryImage: {
    width: '100%',
    height: 200,
    resizeMode: 'contain',
  },
  cardTitle: {
    fontSize: 14,
    fontWeight: '700',
    color: '#1E293B',
    marginBottom: 4,
  },
  cardContent: {
    fontSize: 13,
    color: '#334155',
    lineHeight: 18,
    marginBottom: 6,
  },
  cardAiSummaryRow: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#F5F3FF',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 4,
    marginTop: 4,
  },
  cardAiSummaryText: {
    fontSize: 12,
    color: '#6366F1',
    fontWeight: '500',
    flex: 1,
  },
  cardFooter: {
    marginTop: 8,
    paddingTop: 6,
    borderTopWidth: 1,
    borderTopColor: '#F1F5F9',
  },
  cardFooterRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: 8,
    paddingTop: 6,
    borderTopWidth: 1,
    borderTopColor: '#F1F5F9',
  },
  cardDeleteBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingVertical: 2,
    paddingHorizontal: 4,
  },
  cardDeleteBtnText: {
    fontSize: 12,
    fontWeight: '600',
    color: '#DC2626',
  },
  tapDetailsText: {
    fontSize: 12,
    fontWeight: '600',
    color: '#4A6B53',
    textAlign: 'right',
  },
  // Detail Modal Styles
  detailContainer: {
    flex: 1,
    backgroundColor: '#FAF7F0',
  },
  detailHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: '#FFFFFF',
    borderBottomWidth: 1,
    borderBottomColor: '#E2E8F0',
  },
  detailBackBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    padding: 6,
  },
  detailBackText: {
    marginLeft: 4,
    fontSize: 15,
    fontWeight: '600',
    color: '#4A6B53',
  },
  detailHeaderTitleBox: {
    flex: 1,
    alignItems: 'center',
    marginHorizontal: 8,
  },
  detailHeaderTitle: {
    fontSize: 15,
    fontWeight: '700',
    color: '#1E293B',
  },
  detailHeaderSub: {
    fontSize: 11,
    color: '#64748B',
  },
  detailDeleteBtn: {
    padding: 8,
  },
  detailScroll: {
    flex: 1,
    padding: 16,
  },
  detailBadgeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
    marginBottom: 16,
  },
  detailModalityBadge: {
    backgroundColor: '#F1F5F9',
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  detailModalityText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#475569',
  },
  detailDateText: {
    fontSize: 12,
    color: '#94A3B8',
    marginLeft: 'auto',
  },
  detailImageSection: {
    backgroundColor: '#000',
    borderRadius: 14,
    overflow: 'hidden',
    marginBottom: 16,
  },
  detailImageTouch: {
    width: '100%',
    height: 240,
    justifyContent: 'center',
    alignItems: 'center',
  },
  detailImage: {
    width: '100%',
    height: '100%',
  },
  zoomHintOverlay: {
    position: 'absolute',
    bottom: 8,
    right: 8,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(0,0,0,0.6)',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 12,
    gap: 4,
  },
  zoomHintText: {
    color: '#FFFFFF',
    fontSize: 11,
    fontWeight: '600',
  },
  detailAudioCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 14,
    padding: 16,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#E2E8F0',
  },
  audioControlsRow: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  audioPlayButton: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: '#4A6B53',
    justifyContent: 'center',
    alignItems: 'center',
    marginRight: 14,
  },
  audioInfoCol: {
    flex: 1,
  },
  audioTitleText: {
    fontSize: 15,
    fontWeight: '700',
    color: '#1E293B',
  },
  audioSubText: {
    fontSize: 12,
    color: '#64748B',
    marginTop: 2,
  },
  detailSectionCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 14,
    padding: 16,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#E2E8F0',
  },
  detailSectionLabel: {
    fontSize: 11,
    fontWeight: '700',
    color: '#64748B',
    letterSpacing: 0.6,
  },
  detailMainContent: {
    fontSize: 15,
    color: '#1E293B',
    lineHeight: 22,
    marginTop: 8,
  },
  detailAiHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 8,
  },
  generateAiBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EEF2FF',
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  generateAiBtnText: {
    fontSize: 12,
    fontWeight: '600',
    color: '#6366F1',
  },
  aiSummaryBox: {
    backgroundColor: '#F8FAFC',
    borderRadius: 10,
    padding: 12,
    borderLeftWidth: 3,
    borderLeftColor: '#6366F1',
    marginTop: 4,
  },
  aiSummaryText: {
    fontSize: 13,
    color: '#334155',
    lineHeight: 18,
  },
  detailEmptyAiText: {
    fontSize: 12,
    color: '#94A3B8',
    fontStyle: 'italic',
    marginTop: 4,
  },
  forgotPasswordDivider: {
    marginTop: 14,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: '#F1F5F9',
    alignItems: 'center',
    gap: 6,
  },
  forgotPasswordPrompt: {
    fontSize: 12,
    color: '#64748B',
    fontWeight: '500',
  },
  recoverQuestionsBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: 8,
    backgroundColor: '#EAF2EC',
  },
  recoverQuestionsBtnText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#4A6B53',
  },
  subtitleSmall: {
    fontSize: 12,
    color: '#64748B',
    marginBottom: 6,
  },
  questionItemCard: {
    backgroundColor: '#FAF7F0',
    padding: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#E5DFD5',
    marginBottom: 8,
  },
  questionCheckboxRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  questionTextTitle: {
    fontSize: 13,
    fontWeight: '600',
    color: '#233529',
    flex: 1,
  },
  modalHeaderBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#E5DFD5',
    backgroundColor: '#FAF7F0',
  },
  modalCloseBtn: {
    width: 36,
    height: 36,
    alignItems: 'center',
    justifyContent: 'center',
  },
  modalHeaderTitle: {
    fontSize: 16,
    fontWeight: '800',
    color: '#233529',
  },
});
