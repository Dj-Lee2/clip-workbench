import type { Preset } from './types';

export type ChatMode = 'preset' | 'studio';
export type PresetPayload = Omit<Preset, 'id'>;
export interface ChatContext {
  preset: PresetPayload;
  title: string;
  script: string;
  project_name: string;
  start: number;
  end: number | null;
  mute_original: boolean;
  asset_id: string | null;
}
export interface Proposal {
  preset_patch: Partial<PresetPayload>;
  draft_patch: Partial<Pick<ChatContext, 'title' | 'script' | 'project_name' | 'start' | 'end' | 'mute_original'>>;
  suggest_render: boolean;
}
export interface ImageDescriptor {
  id: string; url: string; name: string; bytes: number; width: number; height: number;
}
export interface Turn {
  id: string;
  user_text: string;
  assistant_text: string;
  state: 'pending' | 'completed' | 'failed';
  error: string | null;
  proposal: Proposal | null;
  context: ChatContext;
  attachments: ImageDescriptor[];
  created_at: string;
}
export interface ConversationSummary {
  id: string; title: string; mode: ChatMode; revision: number;
  created_at: string; updated_at: string; job_ids: string[];
}
export interface Conversation extends ConversationSummary { turns: Turn[] }
export interface ChatStatus {
  enabled: boolean; provider: string; model: string;
  limits: { global_requests_per_day: number; session_requests_per_day: number; ip_requests_per_day: number; max_message_chars: number; max_attachments: number };
  remaining: { global_requests: number; session_requests: number };
  privacy_notice: string;
}
export interface MessageRequest {
  request_id: string; expected_revision: number; message: string; consent: true;
  context: ChatContext; attachment_ids: string[];
}
export interface ChatAttempt {
  /** Serialized once: an explicit replay sends exactly this immutable payload. */
  payload: string;
  state: 'sending' | 'unknown' | 'pending' | 'failed' | 'completed' | 'rejected' | 'ready';
  error: string;
}
