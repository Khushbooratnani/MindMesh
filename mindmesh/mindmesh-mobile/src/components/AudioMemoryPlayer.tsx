import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  LayoutChangeEvent,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { createAudioPlayer, AudioPlayer } from 'expo-audio';
import { fetchAuthenticatedBlobUrl, normalizeMediaUri } from './AuthenticatedMediaImage';

interface AudioMemoryPlayerProps {
  uri?: string | null;
  title?: string;
  compact?: boolean;
}

function formatDuration(secs: number): string {
  if (!isFinite(secs) || secs < 0) return '00:00';
  const total = Math.floor(secs);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins.toString().padStart(2, '0')}:${rem.toString().padStart(2, '0')}`;
}

export const AudioMemoryPlayer: React.FC<AudioMemoryPlayerProps> = ({
  uri,
  title = 'Voice Memo',
  compact = false,
}) => {
  const resolvedUri = normalizeMediaUri(uri);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [hasEnded, setHasEnded] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [trackWidth, setTrackWidth] = useState(0);

  const webAudioRef = useRef<HTMLAudioElement | null>(null);
  const nativePlayerRef = useRef<AudioPlayer | null>(null);
  const pollTimerRef = useRef<any>(null);
  const objectUrlRef = useRef<string | null>(null);
  const authFallbackTriedRef = useRef<boolean>(false);
  const mountedRef = useRef<boolean>(true);

  const cleanupPlayers = () => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (webAudioRef.current) {
      try {
        webAudioRef.current.pause();
        webAudioRef.current.src = '';
      } catch {}
      webAudioRef.current = null;
    }
    if (nativePlayerRef.current) {
      try {
        nativePlayerRef.current.pause();
        nativePlayerRef.current.remove();
      } catch {}
      nativePlayerRef.current = null;
    }
    if (objectUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined') {
      try {
        URL.revokeObjectURL(objectUrlRef.current);
      } catch {}
      objectUrlRef.current = null;
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      cleanupPlayers();
    };
  }, []);

  useEffect(() => {
    cleanupPlayers();
    authFallbackTriedRef.current = false;
    setIsPlaying(false);
    setIsLoading(false);
    setHasEnded(false);
    setErrorMsg(null);
    setCurrentTime(0);
    setDuration(0);

    if (!resolvedUri) return;

    // Preload metadata on Web so total duration displays cleanly before pressing play
    if (Platform.OS === 'web' && typeof Audio !== 'undefined') {
      const audio = new Audio();
      audio.preload = 'metadata';
      audio.src = resolvedUri;
      webAudioRef.current = audio;

      const onLoadedMeta = () => {
        if (mountedRef.current && isFinite(audio.duration) && audio.duration > 0) {
          setDuration(audio.duration);
        }
      };
      const onTimeUpdate = () => {
        if (!mountedRef.current) return;
        setCurrentTime(audio.currentTime || 0);
        if (isFinite(audio.duration) && audio.duration > 0) {
          setDuration(audio.duration);
        }
      };
      const onPlay = () => {
        if (mountedRef.current) {
          setIsPlaying(true);
          setIsLoading(false);
          setHasEnded(false);
          setErrorMsg(null);
        }
      };
      const onPause = () => {
        if (mountedRef.current) setIsPlaying(false);
      };
      const onEnded = () => {
        if (mountedRef.current) {
          setIsPlaying(false);
          setHasEnded(true);
          setCurrentTime(audio.duration || currentTime);
        }
      };
      const onError = async () => {
        if (!authFallbackTriedRef.current && (resolvedUri.startsWith('http://') || resolvedUri.startsWith('https://'))) {
          authFallbackTriedRef.current = true;
          try {
            const fetched = await fetchAuthenticatedBlobUrl(resolvedUri);
            if (!mountedRef.current) {
              if (fetched.isObjectUrl) URL.revokeObjectURL(fetched.uri);
              return;
            }
            if (fetched.isObjectUrl) objectUrlRef.current = fetched.uri;
            audio.src = fetched.uri;
            audio.load();
            return;
          } catch {
            // fall through
          }
        }
        if (mountedRef.current) {
          setIsLoading(false);
          setIsPlaying(false);
          setErrorMsg('Unable to load audio stream');
        }
      };

      audio.addEventListener('loadedmetadata', onLoadedMeta);
      audio.addEventListener('durationchange', onLoadedMeta);
      audio.addEventListener('timeupdate', onTimeUpdate);
      audio.addEventListener('play', onPlay);
      audio.addEventListener('pause', onPause);
      audio.addEventListener('ended', onEnded);
      audio.addEventListener('error', onError);

      return () => {
        audio.removeEventListener('loadedmetadata', onLoadedMeta);
        audio.removeEventListener('durationchange', onLoadedMeta);
        audio.removeEventListener('timeupdate', onTimeUpdate);
        audio.removeEventListener('play', onPlay);
        audio.removeEventListener('pause', onPause);
        audio.removeEventListener('ended', onEnded);
        audio.removeEventListener('error', onError);
        cleanupPlayers();
      };
    }
  }, [resolvedUri]);

  const stopEvent = (e: any) => {
    if (e && typeof e.stopPropagation === 'function') {
      e.stopPropagation();
    }
  };

  const ensureNativePlayer = (): AudioPlayer | null => {
    if (!resolvedUri) return null;
    if (nativePlayerRef.current) return nativePlayerRef.current;

    const player = createAudioPlayer(resolvedUri);
    nativePlayerRef.current = player;
    player.addListener('playbackStatusUpdate', (status: any) => {
      if (!mountedRef.current) return;
      if (typeof status?.currentTime === 'number') setCurrentTime(status.currentTime);
      if (typeof status?.duration === 'number' && status.duration > 0) setDuration(status.duration);
      if (status?.didJustFinish) {
        setIsPlaying(false);
        setHasEnded(true);
      }
    });
    pollTimerRef.current = setInterval(() => {
      if (!mountedRef.current || !nativePlayerRef.current) return;
      const p: any = nativePlayerRef.current;
      if (typeof p.currentTime === 'number') setCurrentTime(p.currentTime);
      if (typeof p.duration === 'number' && p.duration > 0) setDuration(p.duration);
    }, 250);
    return player;
  };

  const handlePlayPause = async (e?: any) => {
    stopEvent(e);
    if (!resolvedUri) return;
    setErrorMsg(null);

    if (Platform.OS === 'web') {
      const audio = webAudioRef.current;
      if (!audio) return;
      if (isPlaying) {
        audio.pause();
      } else {
        setIsLoading(true);
        try {
          if (hasEnded) {
            audio.currentTime = 0;
            setHasEnded(false);
          }
          await audio.play();
        } catch (err: any) {
          setIsLoading(false);
          setErrorMsg(err?.message || 'Audio playback failed');
        }
      }
      return;
    }

    try {
      const player = ensureNativePlayer();
      if (!player) return;
      if (isPlaying) {
        player.pause();
        setIsPlaying(false);
      } else {
        if (hasEnded) {
          await player.seekTo(0);
          setHasEnded(false);
        }
        player.play();
        setIsPlaying(true);
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Audio playback failed');
    }
  };

  const handleReplay = async (e?: any) => {
    stopEvent(e);
    if (!resolvedUri) return;
    setHasEnded(false);
    setCurrentTime(0);

    if (Platform.OS === 'web' && webAudioRef.current) {
      webAudioRef.current.currentTime = 0;
      try {
        await webAudioRef.current.play();
      } catch (err: any) {
        setErrorMsg(err?.message || 'Replay failed');
      }
      return;
    }

    try {
      const player = ensureNativePlayer();
      if (!player) return;
      await player.seekTo(0);
      player.play();
      setIsPlaying(true);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Replay failed');
    }
  };

  const handleSeekPress = async (e: any) => {
    stopEvent(e);
    if (!resolvedUri || trackWidth <= 0 || duration <= 0) return;

    const locX = e?.nativeEvent?.locationX ?? 0;
    const ratio = Math.max(0, Math.min(1, locX / trackWidth));
    const targetSec = ratio * duration;

    setCurrentTime(targetSec);
    setHasEnded(false);

    if (Platform.OS === 'web' && webAudioRef.current) {
      webAudioRef.current.currentTime = targetSec;
      return;
    }

    try {
      const player = ensureNativePlayer();
      if (player) {
        await player.seekTo(targetSec);
      }
    } catch {}
  };

  const progressPct = duration > 0 ? Math.min(100, Math.max(0, (currentTime / duration) * 100)) : 0;

  return (
    <Pressable onPress={stopEvent} style={[styles.container, compact && styles.containerCompact]}>
      <TouchableOpacity
        style={[styles.playButton, compact && styles.playButtonCompact]}
        onPress={handlePlayPause}
        disabled={!resolvedUri || isLoading}
        activeOpacity={0.8}
        accessibilityLabel={isPlaying ? 'Pause audio' : 'Play audio'}
      >
        {isLoading ? (
          <ActivityIndicator size="small" color="#FFFFFF" />
        ) : (
          <Ionicons
            name={isPlaying ? 'pause' : hasEnded ? 'refresh' : 'play'}
            size={compact ? 17 : 20}
            color="#FFFFFF"
          />
        )}
      </TouchableOpacity>

      <View style={styles.trackColumn}>
        <View style={styles.topRow}>
          <Text style={styles.titleText} numberOfLines={1}>
            {title || 'Voice Memo'}
          </Text>
          <Text style={styles.timeText}>
            {formatDuration(currentTime)} / {duration > 0 ? formatDuration(duration) : '--:--'}
          </Text>
        </View>

        <Pressable
          onPress={handleSeekPress}
          onLayout={(ev: LayoutChangeEvent) => setTrackWidth(ev.nativeEvent.layout.width)}
          style={styles.seekBarHitbox}
          accessibilityLabel="Seek audio position"
        >
          <View style={styles.seekTrack}>
            <View style={[styles.seekFill, { width: `${progressPct}%` }]} />
            {duration > 0 && (
              <View style={[styles.seekThumb, { left: `${progressPct}%` }]} />
            )}
          </View>
        </Pressable>

        {errorMsg ? <Text style={styles.errorText}>{errorMsg}</Text> : null}
      </View>

      <TouchableOpacity
        style={styles.replayBtn}
        onPress={handleReplay}
        disabled={!resolvedUri}
        activeOpacity={0.75}
        accessibilityLabel="Replay audio from start"
      >
        <Ionicons name="play-skip-back" size={15} color="#4A6B53" />
      </TouchableOpacity>
    </Pressable>
  );
};

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    padding: 12,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#D5CDBC',
    gap: 10,
    marginBottom: 8,
  },
  containerCompact: {
    backgroundColor: '#FAF7F0',
    padding: 10,
    borderRadius: 12,
    borderColor: '#E5DFD5',
  },
  playButton: {
    width: 40,
    height: 40,
    borderRadius: 12,
    backgroundColor: '#4A6B53',
    alignItems: 'center',
    justifyContent: 'center',
  },
  playButtonCompact: {
    width: 34,
    height: 34,
    borderRadius: 10,
  },
  trackColumn: {
    flex: 1,
    gap: 5,
  },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  titleText: {
    flex: 1,
    fontSize: 12,
    fontWeight: '700',
    color: '#1F2923',
  },
  timeText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#4A6B53',
    fontVariant: ['tabular-nums'],
  },
  seekBarHitbox: {
    paddingVertical: 6,
    justifyContent: 'center',
  },
  seekTrack: {
    height: 6,
    borderRadius: 3,
    backgroundColor: '#E5DFD5',
    position: 'relative',
    justifyContent: 'center',
  },
  seekFill: {
    height: 6,
    borderRadius: 3,
    backgroundColor: '#4A6B53',
  },
  seekThumb: {
    position: 'absolute',
    width: 12,
    height: 12,
    borderRadius: 6,
    backgroundColor: '#2D5A3D',
    marginLeft: -6,
    borderWidth: 1.5,
    borderColor: '#FFFFFF',
  },
  replayBtn: {
    width: 30,
    height: 30,
    borderRadius: 9,
    backgroundColor: '#EAF2EC',
    alignItems: 'center',
    justifyContent: 'center',
  },
  errorText: {
    fontSize: 10,
    color: '#DC2626',
    fontWeight: '600',
  },
});
