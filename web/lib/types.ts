// Row shapes, matching supabase/migrations/20261125000001_tellable_schema.sql.

export type MessageStatus =
  | 'queued' | 'offered' | 'playing' | 'delivered' | 'deferred'
  | 'declined' | 'interrupted' | 'failed' | 'expired';

export interface Family {
  id: string;
  owner_id: string;
  name: string;
  grandma_name: string;
  grandma_phone: string | null;
}

export interface Device {
  id: string;
  family_id: string;
  name: string;
  paired_at: string | null;
  last_seen: string | null;
  battery_pct: number | null;
  pairing_expires_at: string | null;
}

export interface HelpContact { name: string; phone?: string }

export interface Rules {
  family_id: string;
  sender_approved: boolean;
  sender_approved_at: string | null;
  follow_invites_enabled: boolean;
  help_contacts: HelpContact[];
  escalation_seconds: number;
}

export interface Message {
  id: string;
  sender_name: string;
  audio_path: string;
  duration_s: number;
  offer_policy: 'when_free' | 'at_time';
  offer_at: string | null;
  status: MessageStatus;
  next_offer_at: string | null;
  delivered_at: string | null;
  outcome_note: string | null;
  created_at: string;
}

export interface Reply {
  id: string;
  message_id: string | null;
  audio_path: string;
  duration_s: number;
  listened_at: string | null;
  created_at: string;
}

export interface Question {
  id: string;
  text: string;
  asked_by: string | null;
  category: Category | null;
  status: 'pending' | 'asked' | 'answered' | 'skipped';
  created_at: string;
}

export type Category = 'recipes' | 'childhood' | 'songs';

export interface Story {
  id: string;
  question_id: string | null;
  title: string;
  asked_by: string | null;
  category: Category | null;
  audio_path: string | null;
  duration_s: number | null;
  visibility: 'family' | 'private';
  created_at: string;
}

export interface HelpRequest {
  id: string;
  said: string | null;
  status: 'open' | 'seen' | 'help_coming' | 'closed';
  seen_at: string | null;
  escalation_level: number;
  escalated_at: string | null;
  help_coming_at: string | null;
  spoken_at: string | null;
  created_at: string;
}

export interface RuleChange {
  id: string;
  kind: 'approve_sender' | 'enable_follow_invites';
  summary: string;
  status: 'pending' | 'approved' | 'declined';
}
