import React, { useState, useEffect, useRef } from 'react';
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  ScrollView,
  Modal,
  Image,
  ActivityIndicator,
  Alert,
  Platform,
  KeyboardAvoidingView,
  StyleSheet,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { ConsentGate } from '../local_first/ConsentGate';
import { localFirstAdapter } from '../local_first/localFirstAdapter';
import {
  encryptedChatStorage,
  generateLocalTitle,
  PrivateConversation,
  PrivateChatMessage,
} from '../local_first/encryptedChatStorage';
import { EphemeralAiConsent } from '../local_first/types';

export interface LockerMemoryItem {
  id: string;
  title?: string;
  raw_payload: string;
  media_type?: string;
  media_uri?: string;
  received_at?: string;
}

interface LockerAiChatModalProps {
  visible: boolean;
  isUnlocked: boolean;
  userId: string;
  memories: LockerMemoryItem[];
  onClose: () => void;
  onActivity?: () => void;
  onOpenMemory: (memory: LockerMemoryItem) => void;
}

function renderFormattedLine(line: string, keyPrefix: string): React.ReactNode {
  const parts = line.split(/(\*\*[^*]+\*\*)/g);
  return (
    <Text key={keyPrefix} style={styles.assistantText}>
      {parts.map((part, idx) => {
        if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
          return (
            <Text key={`${keyPrefix}-b-${idx}`} style={styles.assistantBold}>
              {part.slice(2, -2)}
            </Text>
          );
        }
        return <Text key={`${keyPrefix}-t-${idx}`}>{part}</Text>;
      })}
    </Text>
  );
}

const MarkdownText: React.FC<{ content: string }> = ({ content }) => {
  const lines = (content || '').split('\n');
  return (
    <View style={{ gap: 4 }}>
      {lines.map((rawLine, idx) => {
        const line = rawLine.trimEnd();
        if (!line.trim()) {
          return <View key={`sp-${idx}`} style={{ height: 4 }} />;
        }
        const headingMatch = line.match(/^#{1,4}\s+(.+)$/);
        if (headingMatch) {
          return (
            <Text key={`h-${idx}`} style={styles.assistantHeading}>
              {headingMatch[1].replace(/\*\*/g, '')}
            </Text>
          );
        }
        const bulletMatch = line.match(/^\s*[-*•]\s+(.+)$/);
        if (bulletMatch) {
          return (
            <View key={`bl-${idx}`} style={styles.bulletRow}>
              <Text style={styles.bulletDot}>•</Text>
              <View style={{ flex: 1 }}>{renderFormattedLine(bulletMatch[1], `blt-${idx}`)}</View>
            </View>
          );
        }
        const numMatch = line.match(/^\s*(\d+\.)\s+(.+)$/);
        if (numMatch) {
          return (
            <View key={`nm-${idx}`} style={styles.bulletRow}>
              <Text style={styles.bulletNum}>{numMatch[1]}</Text>
              <View style={{ flex: 1 }}>{renderFormattedLine(numMatch[2], `nmt-${idx}`)}</View>
            </View>
          );
        }
        return renderFormattedLine(line, `p-${idx}`);
      })}
    </View>
  );
};

let _sessionConsentCache: { userId: string; consent: EphemeralAiConsent } | null = null;

export const LockerAiChatModal: React.FC<LockerAiChatModalProps> = ({
  visible,
  isUnlocked,
  userId,
  memories,
  onClose,
  onActivity,
  onOpenMemory,
}) => {
  const [conversations, setConversations] = useState<PrivateConversation[]>([]);
  const [activeConv, setActiveConv] = useState<PrivateConversation | null>(null);
  const [inputText, setInputText] = useState('');
  const [isGenerating, setIsGenerating] = useState(false);
  const [showHistoryDrawer, setShowHistoryDrawer] = useState(false);
  const [historySearch, setHistorySearch] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState('');
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const [consentVisible, setConsentVisible] = useState(false);
  const [consentPreview, setConsentPreview] = useState('');
  const [sessionConsent, setSessionConsent] = useState<EphemeralAiConsent | null>(() => (_sessionConsentCache?.userId === userId ? _sessionConsentCache.consent : null));
  const [pendingSendPayload, setPendingSendPayload] = useState<{
    query: string;
    conv: PrivateConversation;
    isRetry?: boolean;
  } | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<any>(null);

  // Security: wipe decrypted state and abort in-flight requests whenever Locker locks or closes
  useEffect(() => {
    if (!isUnlocked) {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setIsGenerating(false);
      setConsentVisible(false);
      _sessionConsentCache = null;
      setSessionConsent(null);
      setPendingSendPayload(null);
      setConversations([]);
      setActiveConv(null);
      setShowHistoryDrawer(false);
      setHistorySearch('');
      encryptedChatStorage.clearMemoryCache();
    }
  }, [isUnlocked]);

  useEffect(() => {
    if (visible && isUnlocked) {
      onActivity?.();
      encryptedChatStorage
        .listConversations(userId)
        .then((list) => {
          setConversations(list);
          if (list.length > 0 && !activeConv) {
            setActiveConv(list[0]);
          } else if (list.length === 0 && !activeConv) {
            setActiveConv(encryptedChatStorage.createNewConversation('device'));
          }
        })
        .catch(() => {
          if (!activeConv) {
            setActiveConv(encryptedChatStorage.createNewConversation('device'));
          }
        });
    }
  }, [visible, isUnlocked, userId]);

  const handleNewChat = () => {
    onActivity?.();
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setIsGenerating(false);
    }
    const fresh = encryptedChatStorage.createNewConversation('device');
    setActiveConv(fresh);
    setShowHistoryDrawer(false);
  };

  const handleSelectConversation = (conv: PrivateConversation) => {
    onActivity?.();
    setActiveConv(conv);
    setShowHistoryDrawer(false);
  };

  const handleDeleteConversation = async (chatId: string) => {
    onActivity?.();
    const updated = await encryptedChatStorage.deleteConversation(userId, chatId);
    setConversations(updated);
    if (activeConv?.id === chatId) {
      setActiveConv(updated[0] || encryptedChatStorage.createNewConversation('device'));
    }
  };

  const handleSaveRename = async (chatId: string) => {
    onActivity?.();
    if (!renameText.trim()) {
      setRenamingId(null);
      return;
    }
    const updated = await encryptedChatStorage.renameConversation(userId, chatId, renameText.trim());
    setConversations(updated);
    if (activeConv?.id === chatId) {
      const refreshed = updated.find((c) => c.id === chatId);
      if (refreshed) setActiveConv(refreshed);
    }
    setRenamingId(null);
    setRenameText('');
  };

  const handleCopyText = async (msgId: string, text: string) => {
    onActivity?.();
    try {
      if (Platform.OS === 'web' && typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(text);
      }
      setCopiedId(msgId);
      setTimeout(() => setCopiedId((prev) => (prev === msgId ? null : prev)), 1800);
    } catch {
      Alert.alert('Copy', 'Text selected for copying.');
    }
  };

  const handleStopGeneration = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsGenerating(false);
  };

  const queueQuestionWithConsent = (queryText: string, convSnapshot: PrivateConversation, isRetry = false) => {
    const trimmed = queryText.trim();
    if (!trimmed) return;
    if (memories.length === 0) {
      Alert.alert('Empty Locker', 'Add at least one private memory before asking Locker AI.');
      return;
    }
    onActivity?.();
    const payload = { query: trimmed, conv: convSnapshot, isRetry };
    if (sessionConsent) {
      executeApprovedQa(sessionConsent, payload);
      return;
    }
    const recentTurns = Math.min(convSnapshot.messages.length, 8);
    setConsentPreview(
      `Question: "${trimmed}"\nRecent conversation turns: ${recentTurns}\nAuthorized private memories available: ${memories.length}\n\nApproval applies to private AI processing during this unlocked session only.`
    );
    setPendingSendPayload(payload);
    setConsentVisible(true);
  };

  const handleSend = () => {
    if (!inputText.trim() || isGenerating) return;
    const baseConv = activeConv || encryptedChatStorage.createNewConversation('device');
    queueQuestionWithConsent(inputText.trim(), baseConv, false);
  };

  const handleRegenerateLast = () => {
    if (!activeConv || isGenerating) return;
    const msgs = activeConv.messages;
    const lastUserIdx = [...msgs].reverse().findIndex((m) => m.role === 'user');
    if (lastUserIdx < 0) return;
    const actualIdx = msgs.length - 1 - lastUserIdx;
    const lastUserMsg = msgs[actualIdx];
    const trimmedConv: PrivateConversation = {
      ...activeConv,
      messages: msgs.slice(0, actualIdx),
    };
    queueQuestionWithConsent(lastUserMsg.content, trimmedConv, true);
  };

  const executeApprovedQa = async (
    consent: EphemeralAiConsent,
    directPayload?: { query: string; conv: PrivateConversation; isRetry: boolean }
  ) => {
    setConsentVisible(false);
    _sessionConsentCache = { userId, consent };
    setSessionConsent(consent);
    const pending = directPayload || pendingSendPayload;
    setPendingSendPayload(null);
    if (!pending || !isUnlocked) return;

    onActivity?.();
    const { query, conv } = pending;
    if (!pending.isRetry) {
      setInputText('');
    }

    const userMsg: PrivateChatMessage = {
      id: `msg_${Date.now()}_u`,
      role: 'user',
      content: query,
      createdAt: new Date().toISOString(),
    };

    const nextTitle = conv.messages.length === 0 ? generateLocalTitle(query) : conv.title;
    const convWithUser: PrivateConversation = {
      ...conv,
      title: nextTitle,
      updatedAt: new Date().toISOString(),
      messages: [...conv.messages, userMsg],
    };

    setActiveConv(convWithUser);
    const savedListAfterUser = await encryptedChatStorage.saveConversation(userId, convWithUser);
    setConversations(savedListAfterUser);
    setIsGenerating(true);

    const controller = new AbortController();
    abortRef.current = controller;
    const aiTimeout = setTimeout(() => controller.abort(new Error('Locker AI request timed out')), 60000);

    try {
      const candidateMemories = memories.map((m) => ({
        id: m.id,
        title: m.title || m.raw_payload.slice(0, 32),
        text: m.raw_payload,
        entities: {},
        semantics: {},
        createdAt: m.received_at || new Date().toISOString(),
        updatedAt: m.received_at || new Date().toISOString(),
      }));

      const historyPayload = conv.messages.slice(-8).map((m) => ({
        role: m.role,
        content: m.content,
        timestamp: m.createdAt,
      }));

      const res = await localFirstAdapter.answerQuestion(
        query,
        candidateMemories,
        consent,
        historyPayload,
        controller.signal
      );

      if (!isUnlocked) return;

      const assistantMsg: PrivateChatMessage = {
        id: `msg_${Date.now()}_a`,
        role: 'assistant',
        content: res.answer,
        createdAt: new Date().toISOString(),
        rewrittenQuery: res.rewrittenQuery,
        sourceMemoryIds: res.sourceMemoryIds,
        sourceReferences: res.sourceReferences,
      };

      const finalConv: PrivateConversation = {
        ...convWithUser,
        updatedAt: new Date().toISOString(),
        messages: [...convWithUser.messages, assistantMsg],
      };

      setActiveConv(finalConv);
      const updatedList = await encryptedChatStorage.saveConversation(userId, finalConv);
      setConversations(updatedList);
      onActivity?.();
    } catch (err: any) {
      if (err?.name === 'AbortError') {
        return;
      }
      const errMsg: PrivateChatMessage = {
        id: `msg_${Date.now()}_e`,
        role: 'assistant',
        content: 'I could not complete that request right now. Please try again.',
        createdAt: new Date().toISOString(),
        failed: true,
      };
      const errConv: PrivateConversation = {
        ...convWithUser,
        updatedAt: new Date().toISOString(),
        messages: [...convWithUser.messages, errMsg],
      };
      setActiveConv(errConv);
      const updatedList = await encryptedChatStorage.saveConversation(userId, errConv);
      setConversations(updatedList);
    } finally {
      clearTimeout(aiTimeout);
      setIsGenerating(false);
      abortRef.current = null;
      setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 100);
    }
  };

  if (!visible || !isUnlocked) return null;

  const filteredConversations = conversations.filter((c) => {
    const q = historySearch.trim().toLowerCase();
    if (!q) return true;
    return (
      c.title.toLowerCase().includes(q) ||
      c.messages.some((m) => m.content.toLowerCase().includes(q))
    );
  });

  return (
    <Modal visible={visible && isUnlocked} animationType="slide" onRequestClose={onClose}>
      <SafeAreaView style={styles.container}>
        {/* Header */}
        <View style={styles.header}>
          <TouchableOpacity style={styles.headerIconBtn} onPress={onClose}>
            <Ionicons name="arrow-back" size={20} color="#2D5A27" />
          </TouchableOpacity>
          <View style={styles.headerCenter}>
            <Text style={styles.headerTitle} numberOfLines={1}>
              {activeConv?.title || 'Private Locker AI'}
            </Text>
            <Text style={styles.headerSubtitle}>Encrypted Private Assistant</Text>
          </View>
          <TouchableOpacity
            style={styles.headerIconBtn}
            onPress={() => setShowHistoryDrawer(true)}
            accessibilityLabel="Chat History"
          >
            <Ionicons name="time-outline" size={20} color="#2D5A27" />
          </TouchableOpacity>
          <TouchableOpacity
            style={styles.headerIconBtn}
            onPress={handleNewChat}
            accessibilityLabel="New Chat"
          >
            <Ionicons name="create-outline" size={20} color="#2D5A27" />
          </TouchableOpacity>
        </View>

        {/* Messages */}
        <KeyboardAvoidingView
          style={{ flex: 1 }}
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        >
          <ScrollView
            ref={scrollRef}
            style={styles.messagesScroll}
            contentContainerStyle={styles.messagesContent}
            onContentSizeChange={() => scrollRef.current?.scrollToEnd({ animated: true })}
          >
            {(!activeConv || activeConv.messages.length === 0) ? (
              <View style={styles.emptyChatBox}>
                <View style={styles.emptyIconCircle}>
                  <Ionicons name="lock-closed" size={24} color="#2D5A27" />
                </View>
                <Text style={styles.emptyChatTitle}>Ask Your Private Locker</Text>
                <Text style={styles.emptyChatDesc}>
                  Start a private conversation grounded strictly in your encrypted memories. Your chat history is encrypted at rest with AES-256-GCM.
                </Text>
              </View>
            ) : (
              activeConv.messages.map((msg, mIdx) => {
                const isUser = msg.role === 'user';
                const isLastAssistant = !isUser && mIdx === activeConv.messages.length - 1;
                return (
                  <View
                    key={msg.id}
                    style={[
                      styles.messageWrapper,
                      isUser ? styles.userWrapper : styles.assistantWrapper,
                    ]}
                  >
                    <View style={[styles.bubble, isUser ? styles.userBubble : styles.assistantBubble]}>
                      {isUser ? (
                        <Text style={styles.userText}>{msg.content}</Text>
                      ) : (
                        <MarkdownText content={msg.content} />
                      )}
                    </View>

                    {/* Supporting Memory Cards */}
                    {!isUser && msg.sourceReferences && msg.sourceReferences.length > 0 && (
                      <View style={styles.sourcesBox}>
                        <Text style={styles.sourcesHeader}>Supporting Memories</Text>
                        {msg.sourceReferences.map((src, sIdx) => {
                          const mem = memories.find((m) => m.id === src.memory_id);
                          const isImg = mem && (mem.media_type === 'image' || (mem.media_uri && !mem.media_uri.includes('.m4a')));
                          const isAud = mem && (mem.media_type === 'audio' || (mem.media_uri && mem.media_uri.includes('.m4a')));
                          return (
                            <TouchableOpacity
                              key={`${msg.id}-src-${src.memory_id}-${sIdx}`}
                              style={styles.sourceCard}
                              onPress={() => {
                                if (mem) {
                                  onClose();
                                  onOpenMemory(mem);
                                }
                              }}
                              activeOpacity={0.85}
                            >
                              {isImg && mem?.media_uri ? (
                                <Image source={{ uri: mem.media_uri }} style={styles.sourceThumb} />
                              ) : (
                                <View style={styles.sourceIconBox}>
                                  <Ionicons
                                    name={isAud ? 'mic-outline' : 'document-text-outline'}
                                    size={16}
                                    color="#2D5A27"
                                  />
                                </View>
                              )}
                              <View style={{ flex: 1 }}>
                                <Text style={styles.sourceTitle} numberOfLines={1}>
                                  {src.title || 'Private Memory'}
                                </Text>
                                <Text style={styles.sourceSnippet} numberOfLines={2}>
                                  {src.snippet}
                                </Text>
                              </View>
                              <Ionicons name="chevron-forward" size={16} color="#5E7A64" />
                            </TouchableOpacity>
                          );
                        })}
                      </View>
                    )}

                    {/* Assistant Actions */}
                    {!isUser && (
                      <View style={styles.msgActionsRow}>
                        <TouchableOpacity
                          style={styles.msgActionBtn}
                          onPress={() => handleCopyText(msg.id, msg.content)}
                        >
                          <Ionicons
                            name={copiedId === msg.id ? 'checkmark' : 'copy-outline'}
                            size={14}
                            color="#5E7A64"
                          />
                          <Text style={styles.msgActionText}>
                            {copiedId === msg.id ? 'Copied' : 'Copy'}
                          </Text>
                        </TouchableOpacity>

                        {isLastAssistant && !isGenerating && (
                          <TouchableOpacity
                            style={styles.msgActionBtn}
                            onPress={handleRegenerateLast}
                          >
                            <Ionicons name="refresh-outline" size={14} color="#5E7A64" />
                            <Text style={styles.msgActionText}>
                              {msg.failed ? 'Retry' : 'Regenerate'}
                            </Text>
                          </TouchableOpacity>
                        )}
                      </View>
                    )}
                  </View>
                );
              })
            )}

            {isGenerating && (
              <View style={styles.thinkingRow}>
                <ActivityIndicator size="small" color="#2D5A27" />
                <Text style={styles.thinkingText}>Thinking...</Text>
                <TouchableOpacity style={styles.stopBtn} onPress={handleStopGeneration}>
                  <Ionicons name="stop-circle-outline" size={16} color="#DC2626" />
                  <Text style={styles.stopBtnText}>Stop</Text>
                </TouchableOpacity>
              </View>
            )}
          </ScrollView>

          {/* Persistent Input Composer */}
          <View style={styles.composerBar}>
            <TextInput
              style={styles.composerInput}
              placeholder="Ask a follow-up or new question..."
              placeholderTextColor="#8A9E8F"
              value={inputText}
              onChangeText={(t) => {
                onActivity?.();
                setInputText(t);
              }}
              onSubmitEditing={handleSend}
              multiline
            />
            <TouchableOpacity
              style={[styles.sendBtn, (!inputText.trim() || isGenerating) && styles.sendBtnDisabled]}
              onPress={handleSend}
              disabled={!inputText.trim() || isGenerating}
            >
              <Ionicons name="send" size={16} color="#FFFFFF" />
            </TouchableOpacity>
          </View>
        </KeyboardAvoidingView>

        {/* Encrypted Chat History Drawer Modal */}
        <Modal visible={showHistoryDrawer} transparent animationType="fade">
          <View style={styles.drawerOverlay}>
            <View style={styles.drawerSheet}>
              <View style={styles.drawerHeader}>
                <Text style={styles.drawerTitle}>Encrypted Chat History</Text>
                <TouchableOpacity onPress={() => setShowHistoryDrawer(false)}>
                  <Ionicons name="close" size={20} color="#5E7A64" />
                </TouchableOpacity>
              </View>

              <TouchableOpacity style={styles.newChatDrawerBtn} onPress={handleNewChat}>
                <Ionicons name="add-circle-outline" size={17} color="#FFFFFF" />
                <Text style={styles.newChatDrawerBtnText}>New Chat</Text>
              </TouchableOpacity>

              <View style={styles.historySearchBox}>
                <Ionicons name="search" size={15} color="#8A9E8F" />
                <TextInput
                  style={styles.historySearchInput}
                  placeholder="Search saved conversations..."
                  placeholderTextColor="#8A9E8F"
                  value={historySearch}
                  onChangeText={setHistorySearch}
                />
              </View>

              <ScrollView style={{ maxHeight: 380 }}>
                {filteredConversations.length === 0 ? (
                  <Text style={styles.emptyHistoryText}>No matching private conversations.</Text>
                ) : (
                  filteredConversations.map((c) => {
                    const isActive = activeConv?.id === c.id;
                    return (
                      <View
                        key={c.id}
                        style={[styles.historyItem, isActive && styles.historyItemActive]}
                      >
                        {renamingId === c.id ? (
                          <View style={{ flex: 1, flexDirection: 'row', gap: 6, alignItems: 'center' }}>
                            <TextInput
                              style={styles.renameInput}
                              value={renameText}
                              onChangeText={setRenameText}
                              autoFocus
                            />
                            <TouchableOpacity onPress={() => handleSaveRename(c.id)}>
                              <Ionicons name="checkmark-circle" size={20} color="#2D5A27" />
                            </TouchableOpacity>
                          </View>
                        ) : (
                          <>
                            <TouchableOpacity
                              style={{ flex: 1 }}
                              onPress={() => handleSelectConversation(c)}
                            >
                              <Text style={styles.historyItemTitle} numberOfLines={1}>
                                {c.title}
                              </Text>
                              <Text style={styles.historyItemMeta}>
                                {c.messages.length} messages
                              </Text>
                            </TouchableOpacity>
                            <TouchableOpacity
                              style={{ padding: 4 }}
                              onPress={() => {
                                setRenamingId(c.id);
                                setRenameText(c.title);
                              }}
                            >
                              <Ionicons name="pencil-outline" size={16} color="#5E7A64" />
                            </TouchableOpacity>
                            <TouchableOpacity
                              style={{ padding: 4 }}
                              onPress={() => handleDeleteConversation(c.id)}
                            >
                              <Ionicons name="trash-outline" size={16} color="#DC2626" />
                            </TouchableOpacity>
                          </>
                        )}
                      </View>
                    );
                  })
                )}
              </ScrollView>
            </View>
          </View>
        </Modal>

        <ConsentGate
          visible={consentVisible}
          purpose="question_answering"
          previewContent={consentPreview}
          onConsent={executeApprovedQa}
          onCancel={() => {
            setConsentVisible(false);
            setPendingSendPayload(null);
          }}
        />
      </SafeAreaView>
    </Modal>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FAF7F0' },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: '#E5DFD2',
    backgroundColor: '#FFFFFF',
    gap: 8,
  },
  headerIconBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: '#F4EFE6',
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerCenter: { flex: 1 },
  headerTitle: { fontSize: 15, fontWeight: '800', color: '#1F2923' },
  headerSubtitle: { fontSize: 11, color: '#4A6B53', fontWeight: '600' },
  messagesScroll: { flex: 1 },
  messagesContent: { padding: 16, paddingBottom: 24, gap: 14 },
  emptyChatBox: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 22,
    alignItems: 'center',
    borderWidth: 1,
    borderColor: '#E5DFD2',
    marginTop: 24,
  },
  emptyIconCircle: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 12,
  },
  emptyChatTitle: { fontSize: 17, fontWeight: '800', color: '#1F2923', marginBottom: 6 },
  emptyChatDesc: { fontSize: 13, lineHeight: 19, color: '#5E7A64', textAlign: 'center' },
  messageWrapper: { gap: 6 },
  userWrapper: { alignItems: 'flex-end' },
  assistantWrapper: { alignItems: 'flex-start' },
  bubble: { maxWidth: '88%', borderRadius: 16, paddingHorizontal: 14, paddingVertical: 10 },
  userBubble: { backgroundColor: '#2D5A27' },
  assistantBubble: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#E5DFD2',
  },
  userText: { fontSize: 14, lineHeight: 20, color: '#FFFFFF' },
  assistantText: { fontSize: 14, lineHeight: 21, color: '#1F2923' },
  assistantBold: { fontWeight: '800', color: '#1F2923' },
  assistantHeading: { fontSize: 15, fontWeight: '800', color: '#2D5A27', marginTop: 4 },
  bulletRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 6 },
  bulletDot: { fontSize: 14, fontWeight: '800', color: '#2D5A27' },
  bulletNum: { fontSize: 13, fontWeight: '700', color: '#2D5A27' },
  sourcesBox: { width: '92%', gap: 6, marginTop: 2 },
  sourcesHeader: { fontSize: 11, fontWeight: '700', color: '#4A6B53', textTransform: 'uppercase' },
  sourceCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: '#F4EFE6',
    borderRadius: 12,
    padding: 10,
    borderWidth: 1,
    borderColor: '#D5CDBC',
  },
  sourceThumb: { width: 42, height: 42, borderRadius: 8 },
  sourceIconBox: {
    width: 36,
    height: 36,
    borderRadius: 8,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
  },
  sourceTitle: { fontSize: 12, fontWeight: '700', color: '#1F2923' },
  sourceSnippet: { fontSize: 11, color: '#5E7A64', marginTop: 2 },
  msgActionsRow: { flexDirection: 'row', gap: 12, paddingLeft: 4 },
  msgActionBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 2 },
  msgActionText: { fontSize: 11, fontWeight: '600', color: '#5E7A64' },
  thinkingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: '#FFFFFF',
    alignSelf: 'flex-start',
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#E5DFD2',
  },
  thinkingText: { fontSize: 13, color: '#4A6B53', fontWeight: '600' },
  stopBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, marginLeft: 8 },
  stopBtnText: { fontSize: 12, color: '#DC2626', fontWeight: '700' },
  composerBar: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    backgroundColor: '#FFFFFF',
    borderTopWidth: 1,
    borderTopColor: '#E5DFD2',
  },
  composerInput: {
    flex: 1,
    minHeight: 40,
    maxHeight: 110,
    backgroundColor: '#FAF7F0',
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    paddingHorizontal: 12,
    paddingVertical: 8,
    fontSize: 14,
    color: '#1F2923',
  },
  sendBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: '#2D5A27',
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendBtnDisabled: { backgroundColor: '#A8BCAD' },
  drawerOverlay: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.4)',
    justifyContent: 'center',
    padding: 18,
  },
  drawerSheet: {
    backgroundColor: '#FAF7F0',
    borderRadius: 18,
    padding: 16,
    borderWidth: 1,
    borderColor: '#D5CDBC',
  },
  drawerHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 12,
  },
  drawerTitle: { fontSize: 16, fontWeight: '800', color: '#1F2923' },
  newChatDrawerBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    backgroundColor: '#2D5A27',
    paddingVertical: 10,
    borderRadius: 12,
    marginBottom: 10,
  },
  newChatDrawerBtnText: { fontSize: 13, fontWeight: '700', color: '#FFFFFF' },
  historySearchBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: '#FFFFFF',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    paddingHorizontal: 10,
    marginBottom: 10,
  },
  historySearchInput: { flex: 1, paddingVertical: 8, fontSize: 13, color: '#1F2923' },
  emptyHistoryText: { fontSize: 12, color: '#5E7A64', textAlign: 'center', paddingVertical: 18 },
  historyItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    padding: 10,
    borderRadius: 10,
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#EAE3D5',
    marginBottom: 6,
  },
  historyItemActive: { borderColor: '#2D5A27', backgroundColor: '#E8F5E9' },
  historyItemTitle: { fontSize: 13, fontWeight: '700', color: '#1F2923' },
  historyItemMeta: { fontSize: 11, color: '#5E7A64' },
  renameInput: {
    flex: 1,
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#2D5A27',
    borderRadius: 8,
    paddingHorizontal: 8,
    paddingVertical: 4,
    fontSize: 13,
    color: '#1F2923',
  },
});
