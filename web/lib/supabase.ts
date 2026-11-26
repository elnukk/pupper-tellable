'use client';

import { createClient, SupabaseClient } from '@supabase/supabase-js';

// One client for the whole app. The publishable key is safe in a browser:
// Row Level Security decides what each signed-in family account can read and write.
let client: SupabaseClient | null = null;

export function supabase(): SupabaseClient {
  if (client) return client;
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  if (!url || !key) {
    throw new Error('Missing NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY (see .env.example)');
  }
  client = createClient(url, key, {
    auth: { persistSession: true, autoRefreshToken: true, storageKey: 'tellable-auth' },
  });
  return client;
}

export const AUDIO_BUCKET = 'audio';

/** A short-lived link to play a private recording. */
export async function signedAudioUrl(path: string): Promise<string | null> {
  const { data, error } = await supabase().storage.from(AUDIO_BUCKET).createSignedUrl(path, 3600);
  if (error) return null;
  return data.signedUrl;
}
