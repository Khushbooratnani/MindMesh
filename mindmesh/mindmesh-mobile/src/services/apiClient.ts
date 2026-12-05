import { Platform } from 'react-native';
import { getApiUrl } from '../config/apiConfig';
import { authStorage } from '../auth/authStorage';
import {
  MemoryV1,
  TextIngestionPayload,
  ImageIngestionPayload,
  AudioIngestionPayload,
  Group,
  GroupMember,
  GroupInvitation,
  CommentItem,
  MemorySharesResponse,
  UserSearchResult,
  GroupRole,
  InboxInvitation,
} from '../types';

async function getAuthHeaders(
  baseHeaders: Record<string, string> = {},
  includeLockerToken = false
): Promise<Record<string, string>> {
  const headers = { ...baseHeaders };
  const session = await authStorage.getSession();
  if (session?.token) {
    headers['Authorization'] = `Bearer ${session.token}`;
  }
  if (includeLockerToken) {
    const lockerToken = await authStorage.getLockerToken();
    if (lockerToken) {
      headers['X-Locker-Token'] = lockerToken;
    }
  }
  return headers;
}

import { toBackendPrivacy } from './privacyMapper';

async function fetchWithTimeout(
  url: string,
  options: RequestInit = {},
  timeoutMs = 20000
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new Error('Memory ingestion timed out')), Math.max(timeoutMs, 120000));
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      throw new Error('Server request timed out. Please try again.');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function parseError(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (data?.error?.message) {
      return data.error.message;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      const fieldErrors = data.detail.map((d: any) => {
        const field = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : '';
        const msg = d.msg || 'Invalid field';
        return field ? `${field}: ${msg}` : msg;
      });
      return `Validation Error: ${fieldErrors.join('; ')}`;
    }
    if (typeof data?.detail === 'string') {
      return data.detail;
    }
    if (data?.message) {
      return data.message;
    }
  } catch {
    // ignore json parsing errors
  }
  return `Server request failed (${response.status}: ${response.statusText})`;
}

async function appendFileToFormData(
  formData: FormData,
  fieldName: string,
  uri: string,
  filename: string,
  mimeType: string
): Promise<void> {
  if (Platform.OS === 'web') {
    try {
      const res = await fetch(uri);
      const blob = await res.blob();
      formData.append(fieldName, blob, filename);
      return;
    } catch {
      // Fallback if fetch blob fails on web
      formData.append(fieldName, { uri, name: filename, type: mimeType } as any, filename);
      return;
    }
  }

  // Native iOS / Android React Native standard FormData polyfill format
  let cleanUri = uri;
  if (Platform.OS === 'android' && !cleanUri.startsWith('file://') && !cleanUri.startsWith('content://')) {
    cleanUri = `file://${cleanUri}`;
  }

  formData.append(fieldName, {
    uri: cleanUri,
    name: filename,
    type: mimeType,
  } as any);
}

import { uploadFileMultipart } from './uploadAdapter';

export async function ingestTextMemory(payload: TextIngestionPayload, timeoutMs = 60000): Promise<MemoryV1> {
  const url = getApiUrl('/api/v1/memories/ingest');

  const body: any = {
    text: payload.text,
    media_type: 'text',
    privacy: toBackendPrivacy(payload.privacy),
    group_id: payload.group_id || null,
    allowed_users: [],
  };
  if (payload.is_anonymous) {
    body.is_anonymous = true;
  }
  if (payload.location_name && payload.location_name.trim()) {
    body.location_name = payload.location_name.trim();
  }
  if (payload.latitude != null) body.latitude = payload.latitude;
  if (payload.longitude != null) body.longitude = payload.longitude;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new Error('Memory ingestion timed out')), Math.max(timeoutMs, 120000));

  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: await getAuthHeaders({
        'Content-Type': 'application/json',
        Accept: 'application/json',
      }),
      body: JSON.stringify(body),
      signal: controller.signal,
    });

    if (!response.ok) {
      const errorMsg = await parseError(response);
      throw new Error(errorMsg);
    }

    return (await response.json()) as MemoryV1;
  } catch (err: any) {
    if (err.name === 'AbortError') {
      throw new Error('Memory ingestion timed out after 60s. Please check server connection.');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function ingestImageMemory(payload: ImageIngestionPayload): Promise<MemoryV1> {
  const url = getApiUrl('/api/v1/memories/ingest/image');
  const filename = payload.name || 'photo.jpg';
  const fileType = payload.type || 'image/jpeg';

  const parameters: Record<string, string> = {
    media_type: 'image',
    privacy: toBackendPrivacy(payload.privacy),
    allowed_users: '[]',
  };

  if (payload.context && payload.context.trim()) {
    parameters.context = payload.context.trim();
  }
  if (payload.group_id) {
    parameters.group_id = payload.group_id;
  }
  if (payload.is_anonymous) {
    parameters.is_anonymous = 'true';
  }
  if (payload.location_name && payload.location_name.trim()) {
    parameters.location_name = payload.location_name.trim();
  }
  if (payload.latitude != null) parameters.latitude = String(payload.latitude);
  if (payload.longitude != null) parameters.longitude = String(payload.longitude);

  return await uploadFileMultipart({
    url,
    uri: payload.uri,
    file: payload.file,
    filename,
    mimeType: fileType,
    parameters,
  });
}

export async function ingestAudioMemory(payload: AudioIngestionPayload): Promise<MemoryV1> {
  const url = getApiUrl('/api/v1/memories/ingest/audio');
  const filename = payload.name || 'recording.m4a';
  const fileType = payload.type || 'audio/m4a';

  const parameters: Record<string, string> = {
    media_type: 'audio',
    privacy: toBackendPrivacy(payload.privacy),
    allowed_users: '[]',
  };

  if (payload.context && payload.context.trim()) {
    parameters.context = payload.context.trim();
  }
  if (payload.group_id) {
    parameters.group_id = payload.group_id;
  }
  if (payload.is_anonymous) {
    parameters.is_anonymous = 'true';
  }
  if (payload.location_name && payload.location_name.trim()) {
    parameters.location_name = payload.location_name.trim();
  }
  if (payload.latitude != null) parameters.latitude = String(payload.latitude);
  if (payload.longitude != null) parameters.longitude = String(payload.longitude);

  return await uploadFileMultipart({
    url,
    uri: payload.uri,
    file: payload.file,
    filename,
    mimeType: fileType,
    parameters,
  });
}

export async function searchMemories(payload: {
  query: string;
  top_k?: number;
  content_weight?: number;
  context_weight?: number;
  generate_answer?: boolean;
  group_id?: string | null;
  // Phase 3: Location-aware search params
  location_query?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  radius_km?: number | null;
  mode?: 'hybrid' | 'nearby' | 'graph' | 'vector';
}): Promise<{
  query: string;
  answer?: string;
  grounded?: boolean;
  results: any[];
  total_results?: number;
  intent?: string | null;
  response_type?: string | null;
  sentiment?: string | null;
  needs_clarification?: boolean;
  clarification_question?: string | null;
  supporting_memory_ids?: string[];
}> {
  const url = getApiUrl('/api/v1/memories/search');

  const body: Record<string, any> = {
    query: payload.query.trim(),
    top_k: payload.top_k ?? 5,
    content_weight: payload.content_weight ?? 0.5,
    context_weight: payload.context_weight ?? 0.5,
    generate_answer: payload.generate_answer ?? true,
    mode: payload.mode ?? 'hybrid',
  };
  if (payload.group_id) body.group_id = payload.group_id;
  if (payload.location_query) body.location_query = payload.location_query;
  if (payload.latitude != null) body.latitude = payload.latitude;
  if (payload.longitude != null) body.longitude = payload.longitude;
  if (payload.radius_km != null) body.radius_km = payload.radius_km;

  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export interface ConversationThread {
  id: string;
  title: string;
  state: string;
  slots: Record<string, any>;
  clarification_count: number;
  created_at: string;
  updated_at: string;
  turns: Array<{
    id: string;
    role: string;
    content: string;
    turn_type: string;
    created_at: string;
    rewritten_query?: string | null;
    retrieved_memory_ids?: string[];
    search_metadata?: Record<string, any>;
  }>;
}

export interface ConversationMessageResult {
  thread_id: string;
  turn_type: 'clarification' | 'search_result' | 'chat';
  response_type?: 'conversational' | 'grounded' | 'insufficient_evidence' | 'clarification' | string | null;
  intent?: string | null;
  sentiment?: string | null;
  grounded?: boolean;
  needs_clarification?: boolean;
  assistant_message: string;
  active_slots: Record<string, any>;
  suggested_options: string[];
  rewritten_query?: string | null;
  results: any[];
  supporting_memory_ids?: string[];
}

export async function createConversationThread(
  title?: string,
  initial_message?: string,
): Promise<ConversationThread> {
  const url = getApiUrl('/api/v1/conversations');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      title: title || 'New Conversation',
      initial_message: initial_message || undefined,
    }),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function sendConversationMessage(
  threadId: string,
  message: string,
  params?: {
    latitude?: number | null;
    longitude?: number | null;
    group_id?: string | null;
    radius_km?: number | null;
    location_query?: string | null;
    mode?: string | null;
  },
): Promise<ConversationMessageResult> {
  const url = getApiUrl(`/api/v1/conversations/${encodeURIComponent(threadId)}/messages`);
  const body: Record<string, any> = { message: message.trim() };
  if (params?.latitude != null) body.latitude = params.latitude;
  if (params?.longitude != null) body.longitude = params.longitude;
  if (params?.group_id) body.group_id = params.group_id;
  if (params?.radius_km != null) body.radius_km = params.radius_km;
  if (params?.location_query) body.location_query = params.location_query;
  if (params?.mode) body.mode = params.mode;

  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function deleteConversationThread(threadId: string): Promise<void> {
  const url = getApiUrl(`/api/v1/conversations/${encodeURIComponent(threadId)}`);
  const response = await fetchWithTimeout(
    url,
    {
      method: 'DELETE',
      headers: await getAuthHeaders(),
    },
    10000
  );
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
}

export async function renameConversationThread(threadId: string, title: string): Promise<any> {
  const url = getApiUrl(`/api/v1/conversations/${encodeURIComponent(threadId)}`);
  const response = await fetchWithTimeout(
    url,
    {
      method: 'PATCH',
      headers: await getAuthHeaders({
        'Content-Type': 'application/json',
        Accept: 'application/json',
      }),
      body: JSON.stringify({ title: title.trim() }),
    },
    10000
  );
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getConversationThread(threadId: string): Promise<ConversationThread> {
  const url = getApiUrl(`/api/v1/conversations/${encodeURIComponent(threadId)}`);
  const response = await fetchWithTimeout(
    url,
    {
      method: 'GET',
      headers: await getAuthHeaders({
        Accept: 'application/json',
      }),
    },
    20000
  );

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function listConversationThreads(limit: number = 30, offset: number = 0): Promise<ConversationThread[]> {
  const url = getApiUrl(`/api/v1/conversations?limit=${limit}&offset=${offset}`);
  const response = await fetchWithTimeout(
    url,
    {
      method: 'GET',
      headers: await getAuthHeaders({
        Accept: 'application/json',
      }),
    },
    20000
  );

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function searchNearbyMemories(
  latitude: number,
  longitude: number,
  radiusKm: number = 10,
  limit: number = 20,
): Promise<{
  query: string;
  results: any[];
  total_results: number;
}> {
  const url = getApiUrl('/api/v1/memories/search/nearby');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ latitude, longitude, radius_km: radiusKm, limit }),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function getRawFeed(
  limit: number = 150,
  offset: number = 0,
  groupId?: string | null
): Promise<{
  total_count: number;
  items: any[];
}> {
  let endpoint = `/api/v1/memories/feed?limit=${limit}&offset=${offset}`;
  if (groupId) {
    endpoint += `&group_id=${encodeURIComponent(groupId)}`;
  }
  const url = getApiUrl(endpoint);

  const response = await fetchWithTimeout(
    url,
    {
      method: 'GET',
      headers: await getAuthHeaders({
        Accept: 'application/json',
      }),
    },
    20000
  );

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function getLockerMemories(
  limit: number = 100,
  offset: number = 0
): Promise<{
  total_count: number;
  items: any[];
}> {
  const url = getApiUrl(`/api/v1/locker/memories?limit=${limit}&offset=${offset}`);

  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders(
      {
        Accept: 'application/json',
      },
      true // includeLockerToken
    ),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function recoverLockerPassword(
  recoveryKey: string,
  newPassword: string
): Promise<{ message: string; new_recovery_key: string }> {
  const url = getApiUrl('/api/v1/locker/recover');

  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      recovery_key: recoveryKey,
      new_password: newPassword,
    }),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export async function changeLockerPassword(
  oldPassword: string,
  newPassword: string
): Promise<{ message: string }> {
  const url = getApiUrl('/api/v1/locker/change-password');

  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      old_password: oldPassword,
      new_password: newPassword,
    }),
  });

  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }

  return await response.json();
}

export interface SecurityQuestionConfig {
  question_id: string;
  question_text: string;
  answer: string;
}

export interface SecurityQuestionPublic {
  question_id: string;
  question_text: string;
}

export async function getLockerSecurityQuestions(): Promise<SecurityQuestionPublic[]> {
  const url = getApiUrl('/api/v1/locker/security-questions');
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  const data = await response.json();
  return data.questions || [];
}

export async function setupLockerSecurityQuestions(
  questions: SecurityQuestionConfig[],
  currentPassword?: string
): Promise<{ message: string }> {
  const url = getApiUrl('/api/v1/locker/security-questions');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      questions,
      current_password: currentPassword || null,
    }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function recoverLockerWithQuestions(
  answers: { question_id: string; answer: string }[],
  newPassword: string
): Promise<{ message: string }> {
  const url = getApiUrl('/api/v1/locker/recover-with-questions');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      answers,
      new_password: newPassword,
    }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// GROUPS & ACL API CLIENT METHODS
// -------------------------------------------------------------

export async function getGroups(): Promise<Group[]> {
  const url = getApiUrl('/api/v1/groups');
  const response = await fetchWithTimeout(
    url,
    {
      method: 'GET',
      headers: await getAuthHeaders({ Accept: 'application/json' }),
    },
    15000
  );
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function createGroup(name: string, description?: string): Promise<Group> {
  const url = getApiUrl('/api/v1/groups');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ name: name.trim(), description: description?.trim() || null }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getGroupDetails(groupId: string): Promise<Group> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function updateGroup(
  groupId: string,
  name?: string,
  description?: string,
  isArchived?: boolean
): Promise<Group> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}`);
  const body: Record<string, any> = {};
  if (name !== undefined) body.name = name;
  if (description !== undefined) body.description = description;
  if (isArchived !== undefined) body.is_archived = isArchived;

  const response = await fetch(url, {
    method: 'PATCH',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function deleteGroup(groupId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}`);
  const response = await fetch(url, {
    method: 'DELETE',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function transferGroupOwnership(groupId: string, newOwnerId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/transfer-ownership`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ new_owner_user_id: newOwnerId }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function leaveGroup(groupId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/leave`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getGroupMembers(groupId: string): Promise<GroupMember[]> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/members`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function updateMemberRole(
  groupId: string,
  userId: string,
  role: GroupRole
): Promise<GroupMember> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(userId)}`);
  const response = await fetch(url, {
    method: 'PATCH',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ role }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function removeMember(groupId: string, userId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(userId)}`);
  const response = await fetch(url, {
    method: 'DELETE',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getGroupInvitations(groupId: string): Promise<GroupInvitation[]> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/invitations`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function createInvitation(
  groupId: string,
  inviteeEmail: string,
  role: GroupRole
): Promise<GroupInvitation> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/invitations`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ invitee_email: inviteeEmail.trim(), role }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function acceptInvitation(token: string): Promise<GroupMember> {
  const url = getApiUrl('/api/v1/groups/invitations/accept');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ token: token.trim() }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function rejectInvitation(token: string): Promise<{ message: string }> {
  const url = getApiUrl('/api/v1/groups/invitations/reject');
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ token: token.trim() }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function revokeInvitation(invitationId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/groups/invitations/${encodeURIComponent(invitationId)}`);
  const response = await fetch(url, {
    method: 'DELETE',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function searchUsers(query: string): Promise<UserSearchResult[]> {
  const url = getApiUrl(`/api/v1/groups/users/search?q=${encodeURIComponent(query.trim())}`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// RESOURCE-LEVEL SHARING API CLIENT METHODS
// -------------------------------------------------------------

export async function getMemoryShares(memoryId: string): Promise<MemorySharesResponse> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}/shares`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function shareMemory(
  memoryId: string,
  groupIds?: string[],
  userShares?: { user_id: string; permissions?: string[] }[]
): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}/share`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      group_ids: groupIds || [],
      user_ids: (userShares || []).map((u) => u.user_id),
    }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function revokeMemoryShare(
  memoryId: string,
  groupId?: string,
  targetUserId?: string
): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}/revoke`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({
      group_ids: groupId ? [groupId] : [],
      user_ids: targetUserId ? [targetUserId] : [],
    }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// COMMENTS API CLIENT METHODS
// -------------------------------------------------------------

export async function getComments(
  memoryId: string,
  limit: number = 50,
  offset: number = 0
): Promise<CommentItem[]> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}/comments?limit=${limit}&offset=${offset}`);
  const response = await fetch(url, {
    method: 'GET',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function addComment(memoryId: string, content: string): Promise<CommentItem> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}/comments`);
  const response = await fetch(url, {
    method: 'POST',
    headers: await getAuthHeaders({
      'Content-Type': 'application/json',
      Accept: 'application/json',
    }),
    body: JSON.stringify({ content: content.trim() }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function deleteComment(commentId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/memories/comments/${encodeURIComponent(commentId)}`);
  const response = await fetch(url, {
    method: 'DELETE',
    headers: await getAuthHeaders({ Accept: 'application/json' }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function requestPasswordResetOtp(email: string): Promise<{ message: string; expires_in_seconds?: number }> {
  const url = getApiUrl('/api/v1/auth/forgot-password/request-otp');
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ email: email.trim().toLowerCase() }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function verifyPasswordResetOtp(email: string, otp: string): Promise<{ reset_token: string }> {
  const url = getApiUrl('/api/v1/auth/forgot-password/verify-otp');
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ email: email.trim().toLowerCase(), otp: otp.trim() }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function resetPasswordWithOtp(
  email: string,
  resetToken: string,
  newPassword: string,
): Promise<{ message: string }> {
  const url = getApiUrl('/api/v1/auth/forgot-password/reset-password');
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      email: email.trim().toLowerCase(),
      reset_token: resetToken,
      new_password: newPassword,
    }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function updateMemory(
  memoryId: string,
  payload: {
    text?: string;
    user_context?: string;
    summary?: string;
    location_name?: string;
    latitude?: number | null;
    longitude?: number | null;
  }
): Promise<{
  message: string;
  memory_id: string;
  location?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  memory: MemoryV1;
}> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}`);
  const response = await fetchWithTimeout(
    url,
    {
      method: 'PATCH',
      headers: await getAuthHeaders({
        'Content-Type': 'application/json',
        Accept: 'application/json',
      }),
      body: JSON.stringify(payload),
    },
    30000
  );
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function deleteMemory(memoryId: string): Promise<void> {
  const url = getApiUrl(`/api/v1/memories/${encodeURIComponent(memoryId)}`);
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'DELETE',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
}

export async function removeMemoryFromGroup(groupId: string, memoryId: string): Promise<void> {
  const url = getApiUrl(`/api/v1/groups/${encodeURIComponent(groupId)}/memories/${encodeURIComponent(memoryId)}`);
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'DELETE',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
}

export async function checkUsernameAvailable(
  username: string
): Promise<{ available: boolean; message: string; username: string }> {
  const url = getApiUrl(`/api/v1/auth/username-available?username=${encodeURIComponent(username)}`);
  const response = await fetch(url, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getUsernameStatus(): Promise<{
  handle: string | null;
  email: string | null;
  can_change: boolean;
  next_change_date: string | null;
  days_remaining: number;
  message: string;
}> {
  const url = getApiUrl('/api/v1/auth/username-status');
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'GET',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function updateUsername(username: string): Promise<{ message: string; user: any }> {
  const url = getApiUrl('/api/v1/auth/update-username');
  const headers = await getAuthHeaders({
    'Content-Type': 'application/json',
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify({ username }),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// GROUP INVITE LINKS
// -------------------------------------------------------------
export async function createGroupInviteLink(
  groupId: string,
  role: GroupRole = 'MEMBER',
  expiryDays = 7
): Promise<{
  invitation_id: string;
  group_id: string;
  token: string;
  role: string;
  expires_at: string;
  deep_link: string;
  web_fallback_url: string;
}> {
  const url = getApiUrl(`/api/v1/groups/${groupId}/invite-link?role=${encodeURIComponent(role)}&expiry_days=${expiryDays}`);
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'POST',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// INBOX INTEGRATION
// -------------------------------------------------------------
export async function getInboxInvitations(): Promise<InboxInvitation[]> {
  const url = getApiUrl('/api/v1/inbox/invitations');
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'GET',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function getInboxUnreadCount(): Promise<number> {
  const url = getApiUrl('/api/v1/inbox/unread-count');
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'GET',
    headers,
  });
  if (!response.ok) {
    return 0;
  }
  const data = await response.json();
  return data.unread_count || 0;
}

export async function acceptInboxInvitation(invitationId: string): Promise<GroupMember> {
  const url = getApiUrl(`/api/v1/inbox/invitations/${invitationId}/accept`);
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'POST',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function declineInboxInvitation(invitationId: string): Promise<{ message: string }> {
  const url = getApiUrl(`/api/v1/inbox/invitations/${invitationId}/decline`);
  const headers = await getAuthHeaders({
    Accept: 'application/json',
  });
  const response = await fetch(url, {
    method: 'POST',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

// -------------------------------------------------------------
// PRIVATE CLOUD VAULT (CLIENT-SIDE ENCRYPTION)
// -------------------------------------------------------------
export async function storeEncryptedCloudMemory(payload: {
  ciphertext_payload: string;
  iv: string;
  auth_tag: string;
  media_blob_id?: string | null;
  media_type: string;
}): Promise<any> {
  const url = getApiUrl('/api/v1/locker/cloud/memories');
  const headers = await getAuthHeaders(
    {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    true
  );
  const response = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function listEncryptedCloudMemories(): Promise<any[]> {
  const url = getApiUrl('/api/v1/locker/cloud/memories');
  const headers = await getAuthHeaders(
    {
      Accept: 'application/json',
    },
    true
  );
  const response = await fetch(url, {
    method: 'GET',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function deleteEncryptedCloudMemory(memoryId: string): Promise<void> {
  const url = getApiUrl(`/api/v1/locker/cloud/memories/${memoryId}`);
  const headers = await getAuthHeaders(
    {
      Accept: 'application/json',
    },
    true
  );
  const response = await fetch(url, {
    method: 'DELETE',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
}

export async function uploadEncryptedMediaBlob(
  uri: string,
  filename = 'encrypted_media.bin',
  mimeType = 'application/octet-stream'
): Promise<{ media_blob_id: string; file_size: number }> {
  const url = getApiUrl('/api/v1/locker/cloud/media');
  const headers = await getAuthHeaders(
    {
      Accept: 'application/json',
    },
    true
  );

  const formData = new FormData();
  await appendFileToFormData(formData, 'file', uri, filename, mimeType);

  const response = await fetch(url, {
    method: 'POST',
    headers,
    body: formData,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.json();
}

export async function downloadEncryptedMediaBlob(blobId: string): Promise<Blob> {
  const url = getApiUrl(`/api/v1/locker/cloud/media/${blobId}`);
  const headers = await getAuthHeaders(
    {
      Accept: 'application/octet-stream',
    },
    true
  );
  const response = await fetch(url, {
    method: 'GET',
    headers,
  });
  if (!response.ok) {
    const errorMsg = await parseError(response);
    throw new Error(errorMsg);
  }
  return await response.blob();
}

export async function fetchEncryptedCloudMediaDataUri(blobId: string): Promise<string> {
  const blob = await downloadEncryptedMediaBlob(blobId);
  return new Promise<string>((resolve, reject) => {
    if (typeof FileReader !== 'undefined') {
      const reader = new FileReader();
      reader.onloadend = () => {
        if (typeof reader.result === 'string') {
          resolve(reader.result);
        } else {
          resolve('');
        }
      };
      reader.onerror = (err) => reject(err);
      reader.readAsDataURL(blob);
    } else {
      reject(new Error('FileReader not available'));
    }
  });
}



