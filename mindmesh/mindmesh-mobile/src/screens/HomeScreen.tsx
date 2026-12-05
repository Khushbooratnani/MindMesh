import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  ScrollView,
  Image,
  StyleSheet,
  ActivityIndicator,
  RefreshControl,
  Modal,
  Alert,
  Platform,
  useWindowDimensions,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { MindMeshLogo } from '../components/MindMeshLogo';
import { FloatingBottomDock } from '../components/FloatingBottomDock';
import { ImageViewerModal } from '../components/ImageViewerModal';
import { AuthenticatedMediaImage } from '../components/AuthenticatedMediaImage';
import { AudioMemoryPlayer } from '../components/AudioMemoryPlayer';
import { MemoryItem, ScreenId, Group } from '../types';
import { useAuth } from '../auth/AuthContext';
import {
  getUsernameStatus,
  checkUsernameAvailable,
  updateUsername,
  getInboxUnreadCount,
  getGroups,
  createInvitation,
  createGroupInviteLink,
} from '../services/apiClient';

interface HomeProps {
  memories: MemoryItem[];
  totalCount?: number;
  isLoadingFeed?: boolean;
  feedError?: string | null;
  onRefreshFeed?: () => void;
  onNavigate: (id: ScreenId, params?: any) => void;
  onSelectMemory: (memory: MemoryItem) => void;
}

const FeedImageCard: React.FC<{
  imageUri: string;
  title?: string;
  onPress: () => void;
}> = ({ imageUri, title, onPress }) => (
  <AuthenticatedMediaImage
    uri={imageUri}
    title={title}
    onPress={onPress}
    showZoomBadge
    zoomLabel="Full View"
    containerStyle={styles.cardImageContainer}
    minHeight={180}
    maxHeight={380}
  />
);

export const HomeScreen: React.FC<HomeProps> = ({
  memories,
  totalCount,
  isLoadingFeed = false,
  feedError = null,
  onRefreshFeed,
  onNavigate,
  onSelectMemory,
}) => {
  const { user, signOut } = useAuth();
  const { width: windowWidth } = useWindowDimensions();
  const isMobile = Platform.OS !== 'web' || windowWidth < 768;
  const [activeFilter, setActiveFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [isProfileModalOpen, setIsProfileModalOpen] = useState(false);
  const [viewerImageUri, setViewerImageUri] = useState<string | null>(null);
  const [viewerTitle, setViewerTitle] = useState<string | undefined>(undefined);

  // Username management state & 30-day cooldown
  const [usernameStatus, setUsernameStatus] = useState<{
    handle: string | null;
    email: string | null;
    can_change: boolean;
    next_change_date: string | null;
    days_remaining: number;
    message: string;
  } | null>(null);
  const [isEditingUsername, setIsEditingUsername] = useState(false);
  const [editUsernameInput, setEditUsernameInput] = useState('');
  const [isCheckingAvailability, setIsCheckingAvailability] = useState(false);
  const [availabilityResult, setAvailabilityResult] = useState<{ available: boolean; message: string } | null>(null);
  const [isUpdatingUsername, setIsUpdatingUsername] = useState(false);
  const [usernameError, setUsernameError] = useState<string | null>(null);
  const [inboxUnreadCount, setInboxUnreadCount] = useState<number>(0);

  // Membership & Invite Friends state
  const [joinedGroups, setJoinedGroups] = useState<Group[]>([]);
  const [groupsLoaded, setGroupsLoaded] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [inviteGroupId, setInviteGroupId] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteStatus, setInviteStatus] = useState<string | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviteLinkResult, setInviteLinkResult] = useState<string | null>(null);
  const [isInviting, setIsInviting] = useState(false);

  useEffect(() => {
    let isMounted = true;
    getInboxUnreadCount()
      .then((count) => {
        if (isMounted) setInboxUnreadCount(count);
      })
      .catch(() => {});
    getGroups()
      .then((gList) => {
        if (isMounted) {
          setJoinedGroups(gList || []);
          setGroupsLoaded(true);
        }
      })
      .catch(() => {
        if (isMounted) setGroupsLoaded(true);
      });
    return () => {
      isMounted = false;
    };
  }, [user?.id]);

  const eligibleInviteGroups = joinedGroups.filter(
    (g) => !g.my_role || g.my_role === 'OWNER' || g.my_role === 'ADMIN'
  );

  const handleOpenInviteFriends = () => {
    setInviteStatus(null);
    setInviteError(null);
    setInviteLinkResult(null);
    setInviteEmail('');
    if (eligibleInviteGroups.length === 0) {
      Alert.alert(
        'Create a Group First',
        'Create a group to invite friends and start building shared memories together.',
        [
          { text: 'Cancel', style: 'cancel' },
          { text: 'Create a Group', onPress: () => onNavigate('groups') },
        ]
      );
      return;
    }
    setInviteGroupId(eligibleInviteGroups[0].id);
    setIsInviteModalOpen(true);
  };

  const handleSendEmailInvite = async () => {
    if (!inviteGroupId || !inviteEmail.trim()) {
      setInviteError('Please enter a friend’s email address.');
      return;
    }
    setIsInviting(true);
    setInviteError(null);
    setInviteStatus(null);
    try {
      await createInvitation(inviteGroupId, inviteEmail.trim(), 'MEMBER');
      setInviteStatus(`Invitation sent to ${inviteEmail.trim()}.`);
      setInviteEmail('');
    } catch (e: any) {
      setInviteError(e?.message || 'Failed to send invitation.');
    } finally {
      setIsInviting(false);
    }
  };

  const handleGenerateInviteLink = async () => {
    if (!inviteGroupId) return;
    setIsInviting(true);
    setInviteError(null);
    try {
      const res = await createGroupInviteLink(inviteGroupId, 'MEMBER', 7);
      setInviteLinkResult(res.web_fallback_url || res.deep_link);
    } catch (e: any) {
      setInviteError(e?.message || 'Failed to generate invite link.');
    } finally {
      setIsInviting(false);
    }
  };

  const fetchUsernameStatus = async () => {
    try {
      const status = await getUsernameStatus();
      setUsernameStatus(status);
      if (status.handle) {
        setEditUsernameInput(status.handle);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (isProfileModalOpen) {
      fetchUsernameStatus();
      setIsEditingUsername(false);
      setAvailabilityResult(null);
      setUsernameError(null);
    }
  }, [isProfileModalOpen]);

  const handleCheckAvailability = async () => {
    const clean = editUsernameInput.trim().replace(/^@/, '');
    if (!clean || clean.length < 3) {
      setUsernameError('Username must be at least 3 characters.');
      return;
    }
    setIsCheckingAvailability(true);
    setUsernameError(null);
    try {
      const res = await checkUsernameAvailable(clean);
      setAvailabilityResult(res);
    } catch (e: any) {
      setUsernameError(e.message || 'Availability check failed.');
    } finally {
      setIsCheckingAvailability(false);
    }
  };

  const handleSaveUsername = async () => {
    const clean = editUsernameInput.trim().replace(/^@/, '');
    if (!clean) return;
    setIsUpdatingUsername(true);
    setUsernameError(null);
    try {
      const res = await updateUsername(clean);
      Alert.alert('Username Updated', res.message || 'Your username has been updated successfully.');
      setIsEditingUsername(false);
      setAvailabilityResult(null);
      await fetchUsernameStatus();
    } catch (e: any) {
      setUsernameError(e.message || 'Failed to update username.');
    } finally {
      setIsUpdatingUsername(false);
    }
  };

  const filterTabs = [
    { id: 'all', label: 'All Items', icon: 'apps' },
    { id: 'nearby', label: '📍 Places', icon: 'location' },
    { id: 'voice', label: '🎙️ Voice', icon: 'mic' },
    { id: 'photo', label: '📸 Photos', icon: 'image' },
    { id: 'note', label: '📝 Notes', icon: 'document-text' },
  ];

  const handleClearSearch = () => {
    setSearchQuery('');
  };

  // Local feed filtering across title, content, snippet, transcript, tags, location, entities
  const filteredMemories = memories.filter((m) => {
    // P0 PRIVACY ISOLATION: Main Stream feed must NEVER render Private Locker memories
    if (m.privacy === 'encrypted' || m.isEncrypted || m.rawMemoryV1?.system?.privacy === 'PRIVATE_LOCKER') {
      return false;
    }

    if (activeFilter === 'nearby') {
      const hasLocation = Boolean(m.location || (m.entities && m.entities.some((e) => e.type === 'place')));
      if (!hasLocation) return false;
    } else if (activeFilter !== 'all' && m.type !== activeFilter) {
      return false;
    }

    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase().trim();
      const matchTitle = m.title?.toLowerCase().includes(q);
      const matchSnippet = m.snippet?.toLowerCase().includes(q);
      const matchFullContent = m.fullContent?.toLowerCase().includes(q);
      const matchTranscript = m.transcript?.toLowerCase().includes(q);
      const matchLocation = m.location?.toLowerCase().includes(q);
      const matchTags = m.tags?.some((t) => t.toLowerCase().includes(q));
      const matchEntities = m.entities?.some((e) => e.name.toLowerCase().includes(q));
      const matchCleanText = m.rawMemoryV1?.content?.clean_text?.toLowerCase().includes(q);
      const matchSummary = m.rawMemoryV1?.content?.summary?.toLowerCase().includes(q);
      const matchUserContext = m.rawMemoryV1?.user_context?.toLowerCase().includes(q);

      if (
        !matchTitle &&
        !matchSnippet &&
        !matchFullContent &&
        !matchTranscript &&
        !matchLocation &&
        !matchTags &&
        !matchEntities &&
        !matchCleanText &&
        !matchSummary &&
        !matchUserContext
      ) {
        return false;
      }
    }
    return true;
  });

  const displayCount = totalCount !== undefined ? totalCount : memories.length;

  return (
    <SafeAreaView style={styles.safeArea}>
      <View style={styles.container}>
        {/* Top Header */}
        <View style={styles.topHeader}>
          <View style={styles.logoGroup}>
            <MindMeshLogo size="sm" withText={false} />
            <View>
              <Text style={styles.headerTitle}>Mind Stream</Text>
              <Text style={styles.headerSubtitle}>
                {groupsLoaded && joinedGroups.length === 0
                  ? 'Your Private Memory Space'
                  : `${displayCount} Group Memories`}
              </Text>
            </View>
          </View>

          <View style={styles.headerActionGroup}>
            {onRefreshFeed && (
              <TouchableOpacity
                style={styles.refreshButton}
                onPress={onRefreshFeed}
                disabled={isLoadingFeed}
                activeOpacity={0.8}
              >
                <Ionicons name="refresh" size={18} color={isLoadingFeed ? '#A8BCAD' : '#4A6B53'} />
              </TouchableOpacity>
            )}
            <TouchableOpacity
              style={styles.addQuickButton}
              onPress={() => onNavigate('composer', { origin: 'home' })}
              activeOpacity={0.8}
            >
              <Ionicons name="add" size={20} color="#FFFFFF" />
            </TouchableOpacity>
            <TouchableOpacity
              style={styles.inboxButton}
              onPress={() => onNavigate('inbox')}
              activeOpacity={0.8}
            >
              <Ionicons name="mail-outline" size={19} color="#4A6B53" />
              {inboxUnreadCount > 0 ? (
                <View style={styles.inboxBadge}>
                  <Text style={styles.inboxBadgeText}>
                    {inboxUnreadCount > 9 ? '9+' : inboxUnreadCount}
                  </Text>
                </View>
              ) : null}
            </TouchableOpacity>

            <TouchableOpacity
              style={styles.profileButton}
              onPress={() => setIsProfileModalOpen(true)}
              activeOpacity={0.8}
            >
              <View style={styles.avatarCircle}>
                <Text style={styles.avatarInitial}>
                  {(user?.name || user?.email || 'U')[0].toUpperCase()}
                </Text>
              </View>
            </TouchableOpacity>
          </View>
        </View>

        {/* Stream Filter Search Box */}
        <View style={styles.searchBox}>
          <Ionicons
            name="search"
            size={18}
            color={searchQuery.trim() ? '#4A6B53' : '#8A9E8F'}
            style={styles.searchIcon}
          />
          <TextInput
            value={searchQuery}
            onChangeText={setSearchQuery}
            placeholder="Search memories in stream..."
            placeholderTextColor="#8A9E8F"
            style={styles.searchInput}
          />
          {searchQuery.length > 0 && (
            <TouchableOpacity onPress={handleClearSearch} style={styles.clearSearchBtn}>
              <Ionicons name="close-circle" size={18} color="#8A9E8F" />
            </TouchableOpacity>
          )}
        </View>

        {/* Filter Pills */}
        <View style={styles.filterContainer}>
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.filterScroll}
          >
            {filterTabs.map((tab) => {
              const isActive = activeFilter === tab.id;
              return (
                <TouchableOpacity
                  key={tab.id}
                  onPress={() => setActiveFilter(tab.id)}
                  style={[styles.filterPill, isActive && styles.filterPillActive]}
                  activeOpacity={0.8}
                >
                  <Text
                    style={[
                      styles.filterPillText,
                      isActive && styles.filterPillTextActive,
                    ]}
                  >
                    {tab.label}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </ScrollView>
        </View>

        {/* Memory Cards Scroll Stream */}
        <ScrollView
          style={styles.cardsStream}
          contentContainerStyle={styles.cardsStreamContent}
          showsVerticalScrollIndicator={false}
          refreshControl={
            onRefreshFeed ? (
              <RefreshControl
                refreshing={isLoadingFeed && filteredMemories.length > 0}
                onRefresh={onRefreshFeed}
                tintColor="#4A6B53"
              />
            ) : undefined
          }
        >

          {filteredMemories.length === 0 ? (
            isLoadingFeed || !groupsLoaded ? (
              <View style={styles.emptyState}>
                <ActivityIndicator size="large" color="#4A6B53" />
                <Text style={styles.emptyStateTitle}>Loading your personalized feed...</Text>
              </View>
            ) : feedError ? (
              <View style={styles.emptyState}>
                <Ionicons name="cloud-offline-outline" size={36} color="#DC2626" />
                <Text style={styles.emptyStateTitle}>Could not load your feed</Text>
                <Text style={styles.emptyStateDesc}>{feedError}</Text>
                {onRefreshFeed && (
                  <TouchableOpacity
                    style={styles.welcomePrimaryBtn}
                    onPress={onRefreshFeed}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="refresh" size={16} color="#FFFFFF" />
                    <Text style={styles.welcomePrimaryBtnText}>Retry</Text>
                  </TouchableOpacity>
                )}
              </View>
            ) : searchQuery.trim() ? (
              <View style={styles.emptyState}>
                <Ionicons name="search" size={36} color="#8A9E8F" />
                <Text style={styles.emptyStateTitle}>No matching memories found</Text>
                <Text style={styles.emptyStateDesc}>
                  No memories in your joined groups match "{searchQuery}".
                </Text>
              </View>
            ) : joinedGroups.length === 0 ? (
              <View style={styles.welcomeCard}>
                <View style={styles.welcomeHeroBadge}>
                  <MindMeshLogo size="sm" withText={false} />
                </View>
                <Text style={styles.welcomeTitle}>Welcome to MindMesh</Text>
                <Text style={styles.welcomeTagline}>Your memories, connected.</Text>

                <View style={styles.welcomeSection}>
                  <Text style={styles.welcomeSectionTitle}>About MindMesh</Text>
                  <Text style={styles.welcomeBody}>
                    MindMesh is your AI-powered second brain, designed to help you capture meaningful experiences, preserve personal memories and rediscover shared moments with the people who matter.
                  </Text>
                </View>

                <View style={styles.welcomeSection}>
                  <Text style={styles.welcomeSectionTitle}>How does it work?</Text>

                  <View style={styles.howItWorksItem}>
                    <View style={styles.howIconCircle}>
                      <Ionicons name="camera-outline" size={18} color="#2D5A27" />
                    </View>
                    <View style={styles.howTextWrap}>
                      <Text style={styles.howItemTitle}>Capture your memories</Text>
                      <Text style={styles.howItemDesc}>
                        Save photos, voice notes, experiences and thoughts.
                      </Text>
                    </View>
                  </View>

                  <View style={styles.howItWorksItem}>
                    <View style={styles.howIconCircle}>
                      <Ionicons name="people-outline" size={18} color="#2D5A27" />
                    </View>
                    <View style={styles.howTextWrap}>
                      <Text style={styles.howItemTitle}>Connect with your people</Text>
                      <Text style={styles.howItemDesc}>
                        Create or join groups and build shared memories with friends, family or teammates.
                      </Text>
                    </View>
                  </View>

                  <View style={styles.howItWorksItem}>
                    <View style={styles.howIconCircle}>
                      <Ionicons name="sparkles-outline" size={18} color="#2D5A27" />
                    </View>
                    <View style={styles.howTextWrap}>
                      <Text style={styles.howItemTitle}>Rediscover with MindSeek</Text>
                      <Text style={styles.howItemDesc}>
                        Ask natural questions and find meaningful information from your authorized memories.
                      </Text>
                    </View>
                  </View>

                  <View style={styles.howItWorksItem}>
                    <View style={styles.howIconCircle}>
                      <Ionicons name="lock-closed-outline" size={18} color="#2D5A27" />
                    </View>
                    <View style={styles.howTextWrap}>
                      <Text style={styles.howItemTitle}>Keep personal memories private</Text>
                      <Text style={styles.howItemDesc}>
                        Use your Private Locker to securely preserve personal memories.
                      </Text>
                    </View>
                  </View>
                </View>

                <View style={styles.welcomeTogetherBox}>
                  <Text style={styles.welcomeTogetherTitle}>Memories are better together</Text>
                  <Text style={styles.welcomeTogetherDesc}>
                    Invite your friends and start building your shared memory space.
                  </Text>
                </View>

                <View style={styles.welcomeActionsGrid}>
                  <TouchableOpacity
                    style={styles.welcomePrimaryBtn}
                    onPress={handleOpenInviteFriends}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="person-add-outline" size={17} color="#FFFFFF" />
                    <Text style={styles.welcomePrimaryBtnText}>Invite Friends</Text>
                  </TouchableOpacity>

                  <TouchableOpacity
                    style={styles.welcomeSecondaryBtn}
                    onPress={() => onNavigate('groups')}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="people-circle-outline" size={17} color="#2D5A27" />
                    <Text style={styles.welcomeSecondaryBtnText}>Create a Group</Text>
                  </TouchableOpacity>

                  <TouchableOpacity
                    style={styles.welcomeSecondaryBtn}
                    onPress={() => onNavigate('inbox')}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="mail-open-outline" size={17} color="#2D5A27" />
                    <Text style={styles.welcomeSecondaryBtnText}>View or Accept Invitations</Text>
                  </TouchableOpacity>

                  <TouchableOpacity
                    style={styles.welcomeGhostBtn}
                    onPress={() => onNavigate('composer', { destination: 'locker', origin: 'locker' })}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="lock-closed-outline" size={16} color="#4A6B53" />
                    <Text style={styles.welcomeGhostBtnText}>Add a Private Memory</Text>
                  </TouchableOpacity>
                </View>
              </View>
            ) : (
              <View style={styles.emptyState}>
                <Ionicons name="people-outline" size={38} color="#4A6B53" />
                <Text style={styles.emptyStateTitle}>No group memories yet</Text>
                <Text style={styles.emptyStateDesc}>
                  You’re in {joinedGroups.length} {joinedGroups.length === 1 ? 'group' : 'groups'}. Share the first memory or invite friends to start building together.
                </Text>
                <View style={{ flexDirection: 'row', gap: 10, marginTop: 14 }}>
                  <TouchableOpacity
                    style={styles.welcomePrimaryBtn}
                    onPress={() => onNavigate('composer', { destination: 'group', origin: 'home' })}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="add-circle-outline" size={16} color="#FFFFFF" />
                    <Text style={styles.welcomePrimaryBtnText}>Add Group Memory</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={styles.welcomeSecondaryBtn}
                    onPress={handleOpenInviteFriends}
                    activeOpacity={0.85}
                  >
                    <Ionicons name="person-add-outline" size={16} color="#2D5A27" />
                    <Text style={styles.welcomeSecondaryBtnText}>Invite Friends</Text>
                  </TouchableOpacity>
                </View>
              </View>
            )
          ) : (
            filteredMemories.map((item, mIdx) => (
              <TouchableOpacity
                key={item.id || item.rawMemoryV1?.memory_id || `feed-mem-${mIdx}`}
                onPress={() => {
                  onSelectMemory(item);
                  onNavigate('memory_detail');
                }}
                style={styles.card}
                activeOpacity={0.85}
              >
                {/* Card Top Row */}
                <View style={styles.cardHeader}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 1 }}>
                    <View style={styles.typeBadge}>
                      <Text style={styles.typeBadgeIcon}>
                        {item.type === 'voice' && '🎙️'}
                        {item.type === 'photo' && '📸'}
                        {item.type === 'receipt' && '🧾'}
                        {item.type === 'note' && '📝'}
                      </Text>
                      <Text style={styles.typeBadgeText}>{(item.type || 'NOTE').toUpperCase()}</Text>
                    </View>
                    {item.groupName ? (
                      <View style={styles.groupBadge}>
                        <Ionicons name="people" size={11} color="#2D5A27" />
                        <Text style={styles.groupBadgeText} numberOfLines={1}>
                          {item.groupName}
                        </Text>
                      </View>
                    ) : null}
                  </View>
                  <Text style={styles.cardTimestamp}>{item.dateStr}</Text>
                </View>

                {/* Card Title */}
                <Text style={styles.cardTitle} numberOfLines={2}>
                  {item.title}
                </Text>

                {/* Horizontal Tile Body: Media Left, Info Right (Desktop unchanged; Mobile stacks audio & constrains image 38%/62% with minWidth: 0) */}
                <View style={{
                  flexDirection: (isMobile && item.type === 'voice' && item.audioUri) ? 'column' : 'row',
                  gap: isMobile ? 10 : 14,
                  alignItems: (isMobile && item.type === 'voice' && item.audioUri) ? 'stretch' : 'flex-start',
                  marginTop: 6,
                }}>
                  <View style={
                    isMobile
                      ? (item.type === 'voice' && item.audioUri
                          ? { width: '100%' }
                          : { width: '38%', maxWidth: 130, flexShrink: 0, overflow: 'hidden', borderRadius: 12 })
                      : { width: 230, flexShrink: 0 }
                  }>
                    {item.imageUri ? (
                      <FeedImageCard
                        imageUri={item.imageUri}
                        title={item.title}
                        onPress={() => {
                          setViewerImageUri(item.imageUri!);
                          setViewerTitle(item.title);
                        }}
                      />
                    ) : item.type === 'voice' && item.audioUri ? (
                      <AudioMemoryPlayer
                        uri={item.audioUri}
                        title={item.title || 'Voice Memo'}
                        compact
                      />
                    ) : (
                      <View style={{ height: 100, borderRadius: 12, backgroundColor: '#F3F7F4', borderWidth: 1, borderColor: '#DCE6DF', alignItems: 'center', justifyContent: 'center' }}>
                        <Ionicons name={item.location ? 'location-outline' : 'document-text-outline'} size={28} color="#4A6B53" />
                      </View>
                    )}
                  </View>

                  <View style={{ flex: 1, minWidth: 0 }}>
                    {/* Snippet */}
                    <Text style={styles.cardSnippet} numberOfLines={3}>
                      {item.snippet}
                    </Text>

                    {/* Contributor Attribution */}
                    <View style={styles.contributorRow}>
                      <Ionicons name="person-circle-outline" size={13} color="#4A6B53" />
                      <Text style={styles.contributorText} numberOfLines={1}>
                        {item.contributor || (item.contributorEmail ? `Contributed by: ${item.contributorEmail}` : 'Contributor unavailable')}
                      </Text>
                    </View>

                    {/* Card Footer: Location & Tags */}
                    <View style={styles.cardFooter}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 1 }}>
                    {item.location ? (
                      <View style={styles.locationTag}>
                        <Ionicons name="location-sharp" size={12} color="#4A6B53" />
                        <Text style={styles.locationText} numberOfLines={1}>
                          {item.location}
                        </Text>
                      </View>
                    ) : (
                      <View style={styles.locationTag}>
                        <Ionicons name="finger-print-outline" size={12} color="#5E7A64" />
                        <Text style={styles.locationText} numberOfLines={1}>
                          ID: {(item.id || '').slice(0, 8)}...
                        </Text>
                      </View>
                    )}
                  </View>

                  <View style={styles.tagList}>
                    {item.tags.slice(0, 2).map((tag, idx) => (
                      <View key={`${item.id}-tag-${tag}-${idx}`} style={styles.tagChip}>
                        <Text style={styles.tagText}>#{tag}</Text>
                      </View>
                    ))}
                  </View>
                </View>
                  </View>
                </View>
              </TouchableOpacity>
            ))
          )}
        </ScrollView>

        {/* Invite Friends Modal */}
        <Modal visible={isInviteModalOpen} transparent animationType="fade">
          <View style={styles.modalOverlay}>
            <View style={styles.modalSheet}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Invite Friends</Text>
                <TouchableOpacity onPress={() => setIsInviteModalOpen(false)}>
                  <Ionicons name="close" size={20} color="#5E7A64" />
                </TouchableOpacity>
              </View>

              <Text style={{ fontSize: 12, color: '#5E7A64', marginBottom: 10 }}>
                Select a group and invite friends via email or a shareable link.
              </Text>

              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 12 }}>
                {eligibleInviteGroups.map((g) => (
                  <TouchableOpacity
                    key={g.id}
                    onPress={() => {
                      setInviteGroupId(g.id);
                      setInviteLinkResult(null);
                    }}
                    style={{
                      paddingVertical: 6,
                      paddingHorizontal: 12,
                      borderRadius: 14,
                      backgroundColor: inviteGroupId === g.id ? '#2D5A27' : '#FAF7F0',
                      borderWidth: 1,
                      borderColor: inviteGroupId === g.id ? '#2D5A27' : '#D5CDBC',
                      marginRight: 8,
                    }}
                  >
                    <Text
                      style={{
                        fontSize: 12,
                        fontWeight: '700',
                        color: inviteGroupId === g.id ? '#FFFFFF' : '#1F2923',
                      }}
                    >
                      {g.name}
                    </Text>
                  </TouchableOpacity>
                ))}
              </ScrollView>

              <TextInput
                style={[styles.usernameInput, { backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#D5CDBC', borderRadius: 10, paddingHorizontal: 12, marginBottom: 10, flex: 0 }]}
                placeholder="Friend's email address"
                placeholderTextColor="#8A9E8F"
                keyboardType="email-address"
                autoCapitalize="none"
                value={inviteEmail}
                onChangeText={setInviteEmail}
              />

              {inviteError ? (
                <Text style={{ fontSize: 12, color: '#DC2626', marginBottom: 8 }}>{inviteError}</Text>
              ) : null}
              {inviteStatus ? (
                <Text style={{ fontSize: 12, color: '#16A34A', marginBottom: 8 }}>{inviteStatus}</Text>
              ) : null}
              {inviteLinkResult ? (
                <View style={{ backgroundColor: '#F4EFE6', padding: 10, borderRadius: 10, marginBottom: 10 }}>
                  <Text style={{ fontSize: 11, fontWeight: '700', color: '#2D5A27', marginBottom: 4 }}>
                    Shareable Invite Link:
                  </Text>
                  <Text selectable style={{ fontSize: 11, color: '#1F2923' }}>
                    {inviteLinkResult}
                  </Text>
                </View>
              ) : null}

              <View style={{ flexDirection: 'row', gap: 8 }}>
                <TouchableOpacity
                  style={[styles.welcomePrimaryBtn, { flex: 1 }]}
                  onPress={handleSendEmailInvite}
                  disabled={isInviting}
                >
                  <Text style={styles.welcomePrimaryBtnText}>
                    {isInviting ? 'Sending...' : 'Send Invite'}
                  </Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.welcomeSecondaryBtn, { flex: 1 }]}
                  onPress={handleGenerateInviteLink}
                  disabled={isInviting}
                >
                  <Text style={styles.welcomeSecondaryBtnText}>Get Invite Link</Text>
                </TouchableOpacity>
              </View>
            </View>
          </View>
        </Modal>

        {/* User Profile & Account Modal */}
        <Modal visible={isProfileModalOpen} transparent animationType="slide">
          <View style={styles.modalOverlay}>
            <View style={styles.modalSheet}>
              <View style={styles.modalHeader}>
                <Text style={styles.modalTitle}>Sovereign Account</Text>
                <TouchableOpacity onPress={() => setIsProfileModalOpen(false)}>
                  <Ionicons name="close" size={20} color="#5E7A64" />
                </TouchableOpacity>
              </View>

              <View style={styles.profileUserCard}>
                <View style={styles.profileAvatarLg}>
                  <Text style={styles.profileAvatarInitialLg}>
                    {(user?.name || user?.email || 'U')[0].toUpperCase()}
                  </Text>
                </View>
                <View style={styles.profileUserInfo}>
                  <Text style={styles.profileUserName}>{user?.name || 'MindMesh User'}</Text>
                  <Text style={styles.profileUserEmail}>{user?.email || 'sovereign@mindmesh.local'}</Text>
                  <View style={styles.profileIdBadge}>
                    <Ionicons name="key-outline" size={12} color="#4A6B53" />
                    <Text style={styles.profileIdText}>ID: {user?.id || 'U_DEVELOPMENT'}</Text>
                  </View>
                </View>
              </View>

              {/* Unique MindMesh Username Section with 30-day Cooldown */}
              <View style={styles.usernameSection}>
                <View style={styles.usernameSectionHeader}>
                  <View style={styles.usernameHeaderLeft}>
                    <Ionicons name="at-circle-outline" size={16} color="#4A6B53" />
                    <Text style={styles.usernameSectionTitle}>MindMesh Username</Text>
                  </View>
                  {!isEditingUsername && (
                    <TouchableOpacity
                      onPress={() => {
                        setIsEditingUsername(true);
                        setEditUsernameInput(usernameStatus?.handle || '');
                        setAvailabilityResult(null);
                        setUsernameError(null);
                      }}
                      disabled={usernameStatus ? !usernameStatus.can_change : false}
                      style={[
                        styles.editUsernameBtn,
                        usernameStatus && !usernameStatus.can_change && styles.editUsernameBtnDisabled,
                      ]}
                    >
                      <Text
                        style={[
                          styles.editUsernameBtnText,
                          usernameStatus && !usernameStatus.can_change && styles.editUsernameBtnTextDisabled,
                        ]}
                      >
                        {usernameStatus?.handle ? 'Change' : 'Claim @username'}
                      </Text>
                    </TouchableOpacity>
                  )}
                </View>

                {!isEditingUsername ? (
                  <View style={styles.currentUsernameBox}>
                    <Text style={styles.currentUsernameLabel}>Current Handle:</Text>
                    <Text style={styles.currentUsernameValue}>
                      {usernameStatus?.handle ? `@${usernameStatus.handle}` : 'No username set'}
                    </Text>
                    {usernameStatus && !usernameStatus.can_change && (
                      <View style={styles.cooldownBadge}>
                        <Ionicons name="time-outline" size={13} color="#92400E" />
                        <Text style={styles.cooldownText}>
                          Cooldown: Next change available in {usernameStatus.days_remaining} day{usernameStatus.days_remaining === 1 ? '' : 's'}{usernameStatus.next_change_date ? ` (${new Date(usernameStatus.next_change_date).toLocaleDateString()})` : ''}
                        </Text>
                      </View>
                    )}
                    {usernameStatus?.can_change && (
                      <Text style={styles.cooldownEligibleText}>
                        Eligible to change username (30-day cooldown applies upon change)
                      </Text>
                    )}
                  </View>
                ) : (
                  <View style={styles.editUsernameBox}>
                    <View style={styles.usernameInputRow}>
                      <Text style={styles.atPrefix}>@</Text>
                      <TextInput
                        style={styles.usernameInput}
                        value={editUsernameInput}
                        onChangeText={(t) => {
                          setEditUsernameInput(t.replace(/[^a-zA-Z0-9_]/g, ''));
                          setAvailabilityResult(null);
                          setUsernameError(null);
                        }}
                        placeholder="new_username"
                        placeholderTextColor="#8A9E8F"
                        autoCapitalize="none"
                        autoCorrect={false}
                        maxLength={30}
                      />
                      <TouchableOpacity
                        style={styles.checkAvailBtn}
                        onPress={handleCheckAvailability}
                        disabled={isCheckingAvailability || editUsernameInput.length < 3}
                      >
                        {isCheckingAvailability ? (
                          <ActivityIndicator size="small" color="#4A6B53" />
                        ) : (
                          <Text style={styles.checkAvailBtnText}>Check</Text>
                        )}
                      </TouchableOpacity>
                    </View>

                    {availabilityResult && (
                      <View style={styles.availResultRow}>
                        <Ionicons
                          name={availabilityResult.available ? 'checkmark-circle' : 'close-circle'}
                          size={14}
                          color={availabilityResult.available ? '#16A34A' : '#DC2626'}
                        />
                        <Text
                          style={[
                            styles.availResultText,
                            { color: availabilityResult.available ? '#16A34A' : '#DC2626' },
                          ]}
                        >
                          {availabilityResult.message}
                        </Text>
                      </View>
                    )}

                    {usernameError && (
                      <Text style={styles.usernameErrorText}>{usernameError}</Text>
                    )}

                    <View style={styles.usernameActionRow}>
                      <TouchableOpacity
                        style={styles.cancelUsernameBtn}
                        onPress={() => {
                          setIsEditingUsername(false);
                          setUsernameError(null);
                          setAvailabilityResult(null);
                        }}
                      >
                        <Text style={styles.cancelUsernameBtnText}>Cancel</Text>
                      </TouchableOpacity>

                      <TouchableOpacity
                        style={[
                          styles.saveUsernameBtn,
                          (!editUsernameInput || editUsernameInput.length < 3 || isUpdatingUsername) && styles.saveUsernameBtnDisabled,
                        ]}
                        onPress={handleSaveUsername}
                        disabled={!editUsernameInput || editUsernameInput.length < 3 || isUpdatingUsername}
                      >
                        {isUpdatingUsername ? (
                          <ActivityIndicator size="small" color="#FFFFFF" />
                        ) : (
                          <Text style={styles.saveUsernameBtnText}>Confirm Change</Text>
                        )}
                      </TouchableOpacity>
                    </View>
                  </View>
                )}
              </View>

              <TouchableOpacity
                style={styles.logoutButton}
                onPress={async () => {
                  setIsProfileModalOpen(false);
                  await signOut();
                  onNavigate('login');
                }}
                activeOpacity={0.88}
              >
                <Ionicons name="log-out-outline" size={18} color="#D9534F" />
                <Text style={styles.logoutButtonText}>Sign Out of MindMesh</Text>
              </TouchableOpacity>
            </View>
          </View>
        </Modal>

        {/* Zoomable Image Viewer Modal */}
        <ImageViewerModal
          visible={Boolean(viewerImageUri)}
          imageUri={viewerImageUri}
          title={viewerTitle}
          onClose={() => setViewerImageUri(null)}
        />

        {/* Floating Bottom Navigation Dock */}
        <FloatingBottomDock activeScreenId="home" onNavigate={onNavigate} />
      </View>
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
    paddingHorizontal: 16,
    paddingTop: 10,
  },
  topHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 10,
  },
  logoGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  headerActionGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  refreshButton: {
    width: 36,
    height: 36,
    borderRadius: 12,
    backgroundColor: '#EBF4ED',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: '#D2E8D7',
  },
  headerTitle: {
    fontSize: 20,
    fontWeight: '800',
    color: '#233529',
    letterSpacing: -0.4,
  },
  headerSubtitle: {
    fontSize: 10,
    fontWeight: '700',
    color: '#5E7A64',
    textTransform: 'uppercase',
    letterSpacing: 0.8,
  },
  addQuickButton: {
    width: 38,
    height: 38,
    borderRadius: 12,
    backgroundColor: '#4A6B53',
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#4A6B53',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.25,
    shadowRadius: 4,
    elevation: 2,
  },
  inboxButton: {
    width: 38,
    height: 38,
    borderRadius: 12,
    backgroundColor: '#EBF4ED',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: '#D2E8D7',
    position: 'relative',
  },
  inboxBadge: {
    position: 'absolute',
    top: -4,
    right: -4,
    backgroundColor: '#E53E3E',
    borderRadius: 10,
    minWidth: 18,
    height: 18,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 4,
    borderWidth: 1.5,
    borderColor: '#FFFFFF',
  },
  inboxBadgeText: {
    color: '#FFFFFF',
    fontSize: 9,
    fontWeight: '800',
  },
  searchBox: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    paddingLeft: 12,
    paddingRight: 6,
    paddingVertical: 6,
    marginVertical: 8,
  },
  searchIcon: {
    marginRight: 6,
  },
  searchInput: {
    flex: 1,
    fontSize: 13,
    color: '#233529',
    paddingVertical: 4,
  },
  clearSearchBtn: {
    padding: 4,
    marginRight: 4,
  },
  searchSubmitBtn: {
    backgroundColor: '#4A6B53',
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: 10,
    alignItems: 'center',
    justifyContent: 'center',
    minWidth: 44,
  },
  searchSubmitBtnDisabled: {
    backgroundColor: '#A8BCAD',
  },
  searchSubmitText: {
    color: '#FFFFFF',
    fontSize: 12,
    fontWeight: '700',
  },
  searchLoadingBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EBF4ED',
    borderWidth: 1,
    borderColor: '#A3D4B0',
    borderRadius: 12,
    padding: 10,
    gap: 10,
    marginVertical: 4,
  },
  searchLoadingTitle: {
    fontSize: 12,
    fontWeight: '700',
    color: '#233529',
  },
  searchLoadingSubtitle: {
    fontSize: 10,
    color: '#5E7A64',
  },
  errorBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FDF2F2',
    borderWidth: 1,
    borderColor: '#F5C6CB',
    borderRadius: 12,
    padding: 10,
    gap: 10,
    marginVertical: 4,
  },
  errorTitle: {
    fontSize: 12,
    fontWeight: '700',
    color: '#D9534F',
  },
  errorSubtitle: {
    fontSize: 10,
    color: '#721C24',
  },
  retryBtn: {
    backgroundColor: '#D9534F',
    paddingVertical: 4,
    paddingHorizontal: 10,
    borderRadius: 8,
  },
  retryBtnText: {
    color: '#FFFFFF',
    fontSize: 11,
    fontWeight: '700',
  },
  answerCard: {
    backgroundColor: '#233529',
    borderRadius: 20,
    padding: 18,
    gap: 10,
    shadowColor: '#233529',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.25,
    shadowRadius: 8,
    elevation: 3,
  },
  answerHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  answerBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: '#4A6B53',
    paddingVertical: 4,
    paddingHorizontal: 10,
    borderRadius: 10,
  },
  answerBadgeText: {
    color: '#FFFFFF',
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 0.8,
  },
  dismissSearchBtn: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: '#354E3C',
    alignItems: 'center',
    justifyContent: 'center',
  },
  answerQuery: {
    fontSize: 13,
    fontStyle: 'italic',
    color: '#A3D4B0',
  },
  answerBody: {
    fontSize: 14,
    color: '#FFFFFF',
    lineHeight: 21,
    fontWeight: '500',
  },
  answerFooter: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderTopWidth: 1,
    borderTopColor: '#354E3C',
    paddingTop: 8,
    marginTop: 4,
  },
  answerFooterText: {
    fontSize: 10,
    color: '#A3D4B0',
    fontWeight: '600',
  },
  noMemoryCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 20,
    padding: 24,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: '#E5DFD5',
    gap: 12,
  },
  noMemoryHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    width: '100%',
  },
  noMemoryTitle: {
    fontSize: 16,
    fontWeight: '800',
    color: '#233529',
    textAlign: 'center',
  },
  noMemorySubtitle: {
    fontSize: 13,
    color: '#5E7A64',
    textAlign: 'center',
    lineHeight: 19,
  },
  returnToStreamBtn: {
    backgroundColor: '#4A6B53',
    paddingVertical: 8,
    paddingHorizontal: 16,
    borderRadius: 12,
    marginTop: 8,
  },
  returnToStreamText: {
    color: '#FFFFFF',
    fontSize: 12,
    fontWeight: '700',
  },
  sourcesHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 4,
    paddingTop: 8,
  },
  sourcesTitle: {
    fontSize: 11,
    fontWeight: '800',
    color: '#5E7A64',
    letterSpacing: 1.0,
  },
  sourcesReturnText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
    textDecorationLine: 'underline',
  },
  filterContainer: {
    marginVertical: 4,
  },
  filterScroll: {
    gap: 8,
    paddingRight: 8,
  },
  filterPill: {
    paddingVertical: 7,
    paddingHorizontal: 14,
    borderRadius: 12,
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#E5DFD5',
  },
  filterPillActive: {
    backgroundColor: '#4A6B53',
    borderColor: '#4A6B53',
  },
  filterPillText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#233529',
  },
  filterPillTextActive: {
    color: '#FFFFFF',
  },
  cardsStream: {
    flex: 1,
    marginTop: 6,
  },
  cardsStreamContent: {
    paddingBottom: 110,
    gap: 12,
  },
  contributorRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: '#F3F8F4',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
    alignSelf: 'flex-start',
    marginVertical: 4,
    borderWidth: 1,
    borderColor: '#E2EFE5',
  },
  contributorText: {
    fontSize: 11,
    fontWeight: '600',
    color: '#3F6149',
    maxWidth: 240,
  },
  card: {
    backgroundColor: '#FFFFFF',
    borderRadius: 20,
    padding: 16,
    borderWidth: 1,
    borderColor: '#E5DFD5',
    gap: 10,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.04,
    shadowRadius: 6,
    elevation: 1,
  },
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  typeBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: '#FAF7F0',
    paddingVertical: 3,
    paddingHorizontal: 8,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: '#D5CDBC',
  },
  typeBadgeIcon: {
    fontSize: 11,
  },
  typeBadgeText: {
    fontSize: 9,
    fontWeight: '800',
    color: '#4A6B53',
    letterSpacing: 0.5,
  },
  similarityBadge: {
    backgroundColor: '#EBF4ED',
    paddingVertical: 3,
    paddingHorizontal: 8,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: '#A3D4B0',
  },
  similarityText: {
    fontSize: 9,
    fontWeight: '700',
    color: '#2D5B3A',
  },
  cardTimestamp: {
    fontSize: 11,
    color: '#5E7A64',
    fontWeight: '500',
  },
  userContextBox: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FAF7F0',
    padding: 8,
    borderRadius: 10,
    gap: 6,
    borderLeftWidth: 3,
    borderLeftColor: '#4A6B53',
  },
  userContextLabel: {
    fontWeight: '800',
    color: '#233529',
  },
  userContextText: {
    fontSize: 11,
    color: '#425547',
    flex: 1,
  },
  cardTitle: {
    fontSize: 15,
    fontWeight: '800',
    color: '#233529',
    lineHeight: 20,
  },
  cardSnippet: {
    fontSize: 12,
    color: '#425547',
    lineHeight: 18,
  },
  cardImageContainer: {
    width: '100%',
    borderRadius: 14,
    overflow: 'hidden',
    backgroundColor: '#1E2822',
    marginTop: 6,
    marginBottom: 4,
    justifyContent: 'center',
    alignItems: 'center',
    minHeight: 180,
    maxHeight: 400,
  },
  cardImage: {
    width: '100%',
    height: '100%',
  },
  imageLoadingOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: 'rgba(30, 40, 34, 0.6)',
    zIndex: 2,
  },
  imageErrorContainer: {
    padding: 24,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  imageErrorText: {
    fontSize: 11,
    color: '#8B9E90',
    fontWeight: '600',
  },
  imageEvidenceBox: {
    borderRadius: 14,
    overflow: 'hidden',
    marginTop: 4,
  },
  zoomHintBadge: {
    position: 'absolute',
    bottom: 8,
    right: 8,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(0, 0, 0, 0.65)',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
    gap: 4,
  },
  zoomHintBadgeText: {
    color: '#FFFFFF',
    fontSize: 10,
    fontWeight: '700',
  },
  mediaMetadataBox: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FAF7F0',
    borderWidth: 1,
    borderColor: '#D5CDBC',
    borderRadius: 12,
    padding: 12,
    gap: 10,
  },
  mediaMetadataTitle: {
    fontSize: 12,
    fontWeight: '700',
    color: '#233529',
  },
  mediaMetadataSub: {
    fontSize: 10,
    color: '#5E7A64',
    marginTop: 2,
  },
  audioEvidenceBox: {
    gap: 4,
    marginTop: 4,
  },
  audioBar: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FAF7F0',
    padding: 10,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    gap: 10,
  },
  audioWaveform: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    height: 30,
  },
  waveLine: {
    width: 3,
    backgroundColor: '#4A6B53',
    borderRadius: 2,
  },
  audioDurationText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#5E7A64',
  },
  audioFilenameText: {
    fontSize: 10,
    color: '#5E7A64',
    paddingHorizontal: 4,
  },
  cardFooter: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: '#F0ECE1',
  },
  locationTag: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    maxWidth: '50%',
  },
  locationText: {
    fontSize: 10,
    color: '#5E7A64',
    fontWeight: '600',
  },
  tagList: {
    flexDirection: 'row',
    gap: 6,
  },
  tagChip: {
    backgroundColor: '#FAF7F0',
    paddingVertical: 2,
    paddingHorizontal: 7,
    borderRadius: 6,
  },
  tagText: {
    fontSize: 10,
    fontWeight: '700',
    color: '#4A6B53',
  },
  tapToViewText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
  },
  emptyState: {
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 48,
    paddingHorizontal: 24,
    gap: 10,
  },
  emptyStateTitle: {
    fontSize: 16,
    fontWeight: '800',
    color: '#233529',
  },
  emptyStateDesc: {
    fontSize: 12,
    color: '#5E7A64',
    textAlign: 'center',
    lineHeight: 18,
  },
  profileButton: {
    width: 38,
    height: 38,
    borderRadius: 12,
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#D5CDBC',
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarCircle: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: '#EBF4ED',
    alignItems: 'center',
    justifyContent: 'center',
  },
  avatarInitial: {
    fontSize: 13,
    fontWeight: '800',
    color: '#4A6B53',
  },
  modalOverlay: {
    flex: 1,
    backgroundColor: 'rgba(35, 53, 41, 0.45)',
    justifyContent: 'flex-end',
  },
  modalSheet: {
    backgroundColor: '#FAF7F0',
    borderTopLeftRadius: 28,
    borderTopRightRadius: 28,
    padding: 24,
    gap: 16,
    borderWidth: 1,
    borderColor: '#E5DFD5',
  },
  modalHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  modalTitle: {
    fontSize: 18,
    fontWeight: '800',
    color: '#233529',
    letterSpacing: -0.3,
  },
  profileUserCard: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#E5DFD5',
    borderRadius: 20,
    padding: 16,
    gap: 14,
  },
  profileAvatarLg: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: '#EBF4ED',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: '#D2E8D7',
  },
  profileAvatarInitialLg: {
    fontSize: 22,
    fontWeight: '800',
    color: '#4A6B53',
  },
  profileUserInfo: {
    flex: 1,
    gap: 2,
  },
  profileUserName: {
    fontSize: 16,
    fontWeight: '700',
    color: '#233529',
  },
  profileUserEmail: {
    fontSize: 12,
    color: '#5E7A64',
  },
  profileIdBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    marginTop: 4,
  },
  profileIdText: {
    fontSize: 11,
    fontWeight: '600',
    color: '#4A6B53',
  },
  profileVaultStatus: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#EBF4ED',
    borderWidth: 1,
    borderColor: '#D2E8D7',
    borderRadius: 14,
    padding: 12,
    gap: 8,
  },
  profileVaultText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#233529',
  },
  logoutButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#FDF2F2',
    borderWidth: 1,
    borderColor: '#F5C6CB',
    borderRadius: 18,
    paddingVertical: 14,
    gap: 8,
    marginTop: 4,
  },
  logoutButtonText: {
    fontSize: 14,
    fontWeight: '700',
    color: '#D9534F',
  },
  usernameSection: {
    backgroundColor: '#FAF7F0',
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    padding: 14,
    gap: 10,
  },
  usernameSectionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  usernameHeaderLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  usernameSectionTitle: {
    fontSize: 13,
    fontWeight: '700',
    color: '#233529',
  },
  editUsernameBtn: {
    paddingVertical: 4,
    paddingHorizontal: 10,
    backgroundColor: '#EBF4ED',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#D2E8D7',
  },
  editUsernameBtnDisabled: {
    backgroundColor: '#F3F4F6',
    borderColor: '#E5E7EB',
  },
  editUsernameBtnText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
  },
  editUsernameBtnTextDisabled: {
    color: '#9CA3AF',
  },
  currentUsernameBox: {
    gap: 4,
  },
  currentUsernameLabel: {
    fontSize: 11,
    color: '#5E7A64',
    fontWeight: '500',
  },
  currentUsernameValue: {
    fontSize: 15,
    fontWeight: '800',
    color: '#233529',
  },
  cooldownBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FEF3C7',
    borderWidth: 1,
    borderColor: '#FDE68A',
    borderRadius: 8,
    paddingVertical: 4,
    paddingHorizontal: 8,
    gap: 6,
    marginTop: 4,
  },
  cooldownText: {
    fontSize: 11,
    color: '#92400E',
    fontWeight: '600',
    flex: 1,
  },
  cooldownEligibleText: {
    fontSize: 11,
    color: '#16A34A',
    fontWeight: '600',
    marginTop: 4,
  },
  editUsernameBox: {
    gap: 8,
  },
  usernameInputRow: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    paddingHorizontal: 10,
  },
  atPrefix: {
    fontSize: 15,
    fontWeight: '700',
    color: '#4A6B53',
    marginRight: 4,
  },
  usernameInput: {
    flex: 1,
    paddingVertical: 8,
    fontSize: 14,
    color: '#233529',
  },
  checkAvailBtn: {
    paddingVertical: 5,
    paddingHorizontal: 10,
    backgroundColor: '#FAF7F0',
    borderRadius: 8,
    borderWidth: 1,
    borderColor: '#D5CDBC',
  },
  checkAvailBtnText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
  },
  availResultRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  availResultText: {
    fontSize: 11,
    fontWeight: '600',
  },
  usernameErrorText: {
    fontSize: 11,
    color: '#DC2626',
    fontWeight: '600',
  },
  usernameActionRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 8,
    marginTop: 4,
  },
  cancelUsernameBtn: {
    paddingVertical: 6,
    paddingHorizontal: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    backgroundColor: '#FFFFFF',
  },
  cancelUsernameBtnText: {
    fontSize: 12,
    fontWeight: '600',
    color: '#5E7A64',
  },
  saveUsernameBtn: {
    paddingVertical: 6,
    paddingHorizontal: 14,
    borderRadius: 10,
    backgroundColor: '#4A6B53',
  },
  saveUsernameBtnDisabled: {
    backgroundColor: '#A8BCAD',
  },
  saveUsernameBtnText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#FFFFFF',
  },
  groupBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: '#E8F5E9',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#C8E6C9',
    maxWidth: 160,
  },
  groupBadgeText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#2D5A27',
  },
  welcomeCard: {
    backgroundColor: '#FFFFFF',
    borderRadius: 20,
    padding: 20,
    borderWidth: 1,
    borderColor: '#E5DFD2',
    shadowColor: '#233529',
    shadowOffset: { width: 0, height: 3 },
    shadowOpacity: 0.06,
    shadowRadius: 10,
    elevation: 2,
  },
  welcomeHeroBadge: {
    alignSelf: 'center',
    marginBottom: 10,
  },
  welcomeTitle: {
    fontSize: 22,
    fontWeight: '800',
    color: '#1F2923',
    textAlign: 'center',
  },
  welcomeTagline: {
    fontSize: 14,
    fontWeight: '600',
    color: '#4A6B53',
    textAlign: 'center',
    marginTop: 4,
    marginBottom: 16,
  },
  welcomeSection: {
    marginBottom: 16,
  },
  welcomeSectionTitle: {
    fontSize: 14,
    fontWeight: '800',
    color: '#2D5A27',
    marginBottom: 8,
  },
  welcomeBody: {
    fontSize: 13,
    lineHeight: 20,
    color: '#3B4D40',
  },
  howItWorksItem: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 10,
    backgroundColor: '#FAF7F0',
    padding: 12,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#EAE3D5',
    marginBottom: 8,
  },
  howIconCircle: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
  },
  howTextWrap: {
    flex: 1,
  },
  howItemTitle: {
    fontSize: 13,
    fontWeight: '700',
    color: '#1F2923',
    marginBottom: 2,
  },
  howItemDesc: {
    fontSize: 12,
    lineHeight: 17,
    color: '#5E7A64',
  },
  welcomeTogetherBox: {
    backgroundColor: '#E8F5E9',
    borderRadius: 14,
    padding: 14,
    marginBottom: 16,
    borderWidth: 1,
    borderColor: '#C8E6C9',
  },
  welcomeTogetherTitle: {
    fontSize: 14,
    fontWeight: '800',
    color: '#2D5A27',
    marginBottom: 4,
  },
  welcomeTogetherDesc: {
    fontSize: 12,
    lineHeight: 18,
    color: '#3B5E42',
  },
  welcomeActionsGrid: {
    gap: 10,
  },
  welcomePrimaryBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: '#2D5A27',
    paddingVertical: 12,
    paddingHorizontal: 16,
    borderRadius: 12,
  },
  welcomePrimaryBtnText: {
    fontSize: 14,
    fontWeight: '700',
    color: '#FFFFFF',
  },
  welcomeSecondaryBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: '#FAF7F0',
    paddingVertical: 11,
    paddingHorizontal: 16,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#2D5A27',
  },
  welcomeSecondaryBtnText: {
    fontSize: 13,
    fontWeight: '700',
    color: '#2D5A27',
  },
  welcomeGhostBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    backgroundColor: '#FFFFFF',
  },
  welcomeGhostBtnText: {
    fontSize: 13,
    fontWeight: '600',
    color: '#4A6B53',
  },
});
