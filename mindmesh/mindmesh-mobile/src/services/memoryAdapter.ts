import { MemoryItem, MemoryType, MemoryV1, RawFeedItem } from '../types';
import { getApiUrl } from '../config/apiConfig';

export function resolveMediaUrl(urlOrPath?: string | null, storageKey?: string | null): string | undefined {
  const raw = urlOrPath || (storageKey ? `/api/v1/media/${storageKey}` : undefined);
  if (!raw) return undefined;
  if (
    raw.startsWith('http://') ||
    raw.startsWith('https://') ||
    raw.startsWith('data:') ||
    raw.startsWith('blob:') ||
    raw.startsWith('file:') ||
    raw.startsWith('content:')
  ) {
    return raw;
  }
  return getApiUrl(raw);
}

export function convertMemoryV1ToMemoryItem(
  memoryV1: MemoryV1,
  mediaUri?: string
): MemoryItem {
  const typeMap: Record<string, MemoryType> = {
    text: 'note',
    image: 'photo',
    audio: 'voice',
  };

  const type: MemoryType = typeMap[memoryV1.system.media_type] || 'note';

  let dateStr = 'Just now';
  try {
    const d = new Date(memoryV1.system.created_at);
    if (!isNaN(d.getTime())) {
      dateStr = d.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    }
  } catch {
    dateStr = 'Today';
  }

  const entities: { name: string; type: 'person' | 'place' | 'concept' | 'date' | 'amount' }[] = [];

  memoryV1.entities?.people?.forEach((p) => {
    entities.push({ name: p, type: 'person' });
  });

  const places = [
    ...(memoryV1.entities?.places || []),
    ...(memoryV1.entities?.locations || []),
  ];
  Array.from(new Set(places)).forEach((loc) => {
    entities.push({ name: loc, type: 'place' });
  });

  memoryV1.entities?.events?.forEach((e) => {
    entities.push({ name: e, type: 'concept' });
  });

  memoryV1.entities?.organizations?.forEach((org) => {
    entities.push({ name: org, type: 'concept' });
  });

  memoryV1.temporal?.mentioned_dates?.forEach((date) => {
    entities.push({ name: date, type: 'date' });
  });

  const tags = Array.from(
    new Set([
      ...(memoryV1.semantics?.topics || []),
      ...(memoryV1.semantics?.activities || []),
      ...(memoryV1.semantics?.mood || []),
    ])
  );

  const sysAny = memoryV1.system as any;
  const location =
    memoryV1.location ||
    sysAny?.location ||
    (places.length > 0 ? places.join(', ') : undefined);

  const resolvedMediaUri =
    mediaUri ||
    resolveMediaUrl(memoryV1.media?.url, memoryV1.media?.storage_key || sysAny?.media_reference || memoryV1.media?.relative_path);

  const title = memoryV1.content?.summary
    ? memoryV1.content.summary.length > 55
      ? memoryV1.content.summary.slice(0, 52) + '...'
      : memoryV1.content.summary
    : memoryV1.content?.description
    ? memoryV1.content.description.slice(0, 48) + '...'
    : 'MindMesh Memory';

  const sentimentMap: Record<string, 'positive' | 'neutral' | 'reflective' | 'excited'> = {
    positive: 'positive',
    neutral: 'neutral',
    negative: 'reflective',
    mixed: 'reflective',
    unknown: 'neutral',
  };

  return {
    id: memoryV1.memory_id,
    title,
    type,
    timestamp: 'Just now',
    dateStr,
    location,
    locationName: location || null,
    latitude: memoryV1.latitude ?? sysAny?.latitude ?? null,
    longitude: memoryV1.longitude ?? sysAny?.longitude ?? null,
    snippet: memoryV1.content?.summary || memoryV1.content?.description || memoryV1.content?.clean_text || '',
    fullContent: memoryV1.content?.description || memoryV1.content?.clean_text || '',
    transcript: memoryV1.system.media_type === 'audio' ? memoryV1.content?.raw_text || memoryV1.content?.clean_text || undefined : undefined,
    imageUri: memoryV1.system.media_type === 'image' ? resolvedMediaUri : undefined,
    audioUri: memoryV1.system.media_type === 'audio' ? resolvedMediaUri : undefined,
    mediaUrl: resolvedMediaUri,
    tags: tags.length > 0 ? tags : ['Memory', memoryV1.system.media_type],
    sentiment: sentimentMap[memoryV1.semantics?.sentiment] || 'neutral',
    privacy: memoryV1.system.privacy === 'ONLY_ME' ? 'private' : memoryV1.system.privacy === 'GROUP' ? 'group' : 'encrypted',
    groupId: memoryV1.system.group_id || undefined,
    group_id: memoryV1.system.group_id || undefined,
    groupName: memoryV1.system.group_id || undefined,
    created_at: memoryV1.system.created_at,
    entities,
    rawMemoryV1: memoryV1,
    ownerId: memoryV1.system?.owner_id || (memoryV1 as any).owner_id,
    isOwner: (memoryV1 as any).is_owner,
    contributorHandle: (memoryV1 as any).contributor_handle || null,
    contributorEmail: (memoryV1 as any).contributor_email || (sysAny?.owner_email?.includes('@') ? sysAny.owner_email : null),
    contributor:
      (memoryV1 as any).contributor ||
      ((memoryV1 as any).contributor_handle
        ? `Contributed by @${(memoryV1 as any).contributor_handle}`
        : (memoryV1 as any).contributor_email
        ? `Contributed by: ${(memoryV1 as any).contributor_email}`
        : 'Contributor unavailable'),
  };
}

export function convertSearchResultToMemoryItem(
  resultItem: {
    memory_id?: string;
    score?: number;
    memory?: MemoryV1;
    media?: any;
    matched_by?: string[] | null;
    location?: string | null;
    latitude?: number | null;
    longitude?: number | null;
    distance_meters?: number | null;
    location_match_type?: string | null;
    search_radius_km?: number | null;
    summary?: string | null;
    contributor?: string | null;
    contributor_email?: string | null;
    contributor_handle?: string | null;
    group_id?: string | null;
    group_name?: string | null;
    created_at?: string | null;
  }
): MemoryItem {
  let baseItem: MemoryItem;

  if (resultItem.memory) {
    const mediaObj = (resultItem.memory as any).media || resultItem.media;
    const storageKey =
      mediaObj?.storage_key ||
      (resultItem.memory.system as any)?.media_reference ||
      mediaObj?.relative_path;
    const mediaUri = resolveMediaUrl(resultItem.media?.url || mediaObj?.url, storageKey);
    baseItem = convertMemoryV1ToMemoryItem(resultItem.memory, mediaUri);
  } else {
    baseItem = {
      id: resultItem.memory_id || 'mem-unknown',
      title: resultItem.summary
        ? (resultItem.summary.length > 55 ? resultItem.summary.slice(0, 52) + '...' : resultItem.summary)
        : 'Search Result',
      type: 'note',
      timestamp: 'Just now',
      dateStr: 'Retrieved',
      snippet: resultItem.summary || '',
      fullContent: '',
      tags: ['Retrieved'],
      sentiment: 'neutral',
      privacy: 'private',
      entities: [],
    };
  }

  let dateStr = baseItem.dateStr;
  if (resultItem.created_at) {
    try {
      const d = new Date(resultItem.created_at);
      if (!isNaN(d.getTime())) {
        dateStr = d.toLocaleDateString('en-US', {
          month: 'short',
          day: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
        });
      }
    } catch {}
  }

  return {
    ...baseItem,
    dateStr,
    location: resultItem.location ?? baseItem.location,
    locationName: resultItem.location ?? baseItem.locationName,
    latitude: resultItem.latitude ?? baseItem.latitude,
    longitude: resultItem.longitude ?? baseItem.longitude,
    distanceMeters: resultItem.distance_meters ?? baseItem.distanceMeters,
    matchedBy: resultItem.matched_by ?? baseItem.matchedBy,
    locationMatchType: (resultItem.location_match_type as any) ?? baseItem.locationMatchType,
    searchRadiusKm: resultItem.search_radius_km ?? baseItem.searchRadiusKm,
    contributorEmail: resultItem.contributor_email ?? baseItem.contributorEmail,
    contributorHandle: resultItem.contributor_handle ?? baseItem.contributorHandle,
    contributor: resultItem.contributor ?? baseItem.contributor,
    groupId: resultItem.group_id ?? baseItem.groupId,
    group_id: resultItem.group_id ?? baseItem.group_id,
    groupName: resultItem.group_name ?? baseItem.groupName,
  };
}

export function convertRawFeedItemToMemoryItem(item: RawFeedItem): MemoryItem {
  const st = item.structured_payload || {};
  const mediaMeta = (item.memory as any)?.media || (st as any)?.media;
  const storageKey =
    item.storage_key ||
    mediaMeta?.storage_key ||
    st.storage_key ||
    st.relative_path;
  const mediaUri = resolveMediaUrl(item.media_url || mediaMeta?.url, storageKey);

  const handleVal = item.contributor_handle;
  const emailVal = item.contributor_email || (item.contributor && item.contributor.includes('@') ? item.contributor : null);
  const contributorText =
    item.contributor ||
    (handleVal
      ? `Contributed by @${handleVal}`
      : emailVal
      ? `Contributed by: ${emailVal}`
      : 'Contributor unavailable');

  if (item.memory && item.memory.memory_id) {
    const base = convertMemoryV1ToMemoryItem(item.memory, mediaUri);
    const resolvedLocation =
      item.location || base.location || (st.location_name as string | undefined) || undefined;
    return {
      ...base,
      id: item.memory_id || item.memory.memory_id || item.id,
      location: resolvedLocation,
      locationName: resolvedLocation || null,
      latitude: item.latitude ?? base.latitude ?? (st.latitude as number | null) ?? null,
      longitude: item.longitude ?? base.longitude ?? (st.longitude as number | null) ?? null,
      groupName: item.group_name || base.groupName,
      groupId: item.group_id || base.groupId,
      group_id: item.group_id || base.group_id,
      ownerId: item.owner_id ?? base.ownerId,
      isOwner: item.is_owner ?? base.isOwner,
      contributorHandle: handleVal ?? base.contributorHandle,
      contributorEmail: emailVal ?? base.contributorEmail,
      contributor: contributorText,
    };
  }

  const typeMap: Record<string, MemoryType> = {
    text: 'note',
    image: 'photo',
    audio: 'voice',
  };

  const safeMediaType = String(item.media_type || 'note').toLowerCase();
  const type: MemoryType = typeMap[safeMediaType] || 'note';

  let dateStr = 'Just now';
  try {
    const d = new Date(item.received_at);
    if (!isNaN(d.getTime())) {
      dateStr = d.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    }
  } catch {
    dateStr = 'Today';
  }

  let title = 'Raw Memory';
  let snippet = item.raw_payload;

  if (safeMediaType === 'text') {
    title = item.raw_payload && item.raw_payload.length > 55 ? item.raw_payload.slice(0, 52) + '...' : item.raw_payload || 'Text Memory';
    snippet = item.raw_payload || '';
  } else if (safeMediaType === 'image') {
    const context = item.user_context || st.user_context;
    title = context ? (context.length > 55 ? context.slice(0, 52) + '...' : context) : item.original_filename || st.original_filename || 'Photo Memory';
    snippet = context || item.raw_payload || 'Photo memory';
  } else if (safeMediaType === 'audio') {
    const context = item.user_context || st.user_context;
    title = context ? (context.length > 55 ? context.slice(0, 52) + '...' : context) : item.original_filename || st.original_filename || 'Voice Memo';
    snippet = context || item.raw_payload || 'Voice memo';
  }

  return {
    id: item.memory_id || item.id,
    title,
    type,
    timestamp: 'Just now',
    dateStr,
    location: item.location || (st.location_name as string | undefined) || undefined,
    locationName: item.location || (st.location_name as string | null) || null,
    latitude: item.latitude ?? (st.latitude as number | null) ?? null,
    longitude: item.longitude ?? (st.longitude as number | null) ?? null,
    snippet,
    fullContent: item.raw_payload,
    transcript: safeMediaType === 'audio' ? (item.raw_payload || undefined) : undefined,
    imageUri: safeMediaType === 'image' ? mediaUri : undefined,
    audioUri: safeMediaType === 'audio' ? mediaUri : undefined,
    mediaUrl: mediaUri,
    tags: [safeMediaType.toUpperCase(), item.status || 'received'],
    sentiment: 'neutral',
    privacy: item.privacy === 'GROUP' ? 'group' : 'private',
    groupName: item.group_name || item.group_id || undefined,
    groupId: item.group_id || undefined,
    group_id: item.group_id || undefined,
    created_at: item.created_at || item.received_at,
    entities: [],
    ownerId: item.owner_id || null,
    isOwner: item.is_owner,
    contributorHandle: handleVal || null,
    contributorEmail: emailVal,
    contributor: contributorText,
  };
}
