import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  ImageResizeMode,
  ImageStyle,
  Platform,
  StyleProp,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
  ViewStyle,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { getApiUrl } from '../config/apiConfig';
import { authStorage } from '../auth/authStorage';

interface AuthenticatedMediaImageProps {
  uri?: string | null;
  title?: string;
  onPress?: () => void;
  style?: StyleProp<ImageStyle>;
  containerStyle?: StyleProp<ViewStyle>;
  resizeMode?: ImageResizeMode;
  showZoomBadge?: boolean;
  zoomLabel?: string;
  minHeight?: number;
  maxHeight?: number;
  preserveAspectRatio?: boolean;
}

export function normalizeMediaUri(uri?: string | null): string | null {
  if (!uri) return null;
  const trimmed = uri.trim();
  if (!trimmed) return null;
  if (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('data:') ||
    trimmed.startsWith('blob:') ||
    trimmed.startsWith('file:') ||
    trimmed.startsWith('content:')
  ) {
    return trimmed;
  }
  return getApiUrl(trimmed);
}

export async function fetchAuthenticatedBlobUrl(url: string): Promise<{ uri: string; isObjectUrl: boolean }> {
  const headers: Record<string, string> = {};
  const session = await authStorage.getSession();
  if (session?.token) {
    headers['Authorization'] = `Bearer ${session.token}`;
  }
  const lockerToken = await authStorage.getLockerToken();
  if (lockerToken) {
    headers['X-Locker-Token'] = lockerToken;
  }

  const resp = await fetch(url, { headers });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  const blob = await resp.blob();

  if (Platform.OS === 'web' && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    return { uri: URL.createObjectURL(blob), isObjectUrl: true };
  }

  const dataUri = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      if (typeof reader.result === 'string') {
        resolve(reader.result);
      } else {
        reject(new Error('Failed to decode media blob'));
      }
    };
    reader.onerror = () => reject(new Error('FileReader error'));
    reader.readAsDataURL(blob);
  });
  return { uri: dataUri, isObjectUrl: false };
}

export const AuthenticatedMediaImage: React.FC<AuthenticatedMediaImageProps> = ({
  uri,
  title,
  onPress,
  style,
  containerStyle,
  resizeMode = 'contain',
  showZoomBadge = false,
  zoomLabel = 'Full View',
  minHeight = 160,
  maxHeight = 380,
  preserveAspectRatio = true,
}) => {
  const initialUri = normalizeMediaUri(uri);
  const [displayUri, setDisplayUri] = useState<string | null>(initialUri);
  const [aspectRatio, setAspectRatio] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(initialUri));
  const [hasError, setHasError] = useState<boolean>(false);
  const authFallbackTriedRef = useRef<boolean>(false);
  const objectUrlRef = useRef<string | null>(null);
  const mountedRef = useRef<boolean>(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (objectUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined') {
        try {
          URL.revokeObjectURL(objectUrlRef.current);
        } catch {}
        objectUrlRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const nextUri = normalizeMediaUri(uri);
    if (objectUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined') {
      try {
        URL.revokeObjectURL(objectUrlRef.current);
      } catch {}
      objectUrlRef.current = null;
    }
    authFallbackTriedRef.current = false;
    setDisplayUri(nextUri);
    setAspectRatio(null);
    setLoading(Boolean(nextUri));
    setHasError(false);
  }, [uri]);

  useEffect(() => {
    let active = true;
    if (!displayUri || !preserveAspectRatio) return;

    Image.getSize(
      displayUri,
      (width, height) => {
        if (active && width > 0 && height > 0) {
          const clamped = Math.max(0.65, Math.min(width / height, 2.2));
          setAspectRatio(clamped);
        }
      },
      () => {
        // Aspect ratio will also be updated via onLoad if available
      }
    );

    return () => {
      active = false;
    };
  }, [displayUri, preserveAspectRatio]);

  const handleImageError = async () => {
    if (
      !authFallbackTriedRef.current &&
      initialUri &&
      (initialUri.startsWith('http://') || initialUri.startsWith('https://'))
    ) {
      authFallbackTriedRef.current = true;
      try {
        const fetched = await fetchAuthenticatedBlobUrl(initialUri);
        if (!mountedRef.current) {
          if (fetched.isObjectUrl && Platform.OS === 'web') {
            URL.revokeObjectURL(fetched.uri);
          }
          return;
        }
        if (fetched.isObjectUrl) {
          objectUrlRef.current = fetched.uri;
        }
        setDisplayUri(fetched.uri);
        setHasError(false);
        return;
      } catch {
        // Fall through to error UI
      }
    }
    if (mountedRef.current) {
      setLoading(false);
      setHasError(true);
    }
  };

  if (!displayUri) {
    return null;
  }

  const ratioStyle: ViewStyle = preserveAspectRatio
    ? aspectRatio
      ? { aspectRatio, maxHeight }
      : { minHeight, maxHeight }
    : {};

  const content = (
    <View style={[styles.container, ratioStyle, containerStyle]}>
      {loading && !hasError && (
        <View style={styles.loadingOverlay}>
          <ActivityIndicator size="small" color="#4A6B53" />
        </View>
      )}

      {hasError ? (
        <View style={styles.errorBox}>
          <Ionicons name="image-outline" size={30} color="#8B9E90" />
          <Text style={styles.errorText}>Unable to load image preview</Text>
          <TouchableOpacity
            style={styles.retryBtn}
            onPress={() => {
              authFallbackTriedRef.current = false;
              setHasError(false);
              setLoading(true);
              setDisplayUri(normalizeMediaUri(uri));
            }}
          >
            <Text style={styles.retryText}>Retry</Text>
          </TouchableOpacity>
        </View>
      ) : (
        <Image
          source={{ uri: displayUri }}
          style={[styles.image, style]}
          resizeMode={resizeMode}
          onLoadStart={() => setLoading(true)}
          onLoad={(e) => {
            setLoading(false);
            setHasError(false);
            const src = (e?.nativeEvent as any)?.source;
            if (preserveAspectRatio && src?.width && src?.height) {
              const clamped = Math.max(0.65, Math.min(src.width / src.height, 2.2));
              setAspectRatio(clamped);
            }
          }}
          onLoadEnd={() => setLoading(false)}
          onError={handleImageError}
        />
      )}

      {showZoomBadge && !hasError && (
        <View style={styles.zoomBadge}>
          <Ionicons name="scan-outline" size={12} color="#FFFFFF" />
          <Text style={styles.zoomBadgeText}>{zoomLabel}</Text>
        </View>
      )}
    </View>
  );

  if (onPress) {
    return (
      <TouchableOpacity
        activeOpacity={0.9}
        onPress={(e) => {
          if (typeof (e as any)?.stopPropagation === 'function') {
            (e as any).stopPropagation();
          }
          onPress();
        }}
        accessibilityLabel={`View full image for ${title || 'memory'}`}
      >
        {content}
      </TouchableOpacity>
    );
  }

  return content;
};

const styles = StyleSheet.create({
  container: {
    width: '100%',
    borderRadius: 14,
    overflow: 'hidden',
    backgroundColor: '#1E2822',
    justifyContent: 'center',
    alignItems: 'center',
    position: 'relative',
  },
  image: {
    width: '100%',
    height: '100%',
    minHeight: 160,
  },
  loadingOverlay: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: '#F3EFE6',
    zIndex: 1,
  },
  errorBox: {
    width: '100%',
    minHeight: 150,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: '#F4F1EA',
    padding: 16,
    gap: 6,
  },
  errorText: {
    fontSize: 12,
    color: '#5E7A64',
    fontWeight: '600',
  },
  retryBtn: {
    marginTop: 4,
    paddingHorizontal: 12,
    paddingVertical: 5,
    borderRadius: 8,
    backgroundColor: '#4A6B53',
  },
  retryText: {
    fontSize: 11,
    color: '#FFFFFF',
    fontWeight: '700',
  },
  zoomBadge: {
    position: 'absolute',
    top: 8,
    right: 8,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: 'rgba(31, 41, 35, 0.72)',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 10,
    zIndex: 2,
  },
  zoomBadgeText: {
    color: '#FFFFFF',
    fontSize: 10,
    fontWeight: '700',
  },
});
