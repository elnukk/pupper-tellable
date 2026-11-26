'use client';

import Link from 'next/link';
import { FormEvent, useEffect, useState } from 'react';
import Shell, { Loading } from '@/components/Shell';
import { supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';
import type { HelpContact, RuleChange } from '@/lib/types';

export default function RulesPage() {
  const f = useFamily();
  const [pending, setPending] = useState<RuleChange[]>([]);
  const [editing, setEditing] = useState(false);
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  const familyId = f?.family.id;
  const t = f?.ticks;

  useEffect(() => {
    if (!familyId) return;
    supabase().from('rule_changes').select('*').eq('family_id', familyId).eq('status', 'pending')
      .then(({ data }) => setPending((data as RuleChange[]) ?? []));
  }, [familyId, t?.rule_changes]);

  if (!f) return <Loading />;
  const { family, rules } = f;
  const name = family.grandma_name;
  const followPending = pending.some((c) => c.kind === 'enable_follow_invites');
  const followOn = !!rules?.follow_invites_enabled;
  const contacts = rules?.help_contacts ?? [];

  async function toggleFollow() {
    setError(''); setMsg('');
    const want = !(followOn || followPending);
    const { data, error } = await supabase().rpc('set_follow_invites', { p_enabled: want });
    if (error) { setError(error.message); return; }
    if (data === 'pending') setMsg(`Pupper will ask ${name} first. It turns on when she says yes.`);
    await f!.reload();
    const { data: rc } = await supabase().from('rule_changes').select('*').eq('family_id', family.id).eq('status', 'pending');
    setPending((rc as RuleChange[]) ?? []);
  }

  return (
    <Shell>
      <p className="eyebrow">Set up with {name}, not for her</p>
      <h1>{name}&apos;s rules</h1>

      <div className="card">
        <div className="row">
          <div className="grow">
            <p className="title">Who can send to Pupper</p>
            <p className="sub">
              {rules?.sender_approved
                ? `This family account (${family.name}). Added with ${name}'s OK`
                : `This family account (${family.name}). Waiting for ${name}'s OK through Pupper`}
            </p>
          </div>
        </div>

        <div className="row">
          <div className="grow">
            <p className="title" id="follow-label">Pupper follows only when asked</p>
            <p className="sub" id="follow-desc">
              Family can invite it. {name} decides{followPending ? '. Waiting for her yes' : ''}
            </p>
          </div>
          <button type="button" role="switch" className="switch" aria-checked={followOn}
            aria-labelledby="follow-label" aria-describedby="follow-desc" onClick={toggleFollow}>
            {followOn ? 'On' : followPending ? 'Asked' : 'Off'}
          </button>
        </div>

        <div className="row">
          <div className="grow">
            <p className="title">Help button sends to</p>
            <p className="sub">{contactsLine(contacts)}</p>
          </div>
          {!editing && <button type="button" className="btn secondary small" onClick={() => setEditing(true)} aria-label="Edit help contacts">Edit</button>}
        </div>
        {editing && (
          <HelpEditor
            contacts={contacts}
            seconds={rules?.escalation_seconds ?? 120}
            phone={family.grandma_phone ?? ''}
            name={name}
            onDone={async (saved) => { setEditing(false); if (saved) { setMsg('Help contacts saved.'); await f.reload(); } }}
          />
        )}
      </div>
      {msg && <p className="muted small" role="status">{msg}</p>}
      {error && <p className="error small" role="alert">{error}</p>}

      <div className="card">
        <p className="title">What family can never see</p>
        <p className="sub" style={{ marginTop: 6 }}>
          No video or camera feed. No location tracking. The camera is used only to follow {name}, and only when she asks.
        </p>
      </div>

      <div className="card split">
        <div className="grow">
          <p className="title">Stories she has taught Pupper</p>
          <p className="sub">{name} can delete any story by voice or here</p>
        </div>
        <Link href="/library" className="btn rust-outline small">Manage</Link>
      </div>

      <button type="button" className="btn link" style={{ marginTop: 24 }} onClick={f.signOut}>Sign out</button>
    </Shell>
  );
}

function contactsLine(c: HelpContact[]): string {
  if (c.length === 0) return 'No one yet. Add who should hear first';
  if (c.length === 1) return `${c[0].name}`;
  return `${c[0].name} first, then ${c.slice(1).map((x) => x.name).join(', then ')}`;
}

function HelpEditor({ contacts, seconds, phone, name, onDone }: {
  contacts: HelpContact[]; seconds: number; phone: string; name: string; onDone: (saved: boolean) => void;
}) {
  const [list, setList] = useState<HelpContact[]>(contacts.length ? contacts : [{ name: '', phone: '' }]);
  const [minutes, setMinutes] = useState(String(Math.round(seconds / 60) || 2));
  const [gPhone, setGPhone] = useState(phone);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  function set(i: number, patch: Partial<HelpContact>) {
    setList((l) => l.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  }
  function up(i: number) {
    setList((l) => { const n = [...l]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; return n; });
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const clean = list.map((c) => ({ name: c.name.trim(), phone: (c.phone ?? '').trim() })).filter((c) => c.name);
    const m = Number(minutes);
    if (!Number.isFinite(m) || m < 1 || m > 60) { setError('Minutes before passing it on: 1 to 60.'); return; }
    setBusy(true); setError('');
    const { error } = await supabase().rpc('update_help_settings', {
      p_contacts: clean, p_escalation_seconds: Math.round(m * 60), p_grandma_phone: gPhone,
    });
    setBusy(false);
    if (error) { setError(error.message); return; }
    onDone(true);
  }

  return (
    <form onSubmit={save} style={{ borderTop: '1px solid var(--border)', paddingTop: 12 }}>
      <p className="sub">In order: the first person hears first. Phone numbers let whoever opens the app call them.</p>
      {list.map((c, i) => (
        <div className="contact-edit" key={i}>
          <div>
            <label htmlFor={`cn${i}`}>Name {i + 1}</label>
            <input id={`cn${i}`} type="text" maxLength={40} value={c.name} onChange={(e) => set(i, { name: e.target.value })} />
          </div>
          <div>
            <label htmlFor={`cp${i}`}>Phone</label>
            <input id={`cp${i}`} type="tel" maxLength={30} value={c.phone ?? ''} onChange={(e) => set(i, { phone: e.target.value })} />
          </div>
          <div style={{ display: 'flex', gap: 4 }}>
            {i > 0 && <button type="button" className="btn plain small" style={{ minWidth: 44 }} onClick={() => up(i)} aria-label={`Move ${c.name || 'contact'} up`}>↑</button>}
            <button type="button" className="btn plain small" style={{ minWidth: 44 }} onClick={() => setList((l) => l.filter((_, j) => j !== i))} aria-label={`Remove ${c.name || 'contact'}`}>✕</button>
          </div>
        </div>
      ))}
      {list.length < 5 && <button type="button" className="btn link small" onClick={() => setList((l) => [...l, { name: '', phone: '' }])}>Add a person</button>}
      <label htmlFor="mins">Minutes before it goes to the next person</label>
      <input id="mins" type="number" min={1} max={60} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
      <label htmlFor="gphone">{name}&apos;s phone (for &quot;Call {name} now&quot;)</label>
      <input id="gphone" type="tel" maxLength={30} value={gPhone} onChange={(e) => setGPhone(e.target.value)} />
      {error && <p className="error small" role="alert" style={{ marginTop: 8 }}>{error}</p>}
      <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
        <button type="submit" className="btn" disabled={busy}>Save</button>
        <button type="button" className="btn secondary" onClick={() => onDone(false)}>Cancel</button>
      </div>
    </form>
  );
}
