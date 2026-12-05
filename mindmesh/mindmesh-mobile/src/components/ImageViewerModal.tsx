import React, { useState, useEffect } from 'react';
import {
  Modal,
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  ActivityIndicator,
  ScrollView,
  Image,
  Dimensions,
  Platform,
  SafeAreaView,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { fetchAuthenticatedBlobUrl, normalizeMediaUri } from './AuthenticatedMediaImage';

interface ImageViewerModalProps {
  visible: boolean;
  imageUri: string | null;
  title?: string;
  onClose: () => void;
}

const { width: SCREEN_WIDTH, height: SCREEN_HEIGHT } = Dimensions.get('window');

export const ImageViewerModal: React.FC<ImageViewerModalProps> = ({
  visible,
  imageUri,
  title,
  onClose,
}) => {
  const initialUri = normalizeMediaUri(imageUri);
  const [displayUri, setDisplayUri] = useState<string | null>(initialUri);
  const [loading, setLoading] = useState(true);
  const [hasError, setHasError] = useState(false);
  const [zoomScale, setZoomScale] = useState(1.0);
  const authFallbackTriedRef = React.useRef(false);
  const objectUrlRef = React.useRef<string | null>(null);

  useEffect(() => {
    const next = normalizeMediaUri(imageUri);
    if (objectUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined') {
      try {
        URL.revokeObjectURL(objectUrlRef.current);
      } catch {}
      objectUrlRef.current = null;
    }
    authFallbackTriedRef.current = false;
    setDisplayUri(next);
    if (visible) {
      setLoading(true);
      setHasError(false);
      setZoomScale(1.0);
    }
    return () => {
      if (objectUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined') {
        try {
          URL.revokeObjectURL(objectUrlRef.current);
        } catch {}
        objectUrlRef.current = null;
      }
    };
  }, [visible, imageUri]);

  if (!visible || !displayUri) return null;

  const handleZoomIn = () => {
    setZoomScale((prev) => Math.min(prev + 0.5, 4.0));
  };

  const handleZoomOut = () => {
    setZoomScale((prev) => Math.max(prev - 0.5, 0.75));
  };

  const handleResetZoom = () => {
    setZoomScale(1.0);
  };

  const handleDoubleTap = () => {
    setZoomScale((prev) => (prev > 1.2 ? 1.0 : 2.5));
  };

  return (
    <Modal
      visible={visible}
      transparent={false}
      animationType="fade"
      onRequestClose={onClose}
      statusBarTranslucent
    >
      <SafeAreaView style={styles.container}>
        {/* Top Header Bar */}
        <View style={styles.header}>
          <TouchableOpacity
            style={styles.closeButton}
            onPress={onClose}
            hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}
            activeOpacity={0.8}
            accessibilityLabel="Close image viewer"
          >
            <Ionicons name="close" size={24} color="#FFFFFF" />
            <Text style={styles.closeButtonText}>Close</Text>
          </TouchableOpacity>

          {title ? (
            <Text style={styles.titleText} numberOfLines={1}>
              {title}
            </Text>
          ) : (
            <View style={{ flex: 1 }} />
          )}

          {/* Web Zoom Controls */}
          <View style={styles.zoomControls}>
            <TouchableOpacity
              style={styles.zoomControlBtn}
              onPress={handleZoomOut}
              hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
              accessibilityLabel="Zoom out"
            >
              <Ionicons name="remove" size={18} color="#FFFFFF" />
            </TouchableOpacity>
            <TouchableOpacity
              style={styles.zoomControlBadge}
              onPress={handleResetZoom}
              hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
              accessibilityLabel="Reset zoom"
            >
              <Text style={styles.zoomBadgeText}>{Math.round(zoomScale * 100)}%</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={styles.zoomControlBtn}
              onPress={handleZoomIn}
              hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
              accessibilityLabel="Zoom in"
            >
              <Ionicons name="add" size={18} color="#FFFFFF" />
            </TouchableOpacity>
          </View>
        </View>

        {/* Zoomable Image Container */}
        <ScrollView
          style={styles.scrollContainer}
          contentContainerStyle={styles.scrollContent}
          maximumZoomScale={4.0}
          minimumZoomScale={1.0}
          zoomScale={zoomScale}
          showsHorizontalScrollIndicator={false}
          showsVerticalScrollIndicator={false}
          centerContent
          bouncesZoom
        >
          {loading && !hasError && (
            <View style={styles.loaderContainer}>
              <ActivityIndicator size="large" color="#4A6B53" />
              <Text style={styles.loaderText}>Loading full image...</Text>
            </View>
          )}

          {hasError ? (
            <View style={styles.errorContainer}>
              <Ionicons name="image-outline" size={48} color="#888888" />
              <Text style={styles.errorText}>Unable to load image.</Text>
              <TouchableOpacity
                style={styles.retryBtn}
                onPress={() => {
                  authFallbackTriedRef.current = false;
                  setDisplayUri(normalizeMediaUri(imageUri));
                  setHasError(false);
                  setLoading(true);
                }}
              >
                <Text style={styles.retryBtnText}>Retry</Text>
              </TouchableOpacity>
            </View>
          ) : (
            <TouchableOpacity
              activeOpacity={0.95}
              onPress={handleDoubleTap}
              style={styles.imageTouchable}
            >
              <Image
                source={{ uri: displayUri }}
                style={[
                  styles.image,
                  Platform.OS === 'web' && zoomScale !== 1.0
                    ? { transform: [{ scale: zoomScale }] }
                    : null,
                ]}
                resizeMode="contain"
                onLoadStart={() => {
                  setLoading(true);
                  setHasError(false);
                }}
                onLoadEnd={() => setLoading(false)}
                onError={async () => {
                  if (
                    !authFallbackTriedRef.current &&
                    initialUri &&
                    (initialUri.startsWith('http://') || initialUri.startsWith('https://'))
                  ) {
                    authFallbackTriedRef.current = true;
                    try {
                      const fetched = await fetchAuthenticatedBlobUrl(initialUri);
                      if (fetched.isObjectUrl) objectUrlRef.current = fetched.uri;
                      setDisplayUri(fetched.uri);
                      setHasError(false);
                      return;
                    } catch {}
                  }
                  const sanitizedUri = imageUri?.startsWith('data:') ? 'data:[REDACTED_IMAGE_DATA]' : (imageUri ? imageUri.split('?')[0] : 'empty');
                  console.warn('[ImageViewerModal] Failed to load image URI:', sanitizedUri);
                  setLoading(false);
                  setHasError(true);
                }}
              />
            </TouchableOpacity>
          )}
        </ScrollView>

        {/* Footer Hint */}
        <View style={styles.footer}>
          <Text style={styles.hintText}>
            {Platform.OS === 'web'
              ? 'Use +/- buttons or double-click to zoom'
              : 'Pinch or double-tap to zoom'}
          </Text>
        </View>
      </SafeAreaView>
    </Modal>
  );
};

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#0A0E0B',
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: 'rgba(10, 14, 11, 0.95)',
    borderBottomWidth: 1,
    borderBottomColor: 'rgba(255, 255, 255, 0.08)',
    zIndex: 10,
  },
  closeButton: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 16,
    backgroundColor: 'rgba(255, 255, 255, 0.15)',
    gap: 4,
  },
  closeButtonText: {
    color: '#FFFFFF',
    fontSize: 13,
    fontWeight: '700',
  },
  titleText: {
    flex: 1,
    textAlign: 'center',
    color: '#F4F4F6',
    fontSize: 14,
    fontWeight: '600',
    marginHorizontal: 10,
  },
  zoomControls: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(255, 255, 255, 0.12)',
    borderRadius: 16,
    padding: 3,
    gap: 4,
  },
  zoomControlBtn: {
    width: 28,
    height: 28,
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255, 255, 255, 0.15)',
  },
  zoomControlBadge: {
    paddingHorizontal: 6,
  },
  zoomBadgeText: {
    color: '#E2E8F0',
    fontSize: 11,
    fontWeight: '700',
  },
  scrollContainer: {
    flex: 1,
  },
  scrollContent: {
    flexGrow: 1,
    justifyContent: 'center',
    alignItems: 'center',
    minHeight: SCREEN_HEIGHT - 120,
  },
  imageTouchable: {
    width: '100%',
    height: '100%',
    justifyContent: 'center',
    alignItems: 'center',
  },
  image: {
    width: SCREEN_WIDTH,
    height: SCREEN_HEIGHT - 140,
  },
  loaderContainer: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    justifyContent: 'center',
    alignItems: 'center',
    zIndex: 2,
  },
  loaderText: {
    color: '#A1A1AA',
    fontSize: 13,
    marginTop: 10,
  },
  errorContainer: {
    justifyContent: 'center',
    alignItems: 'center',
    padding: 24,
  },
  errorText: {
    color: '#A1A1AA',
    fontSize: 14,
    marginTop: 12,
  },
  retryBtn: {
    marginTop: 16,
    paddingHorizontal: 20,
    paddingVertical: 8,
    borderRadius: 8,
    backgroundColor: '#4A6B53',
  },
  retryBtnText: {
    color: '#FFFFFF',
    fontSize: 13,
    fontWeight: '600',
  },
  footer: {
    paddingVertical: 10,
    alignItems: 'center',
    backgroundColor: 'rgba(10, 14, 11, 0.95)',
    borderTopWidth: 1,
    borderTopColor: 'rgba(255, 255, 255, 0.08)',
  },
  hintText: {
    color: '#71717A',
    fontSize: 12,
  },
});
