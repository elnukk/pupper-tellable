'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import type { Session } from '@supabase/supabase-js';
import { supabase } from './supabase';
import type { Device, Family, HelpRequest, Rules } from './types';

type Status = 'loading' | 'signed_out' | 'no_family' | 'ready';

// Tables the app listens to. Each change bumps a counter that pages use to refetch.
const WATCHED = ['messages', 'replies', 'stories', 'questions', 'help_requests', 'devices', 'rules', 'rule_changes', 'families'] as const;
export type Watched = (typeof WATCHED)[number];

interface FamilyState {
  status: Status;
  session: Session | null;
  family: Family | null;
  rules: Rules | null;
  device: Device | null;
  openHelp: HelpRequest | null;
  ticks: Record<Watched, number>;
  now: number;            // re-renders every 15 s, so "online" and countdowns stay fresh
  reload: () => Promise<void>;
  signOut: () => Promise<void>;
}

const Ctx = createContext<FamilyState | null>(null);

const zeroTicks = Object.fromEntries(WATCHED.map((t) => [t, 0])) as Record<Watched, number>;

export function FamilyProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading');
  const [session, setSession] = useState<Session | null>(null);
  const [family, setFamily] = useState<Family | null>(null);
  const [rules, setRules] = useState<Rules | null>(null);
  const [device, setDevice] = useState<Device | null>(null);
  const [openHelp, setOpenHelp] = useState<HelpRequest | null>(null);
  const [ticks, setTicks] = useState(zeroTicks);
  const [now, setNow] = useState(() => Date.now());
  const sessionRef = useRef<Session | null>(null);
  const liveRef = useRef(false); // is the Realtime channel connected?

  const load = useCallback(async (s: Session | null) => {
    sessionRef.current = s;
    setSession(s);
    if (!s) {
      setFamily(null); setRules(null); setDevice(null); setOpenHelp(null);
      setStatus('signed_out');
      return;
    }
    const sb = supabase();
    const { data: fam } = await sb.from('families').select('*').eq('owner_id', s.user.id).maybeSingle();
    if (!fam) {
      setFamily(null);
      setStatus('no_family');
      return;
    }
    const [r, d, h] = await Promise.all([
      sb.from('rules').select('*').eq('family_id', fam.id).maybeSingle(),
      sb.from('devices').select('id,family_id,name,paired_at,last_seen,battery_pct,pairing_expires_at').eq('family_id', fam.id).maybeSingle(),
      sb.from('help_requests').select('*').eq('family_id', fam.id).neq('status', 'closed').order('created_at', { ascending: false }).limit(1),
    ]);
    setFamily(fam as Family);
    setRules((r.data as Rules) ?? null);
    setDevice((d.data as Device) ?? null);
    setOpenHelp(((h.data as HelpRequest[]) ?? [])[0] ?? null);
    setStatus('ready');
  }, []);

  useEffect(() => {
    const sb = supabase();
    sb.auth.getSession().then(({ data }) => load(data.session));
    const { data: sub } = sb.auth.onAuthStateChange((event, s) => {
      if (event === 'SIGNED_IN' || event === 'SIGNED_OUT' || event === 'USER_UPDATED') load(s);
      else if (s) { sessionRef.current = s; setSession(s); }
    });
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => { sub.subscription.unsubscribe(); clearInterval(timer); };
  }, [load]);

  // Realtime: one channel for the family. RLS also applies to these events.
  const familyId = family?.id;
  useEffect(() => {
    if (!familyId) return;
    const sb = supabase();
    let channel = sb.channel(`family-${familyId}`);
    for (const table of WATCHED) {
      const filter = table === 'families' ? `id=eq.${familyId}` : `family_id=eq.${familyId}`;
      channel = channel.on('postgres_changes', { event: '*', schema: 'public', table, filter }, () => {
        setTicks((t) => ({ ...t, [table]: t[table] + 1 }));
        if (['rules', 'devices', 'help_requests', 'families'].includes(table)) load(sessionRef.current);
      });
    }
    channel.subscribe((state, err) => {
      liveRef.current = state === 'SUBSCRIBED';
      if (state !== 'SUBSCRIBED') console.warn(`[realtime] ${state}`, err ?? '');
    });
    // Fallback: if Realtime isn't connected, refetch every 15 s so nothing goes stale.
    const poll = setInterval(() => {
      if (liveRef.current) return;
      setTicks((t) => Object.fromEntries(Object.keys(t).map((k) => [k, t[k as Watched] + 1])) as typeof t);
      load(sessionRef.current);
    }, 15_000);
    return () => { clearInterval(poll); liveRef.current = false; sb.removeChannel(channel); };
  }, [familyId, load]);

  const value = useMemo<FamilyState>(() => ({
    status, session, family, rules, device, openHelp, ticks, now,
    reload: () => load(sessionRef.current),
    signOut: async () => { await supabase().auth.signOut(); },
  }), [status, session, family, rules, device, openHelp, ticks, now, load]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useFamilyState(): FamilyState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useFamilyState outside FamilyProvider');
  return v;
}

/** For screens that need a family: sends anyone else to /login. */
export function useFamily(): FamilyState & { family: Family; rules: Rules | null } | null {
  const state = useFamilyState();
  const router = useRouter();
  useEffect(() => {
    if (state.status === 'signed_out' || state.status === 'no_family') router.replace('/login');
  }, [state.status, router]);
  if (state.status !== 'ready' || !state.family) return null;
  return state as FamilyState & { family: Family };
}
