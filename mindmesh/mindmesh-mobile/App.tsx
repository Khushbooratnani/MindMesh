import React, { useState, useEffect, useCallback } from 'react';
import { StyleSheet, View, Text, ActivityIndicator, Linking, Alert } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import * as WebBrowser from 'expo-web-browser';
import { AuthProvider, useAuth } from './src/auth/AuthContext';

WebBrowser.maybeCompleteAuthSession();
import { MindMeshLogo } from './src/components/MindMeshLogo';
import { WelcomeScreen } from './src/screens/WelcomeScreen';
import { LoginScreen } from './src/screens/LoginScreen';
import { SignUpScreen } from './src/screens/SignUpScreen';
import { ForgotPasswordScreen } from './src/screens/ForgotPasswordScreen';
import { HomeScreen } from './src/screens/HomeScreen';
import { ComposerScreen } from './src/screens/ComposerScreen';
import { MemoryDetailScreen } from './src/screens/MemoryDetailScreen';
import { VaultScreen } from './src/screens/VaultScreen';
import { LockerScreen } from './src/screens/LockerScreen';
import { GroupsScreen } from './src/screens/GroupsScreen';
import { GroupDetailScreen } from './src/screens/GroupDetailScreen';
import { InboxScreen } from './src/screens/InboxScreen';
import { MemoryItem, ScreenId, Group } from './src/types';
import { getRawFeed, acceptInvitation } from './src/services/apiClient';
import { convertRawFeedItemToMemoryItem } from './src/services/memoryAdapter';

export type ComposerDestination = 'group' | 'locker';

export interface ComposerNavigationContext {
  destination?: ComposerDestination;
  groupId?: string | null;
  groupName?: string | null;
  origin?: 'bottom_dock' | 'home' | 'group_detail' | 'locker';
}

function MainApp() {
  const { isAuthenticated, isLoading } = useAuth();
  const [activeScreen, setActiveScreen] = useState<ScreenId>('login');
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [isLoadingFeed, setIsLoadingFeed] = useState<boolean>(false);
  const [selectedMemory, setSelectedMemory] = useState<MemoryItem | null>(null);
  const [pendingInviteToken, setPendingInviteToken] = useState<string | null>(null);

  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(null);
  const [selectedGroup, setSelectedGroup] = useState<Group | null>(null);
  const [composerContext, setComposerContext] = useState<ComposerNavigationContext | null>(null);

  const handleNavigate = (screen: ScreenId, params?: any) => {
    if (params?.groupId !== undefined) {
      setSelectedGroupId(params.groupId);
    }
    if (screen === 'composer') {
      setComposerContext({
        destination: params?.destination,
        groupId: params?.groupId || null,
        groupName: params?.groupName || null,
        origin: params?.origin,
      });
    } else {
      // Clear composer contextual routing when navigating to other screens
      // This guarantees stale group_id / destination is NEVER leaked into the next Composer session!
      if (screen === 'locker' || screen === 'home' || screen === 'vault' || screen === 'groups') {
        setComposerContext(null);
      }
    }
    setActiveScreen(screen);
  };

  // Deep linking listener for invitation links (e.g. mindmesh://invite/{token} or http://.../invite/{token})
  useEffect(() => {
    const handleDeepLink = async (event: { url: string }) => {
      try {
        const url = event.url;
        if (!url) return;
        const match = url.match(/invite\/([a-zA-Z0-9_\-]+)/);
        if (match && match[1]) {
          const token = match[1];
          if (!isAuthenticated) {
            setPendingInviteToken(token);
            setActiveScreen('signup');
            Alert.alert(
              'Group Invitation',
              'Please complete verified email signup to join the group!',
              [{ text: 'Create Account' }]
            );
            return;
          }

          Alert.alert(
            'Group Invitation',
            'You have received an invitation to join a group!',
            [
              { text: 'Cancel', style: 'cancel' },
              {
                text: 'Accept & Join',
                onPress: async () => {
                  try {
                    const member = await acceptInvitation(token);
                    Alert.alert('Welcome!', 'You have joined the group successfully.');
                    if (member?.group_id) {
                      setSelectedGroupId(member.group_id);
                      setActiveScreen('group_detail');
                    } else {
                      setActiveScreen('groups');
                    }
                  } catch (err: any) {
                    Alert.alert('Invitation Error', err?.message || 'Invalid or expired invitation token.');
                  }
                },
              },
            ]
          );
        }
      } catch (err) {
        console.warn('Error processing deep link:', err);
      }
    };

    Linking.getInitialURL().then((url) => {
      if (url) handleDeepLink({ url });
    });

    const subscription = Linking.addEventListener('url', handleDeepLink);
    return () => subscription.remove();
  }, []);

  // Synchronize initial screen with authentication status
  useEffect(() => {
    if (!isLoading) {
      if (isAuthenticated) {
        setActiveScreen((prev) =>
          prev === 'login' || prev === 'signup' || prev === 'forgot_password' || prev === 'welcome'
            ? 'home'
            : prev
        );
      } else {
        // Prevent account-switching cache leakage
        setMemories([]);
        setSelectedMemory(null);
        setSelectedGroupId(null);
        setSelectedGroup(null);
        setTotalCount(0);
        setActiveScreen((prev) =>
          prev === 'home' ||
          prev === 'composer' ||
          prev === 'memory_detail' ||
          prev === 'vault' ||
          prev === 'locker' ||
          prev === 'groups' ||
          prev === 'group_detail'
            ? 'login'
            : prev
        );
      }
    }
  }, [isAuthenticated, isLoading]);

  const [feedError, setFeedError] = useState<string | null>(null);

  const fetchFeed = useCallback(async () => {
    if (!isAuthenticated) return;
    setIsLoadingFeed(true);
    setFeedError(null);
    try {
      const feedData = await getRawFeed(150, 0);
      if (feedData && Array.isArray(feedData.items)) {
        // P0 PRIVACY ISOLATION: Main Feed renders ONLY authorized joined-group memories, NEVER Private Locker or Public
        const authorizedGroupItems = feedData.items.filter(
          (item: any) =>
            item.privacy !== 'PRIVATE_LOCKER' &&
            item.system?.privacy !== 'PRIVATE_LOCKER' &&
            item.privacy !== 'PUBLIC' &&
            item.system?.privacy !== 'PUBLIC'
        );
        const converted = authorizedGroupItems.map((item) =>
          convertRawFeedItemToMemoryItem(item)
        );
        setMemories(converted);
        setTotalCount(feedData.total_count ?? converted.length);
      }
    } catch (err: any) {
      console.warn('Could not fetch PostgreSQL raw_inputs feed:', err);
      setFeedError(err?.message || 'Unable to load your group feed.');
    } finally {
      setIsLoadingFeed(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    if (isAuthenticated) {
      fetchFeed();
    }
  }, [isAuthenticated, fetchFeed]);

  const handleSaveMemory = (newMemory: MemoryItem) => {
    // P0 PRIVACY ISOLATION: Never add Private Locker memories to Main Stream!
    const isPrivate =
      newMemory.privacy === 'encrypted' ||
      newMemory.isEncrypted === true ||
      newMemory.rawMemoryV1?.system?.privacy === 'PRIVATE_LOCKER';

    if (!isPrivate) {
      setMemories((prev) => {
        const filtered = prev.filter((m) => m.id !== newMemory.id);
        return [newMemory, ...filtered];
      });
      setTotalCount((prev) => prev + 1);
      // Sync authoritative feed metadata from PostgreSQL
      fetchFeed();
    }
    setSelectedMemory(newMemory);
  };

  const handleUpdateMemory = (updatedMemory: MemoryItem) => {
    setMemories((prev) =>
      prev.map((m) => (m.id === updatedMemory.id ? updatedMemory : m))
    );
    setSelectedMemory(updatedMemory);
    fetchFeed();
  };

  const handleDeleteMemory = (deletedMemoryId: string) => {
    setMemories((prev) =>
      prev.filter((m) => m.id !== deletedMemoryId && m.rawMemoryV1?.memory_id !== deletedMemoryId)
    );
    setTotalCount((prev) => Math.max(0, prev - 1));
    if (selectedMemory?.id === deletedMemoryId || selectedMemory?.rawMemoryV1?.memory_id === deletedMemoryId) {
      setSelectedMemory(null);
    }
  };

  // 1. Startup Splash / Session Restoration Loading State
  if (isLoading) {
    return (
      <SafeAreaView style={styles.splashContainer}>
        <StatusBar style="dark" />
        <View style={styles.splashContent}>
          <MindMeshLogo size="xl" withText={true} />
          <View style={styles.splashLoader}>
            <ActivityIndicator size="small" color="#4A6B53" />
            <Text style={styles.splashText}>Restoring sovereign vault session...</Text>
          </View>
        </View>
      </SafeAreaView>
    );
  }

  // 2. Unauthenticated Navigation Flow
  if (!isAuthenticated) {
    return (
      <View style={styles.container}>
        <StatusBar style="dark" />

        {activeScreen === 'welcome' && (
          <WelcomeScreen onNavigate={(screen) => setActiveScreen(screen)} />
        )}

        {(activeScreen === 'login' ||
          activeScreen === 'home' ||
          activeScreen === 'composer' ||
          activeScreen === 'memory_detail' ||
          activeScreen === 'vault' ||
          activeScreen === 'locker' ||
          activeScreen === 'groups' ||
          activeScreen === 'group_detail') && (
          <LoginScreen onNavigate={(screen) => setActiveScreen(screen)} />
        )}

        {activeScreen === 'signup' && (
          <SignUpScreen
            onNavigate={(screen) => setActiveScreen(screen)}
            inviteToken={pendingInviteToken || undefined}
          />
        )}

        {activeScreen === 'forgot_password' && (
          <ForgotPasswordScreen onNavigate={(screen) => setActiveScreen(screen)} />
        )}
      </View>
    );
  }

  // 3. Authenticated Navigation Flow
  return (
    <View style={styles.container}>
      <StatusBar style="dark" />

      {(activeScreen === 'home' ||
        activeScreen === 'welcome' ||
        activeScreen === 'login' ||
        activeScreen === 'signup' ||
        activeScreen === 'forgot_password') && (
        <HomeScreen
          memories={memories}
          totalCount={totalCount}
          isLoadingFeed={isLoadingFeed}
          feedError={feedError}
          onRefreshFeed={fetchFeed}
          onNavigate={handleNavigate}
          onSelectMemory={(mem) => setSelectedMemory(mem)}
        />
      )}

      {activeScreen === 'vault' && (
        <VaultScreen
          onNavigate={handleNavigate}
          onSelectMemory={(mem) => setSelectedMemory(mem)}
        />
      )}

      {activeScreen === 'composer' && (
        <ComposerScreen
          key={`${composerContext?.origin || 'dock'}_${composerContext?.destination || 'any'}_${composerContext?.groupId || 'nogroup'}`}
          onNavigate={handleNavigate}
          onSaveMemory={handleSaveMemory}
          initialGroupId={composerContext?.groupId || undefined}
          initialDestination={composerContext?.destination || undefined}
          origin={composerContext?.origin}
        />
      )}

      {activeScreen === 'memory_detail' && (
        <MemoryDetailScreen
          memory={selectedMemory || memories[0]}
          onNavigate={handleNavigate}
          onDeleteMemory={handleDeleteMemory}
          onUpdateMemory={handleUpdateMemory}
        />
      )}

      {activeScreen === 'locker' && (
        <LockerScreen
          onNavigate={handleNavigate}
        />
      )}

      {activeScreen === 'groups' && (
        <GroupsScreen
          onNavigate={handleNavigate}
          onSelectGroup={(grp) => {
            setSelectedGroup(grp);
            setSelectedGroupId(grp.id);
          }}
        />
      )}

      {activeScreen === 'group_detail' && (
        <GroupDetailScreen
          groupId={selectedGroupId || (selectedGroup ? selectedGroup.id : '')}
          onNavigate={handleNavigate}
          onSelectMemory={(mem) => {
            const normalized = (mem && !mem.type && (mem as any).media_type)
              ? convertRawFeedItemToMemoryItem(mem as any)
              : mem;
            setSelectedMemory(normalized);
            setActiveScreen('memory_detail');
          }}
        />
      )}

      {activeScreen === 'inbox' && (
        <InboxScreen onNavigate={handleNavigate} />
      )}
    </View>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <AuthProvider>
        <MainApp />
      </AuthProvider>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#FAF7F0',
  },
  splashContainer: {
    flex: 1,
    backgroundColor: '#FAF7F0',
    alignItems: 'center',
    justifyContent: 'center',
  },
  splashContent: {
    alignItems: 'center',
    gap: 32,
  },
  splashLoader: {
    alignItems: 'center',
    gap: 12,
  },
  splashText: {
    fontSize: 12,
    fontWeight: '600',
    color: '#5E7A64',
    letterSpacing: 0.2,
  },
});
