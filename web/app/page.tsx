'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import Shell, { Loading } from '@/components/Shell';
import AudioPlayer from '@/components/AudioPlayer';
import { supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';
import { clock, duration, isOnline, when } from '@/lib/format';
import type { Device, Message, Reply, Story } from '@/lib/types';

type Item =
  | { kind: 'message'; at: string; m: Message }
  | { kind: 'reply'; at: string; r: Reply }
  | { kind: 'story'; at: string; s: Story };

export default function Home() {
  const f = useFamily();
  const [items, setItems] = useState<Item[]>([]);
  const familyId = f?.family.id;
  const t = f?.ticks;

  useEffect(() => {
    if (!familyId) return;
    const sb = supabase();
    (async () => {
      const [m, r, s] = await Promise.all([
        sb.from('messages').select('*').eq('family_id', familyId).order('created_at', { ascending: false }).limit(10),
        sb.from('replies').select('*').eq('family_id', familyId).order('created_at', { ascending: false }).limit(10),
        sb.from('stories').select('*').eq('family_id', familyId).order('created_at', { ascending: false }).limit(5),
      ]);
      const all: Item[] = [
        ...((m.data as Message[]) ?? []).map((m) => ({ kind: 'message' as const, at: m.delivered_at ?? m.created_at, m })),
        ...((r.data as Reply[]) ?? []).map((r) => ({ kind: 'reply' as const, at: r.created_at, r })),
        ...((s.data as Story[]) ?? []).map((s) => ({ kind: 'story' as const, at: s.created_at, s })),
      ];
      all.sort((a, b) => b.at.localeCompare(a.at));
      setItems(all.slice(0, 12));
    })();
  }, [familyId, t?.messages, t?.replies, t?.stories]);

  if (!f) return <Loading />;
  const { family, rules, device, openHelp } = f;
  const name = family.grandma_name;

  return (
    <Shell>
      <p className="eyebrow">Family app</p>
      <h1>{name}&apos;s Pupper</h1>

      <DeviceStatus device={device} />
      {!device?.paired_at && <ConnectPupper />}
      {device?.paired_at && rules && !rules.sender_approved && (
        <p className="card muted small" role="status">Waiting for {name} to say OK to messages through Pupper.</p>
      )}

      {openHelp && (
        <Link href="/help" className="card home-help cover" style={{ display: 'block' }}>
          <p className="title">{name} asked Pupper to call for help</p>
          <p className="sub">{clock(openHelp.created_at)}. Open the help request</p>
        </Link>
      )}

      <Link href="/send" className="btn" style={{ margin: '16px 0 4px' }}>
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z" /></svg>
        Send a voice message
      </Link>

      <h2>Recent</h2>
      {items.length === 0 && <p className="muted">Nothing yet. Messages, replies and new stories show up here.</p>}
      {items.map((it) => {
        if (it.kind === 'message') {
          const m = it.m;
          return (
            <div className="card" key={`m${m.id}`}>
              <p className="title">You: voice message ({duration(m.duration_s)})</p>
              <p className="sub">From {m.sender_name}. {messageStatus(m, name)}</p>
            </div>
          );
        }
        if (it.kind === 'reply') {
          const r = it.r;
          return (
            <div className="card split" key={`r${r.id}`}>
              <AudioPlayer path={r.audio_path} seconds={r.duration_s} label={`${name}'s reply`}
                onPlay={() => { if (!r.listened_at) supabase().rpc('mark_reply_listened', { p_id: r.id }); }} />
              <div className="grow">
                <p className="title">{name} replied{r.listened_at ? '' : ' (new)'}</p>
                <p className="sub">Voice reply, {duration(r.duration_s)}. {when(r.created_at)}</p>
              </div>
            </div>
          );
        }
        const s = it.s;
        return (
          <Link href="/library" className="card cover" style={{ display: 'block' }} key={`s${s.id}`}>
            <p className="title">New story in the library</p>
            <p className="sub">{name} answered &quot;{s.title}&quot;</p>
          </Link>
        );
      })}
    </Shell>
  );
}

function messageStatus(m: Message, name: string): string {
  switch (m.status) {
    case 'queued':
      return m.offer_policy === 'at_time' && m.offer_at
        ? `Pupper will offer it at ${when(m.offer_at)}.`
        : `Waiting. Pupper will offer it when she's free.`;
    case 'offered': return 'Pupper is asking her now.';
    case 'playing': return 'Playing now.';
    case 'delivered': return `Delivered. ${name} listened, ${clock(m.delivered_at)}.`;
    case 'deferred': return 'She said not now. Pupper will ask again later.';
    case 'declined': return 'She said no thanks.';
    case 'interrupted': return 'Stopped partway.';
    case 'failed': return `Couldn't play${m.outcome_note ? `: ${m.outcome_note}` : '.'}`;
    case 'expired': return 'Expired, not delivered.';
  }
}

function DeviceStatus({ device }: { device: Device | null }) {
  if (!device?.paired_at) return null;
  const online = isOnline(device.last_seen);
  const battery = device.battery_pct == null ? '—' : device.battery_pct >= 30 ? 'Battery OK' : 'Battery low';
  return (
    <div className="card status" role="status">
      <span><span className={online ? 'dot on' : 'dot'} aria-hidden="true" />
        {online ? 'Pupper is online' : `Pupper is offline${device.last_seen ? `, last seen ${when(device.last_seen)}` : ''}`}
      </span>
      <span className="muted small" style={{ fontWeight: 400 }}>{battery}</span>
    </div>
  );
}

/** Beyond the mockups: needed once, to pair the robot with this family account. */
function ConnectPupper() {
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function getCode() {
    setBusy(true); setError('');
    const { data, error } = await supabase().rpc('create_pairing_code');
    if (error) setError(error.message); else setCode(data as string);
    setBusy(false);
  }

  return (
    <div className="card">
      <p className="title">Connect Pupper</p>
      <p className="sub">Pair the robot with this family account. Do it with Grandma: Pupper will ask her if messages from you are OK.</p>
      {code ? (
        <>
          <p className="code" aria-label={`Pairing code ${code.split('').join(' ')}`}>{code}</p>
          <p className="sub">Expires in 15 minutes. On Pupper, run:</p>
          <pre className="cmd">python3 -m tellable pair {code}</pre>
        </>
      ) : (
        <button className="btn secondary" style={{ marginTop: 12 }} onClick={getCode} disabled={busy}>Get a pairing code</button>
      )}
      {error && <p className="error small" role="alert">{error}</p>}
    </div>
  );
}
