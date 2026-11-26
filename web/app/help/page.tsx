'use client';

import { useEffect, useRef, useState } from 'react';
import Shell, { Back, Loading } from '@/components/Shell';
import { supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';
import { ago, clock } from '@/lib/format';
import type { HelpContact, HelpRequest } from '@/lib/types';

const DISCLAIMER =
  "Pupper only sends this when it hears her and is online and charged. It is not an emergency system and can't detect falls. Keep her phone or an alert device nearby.";

export default function HelpPage() {
  const f = useFamily();
  const [req, setReq] = useState<HelpRequest | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const seenOnce = useRef<string | null>(null);
  const familyId = f?.family.id;
  const t = f?.ticks;

  useEffect(() => {
    if (!familyId) return;
    supabase().from('help_requests').select('*').eq('family_id', familyId).neq('status', 'closed')
      .order('created_at', { ascending: false }).limit(1)
      .then(({ data }) => { setReq(((data as HelpRequest[]) ?? [])[0] ?? null); setLoaded(true); });
  }, [familyId, t?.help_requests]);

  // Opening this screen is what "seen" means: there is one account per family.
  useEffect(() => {
    if (req && req.status === 'open' && seenOnce.current !== req.id) {
      seenOnce.current = req.id;
      supabase().rpc('help_seen', { p_id: req.id });
    }
  }, [req]);

  if (!f || !loaded) return <Loading />;
  const { family, rules } = f;
  const name = family.grandma_name;

  async function helpComing() {
    if (!req) return;
    setBusy(true); setError('');
    const { error } = await supabase().rpc('help_coming', { p_id: req.id });
    setBusy(false);
    if (error) setError(error.message);
  }

  async function resolve() {
    if (!req || !window.confirm('Mark this help request as resolved?')) return;
    const { error } = await supabase().rpc('help_close', { p_id: req.id });
    if (error) setError(error.message); else await f!.reload();
  }

  if (!req) {
    return (
      <Shell tabs={false}>
        <Back />
        <h1>Help request</h1>
        <p className="muted">No help requests right now.</p>
        <p className="disclaimer">{DISCLAIMER}</p>
      </Shell>
    );
  }

  const contacts = rules?.help_contacts ?? [];
  return (
    <Shell tabs={false}>
      <Back />
      <section className="help-card" aria-labelledby="help-title">
        <p className="kicker">Help request from {name}</p>
        <h1 id="help-title">{name} asked Pupper to call for help</h1>
        <p className="muted">
          {ago(req.created_at)}.{req.said ? <> She said: &quot;{req.said}&quot;</> : null}
        </p>
      </section>

      <div className="stack">
        {family.grandma_phone ? (
          <a className="btn rust" href={`tel:${family.grandma_phone}`}>Call {name} now</a>
        ) : (
          <>
            <a className="btn rust" aria-disabled="true" role="link" tabIndex={-1}>Call {name} now</a>
            <p className="muted small">Add {name}&apos;s phone in {name}&apos;s rules to call from here.</p>
          </>
        )}
        <button type="button" className="btn secondary" onClick={helpComing} disabled={busy || !!req.help_coming_at}>
          Tell Pupper: &quot;Help is coming&quot;
        </button>
        {req.help_coming_at && (
          <p className="muted small" role="status">
            {req.spoken_at ? `Pupper told her help is coming at ${clock(req.spoken_at)}.` : 'Pupper will tell her help is coming.'}
          </p>
        )}
        <a className="btn plain" href="tel:911">Call emergency services yourself</a>
      </div>
      {error && <p className="error small" role="alert">{error}</p>}

      <h2>Passed along</h2>
      <PassedAlong req={req} contacts={contacts} seconds={rules?.escalation_seconds ?? 120} now={f.now} />

      <button type="button" className="btn link" style={{ marginTop: 8 }} onClick={resolve}>Mark resolved</button>

      <p className="disclaimer">{DISCLAIMER}</p>
    </Shell>
  );
}

function PassedAlong({ req, contacts, seconds, now }: { req: HelpRequest; contacts: HelpContact[]; seconds: number; now: number }) {
  if (contacts.length === 0) {
    return <p className="muted small">No help contacts set. Add them in Grandma&apos;s rules. {req.seen_at ? `Seen in the app at ${clock(req.seen_at)}.` : ''}</p>;
  }
  const since = new Date(req.escalated_at ?? req.created_at).getTime();
  const minsLeft = Math.max(0, Math.ceil((since + seconds * 1000 - now) / 60000));
  return (
    <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
      {contacts.map((c, i) => {
        let status: string;
        if (i < req.escalation_level) status = 'passed on, no answer';
        else if (i === req.escalation_level) {
          if (req.seen_at) status = `seen in the app ${clock(req.seen_at)}`;
          else if (contacts[i + 1]) status = `not yet seen. Goes to ${contacts[i + 1].name} in ${minsLeft} minute${minsLeft === 1 ? '' : 's'} if no one responds`;
          else status = 'not yet seen';
        } else status = 'next in line';
        return (
          <li key={i} className="row" style={{ padding: '8px 0' }}>
            <span className="grow small"><strong>{c.name}</strong>: {status}</span>
            {c.phone && <a className="btn plain small" href={`tel:${c.phone}`} aria-label={`Call ${c.name}`}>Call</a>}
          </li>
        );
      })}
    </ul>
  );
}
