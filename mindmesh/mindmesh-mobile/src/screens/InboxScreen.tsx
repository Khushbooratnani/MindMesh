import React, { useState, useEffect, useCallback } from 'react';
import {
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  FlatList,
  ActivityIndicator,
  Alert,
  RefreshControl,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { ScreenId, InboxInvitation } from '../types';
import {
  getInboxInvitations,
  acceptInboxInvitation,
  declineInboxInvitation,
} from '../services/apiClient';

interface InboxScreenProps {
  onNavigate: (id: ScreenId, params?: any) => void;
}

export const InboxScreen: React.FC<InboxScreenProps> = ({ onNavigate }) => {
  const [invitations, setInvitations] = useState<InboxInvitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [actionInProgress, setActionInProgress] = useState<string | null>(null);

  const loadInbox = useCallback(async () => {
    try {
      const items = await getInboxInvitations();
      setInvitations(items);
    } catch (err: any) {
      console.warn('[InboxScreen] Failed to load inbox invitations:', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadInbox();
  }, [loadInbox]);

  const onRefresh = () => {
    setRefreshing(true);
    loadInbox();
  };

  const handleAccept = async (inv: InboxInvitation) => {
    setActionInProgress(inv.id);
    try {
      await acceptInboxInvitation(inv.id);
      Alert.alert(
        'Invitation Accepted',
        `You have joined "${inv.group_name}"!`,
        [
          { text: 'Later', style: 'cancel' },
          {
            text: 'Open Group',
            onPress: () => onNavigate('group_detail', { groupId: inv.group_id }),
          },
        ]
      );
      await loadInbox();
    } catch (err: any) {
      Alert.alert('Accept Failed', err.message || 'Unable to accept invitation.');
    } finally {
      setActionInProgress(null);
    }
  };

  const handleDecline = async (inv: InboxInvitation) => {
    Alert.alert(
      'Decline Invitation',
      `Are you sure you want to decline the invitation to join "${inv.group_name}"?`,
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Decline',
          style: 'destructive',
          onPress: async () => {
            setActionInProgress(inv.id);
            try {
              await declineInboxInvitation(inv.id);
              await loadInbox();
            } catch (err: any) {
              Alert.alert('Decline Failed', err.message || 'Unable to decline invitation.');
            } finally {
              setActionInProgress(null);
            }
          },
        },
      ]
    );
  };

  const renderInvitationItem = ({ item }: { item: InboxInvitation }) => {
    const isActing = actionInProgress === item.id;
    const expiryFormatted = item.expires_at ? new Date(item.expires_at).toLocaleDateString() : '7 days';

    return (
      <View style={styles.card}>
        <View style={styles.cardHeader}>
          <View style={styles.groupAvatar}>
            <Ionicons name="people" size={20} color="#4A6B53" />
          </View>
          <View style={styles.headerTextContainer}>
            <Text style={styles.groupName}>{item.group_name}</Text>
            <Text style={styles.inviterText}>
              Invited by <Text style={styles.boldText}>@{item.inviter_username}</Text>
            </Text>
          </View>
          <View style={styles.roleBadge}>
            <Text style={styles.roleBadgeText}>{item.role.toUpperCase()}</Text>
          </View>
        </View>

        <View style={styles.detailsRow}>
          <Ionicons name="time-outline" size={14} color="#8A9E8F" />
          <Text style={styles.detailsText}>Expires {expiryFormatted}</Text>
        </View>

        {isActing ? (
          <View style={styles.actionLoadingRow}>
            <ActivityIndicator size="small" color="#4A6B53" />
            <Text style={styles.actionLoadingText}>Updating invitation...</Text>
          </View>
        ) : (
          <View style={styles.actionButtonsRow}>
            <TouchableOpacity
              style={[styles.btn, styles.declineBtn]}
              onPress={() => handleDecline(item)}
              activeOpacity={0.8}
            >
              <Text style={styles.declineBtnText}>Decline</Text>
            </TouchableOpacity>

            <TouchableOpacity
              style={[styles.btn, styles.acceptBtn]}
              onPress={() => handleAccept(item)}
              activeOpacity={0.85}
            >
              <Ionicons name="checkmark-circle-outline" size={16} color="#FFF" style={{ marginRight: 6 }} />
              <Text style={styles.acceptBtnText}>Accept Invitation</Text>
            </TouchableOpacity>
          </View>
        )}
      </View>
    );
  };

  return (
    <SafeAreaView style={styles.safeArea}>
      {/* Top Header */}
      <View style={styles.topBar}>
        <TouchableOpacity style={styles.backBtn} onPress={() => onNavigate('home')} activeOpacity={0.7}>
          <Ionicons name="chevron-back" size={24} color="#233529" />
        </TouchableOpacity>
        <Text style={styles.topBarTitle}>Inbox</Text>
        <View style={{ width: 40 }} />
      </View>

      {loading ? (
        <View style={styles.centerBox}>
          <ActivityIndicator size="large" color="#4A6B53" />
          <Text style={styles.loadingText}>Checking for invitations...</Text>
        </View>
      ) : (
        <FlatList
          data={invitations}
          keyExtractor={(item) => item.id}
          renderItem={renderInvitationItem}
          contentContainerStyle={styles.listContent}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} colors={['#4A6B53']} />}
          ListEmptyComponent={
            <View style={styles.emptyCard}>
              <View style={styles.emptyIconCircle}>
                <Ionicons name="mail-open-outline" size={36} color="#8A9E8F" />
              </View>
              <Text style={styles.emptyTitle}>Your Inbox is Clear</Text>
              <Text style={styles.emptySubtitle}>
                When someone invites you to join a collaborative Group, your invitation will appear here with instant Accept and Decline options.
              </Text>
            </View>
          }
        />
      )}
    </SafeAreaView>
  );
};

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#F5F7F5',
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: '#E2E8F0',
    backgroundColor: '#FFFFFF',
  },
  backBtn: {
    padding: 6,
    borderRadius: 8,
  },
  topBarTitle: {
    fontSize: 18,
    fontWeight: '800',
    color: '#233529',
  },
  centerBox: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
  },
  loadingText: {
    marginTop: 12,
    fontSize: 14,
    color: '#68806E',
  },
  listContent: {
    padding: 16,
    paddingBottom: 40,
  },
  card: {
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    padding: 16,
    marginBottom: 14,
    borderWidth: 1,
    borderColor: '#D4E0D7',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.04,
    shadowRadius: 6,
    elevation: 2,
  },
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    marginBottom: 10,
  },
  groupAvatar: {
    width: 44,
    height: 44,
    borderRadius: 12,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: 12,
  },
  headerTextContainer: {
    flex: 1,
  },
  groupName: {
    fontSize: 16,
    fontWeight: '700',
    color: '#233529',
  },
  inviterText: {
    fontSize: 12,
    color: '#68806E',
    marginTop: 2,
  },
  boldText: {
    fontWeight: '700',
    color: '#4A6B53',
  },
  roleBadge: {
    backgroundColor: '#F0FDF4',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: '#BBF7D0',
  },
  roleBadgeText: {
    fontSize: 10,
    fontWeight: '700',
    color: '#166534',
  },
  detailsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginBottom: 14,
    paddingLeft: 2,
  },
  detailsText: {
    fontSize: 12,
    color: '#8A9E8F',
  },
  actionButtonsRow: {
    flexDirection: 'row',
    gap: 10,
  },
  btn: {
    flex: 1,
    flexDirection: 'row',
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  declineBtn: {
    backgroundColor: '#FFF',
    borderWidth: 1,
    borderColor: '#E2E8F0',
  },
  declineBtnText: {
    fontSize: 14,
    fontWeight: '600',
    color: '#E53E3E',
  },
  acceptBtn: {
    backgroundColor: '#4A6B53',
  },
  acceptBtnText: {
    fontSize: 14,
    fontWeight: '700',
    color: '#FFFFFF',
  },
  actionLoadingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingVertical: 12,
  },
  actionLoadingText: {
    fontSize: 13,
    color: '#68806E',
  },
  emptyCard: {
    alignItems: 'center',
    paddingVertical: 60,
    paddingHorizontal: 24,
  },
  emptyIconCircle: {
    width: 72,
    height: 72,
    borderRadius: 36,
    backgroundColor: '#E8F5E9',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 16,
  },
  emptyTitle: {
    fontSize: 18,
    fontWeight: '800',
    color: '#233529',
    marginBottom: 8,
  },
  emptySubtitle: {
    fontSize: 13,
    color: '#68806E',
    textAlign: 'center',
    lineHeight: 19,
  },
});
