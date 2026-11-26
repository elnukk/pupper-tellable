'use client';

import { FormEvent, useEffect, useState } from 'react';
import Shell, { Back, Loading } from '@/components/Shell';
import { supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';
import type { Category, Question } from '@/lib/types';

interface Starter { id: number; text: string; category: Category | null }

export default function QuestionsPage() {
  const f = useFamily();
  const [text, setText] = useState('');
  const [askedBy, setAskedBy] = useState('');
  const [starters, setStarters] = useState<Starter[]>([]);
  const [waiting, setWaiting] = useState<Question[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [added, setAdded] = useState('');
  const familyId = f?.family.id;
  const t = f?.ticks;

  useEffect(() => {
    supabase().from('starter_questions').select('*').order('id').then(({ data }) => setStarters((data as Starter[]) ?? []));
  }, []);

  useEffect(() => {
    if (!familyId) return;
    supabase().from('questions').select('*').eq('family_id', familyId).in('status', ['pending', 'asked']).order('created_at')
      .then(({ data }) => setWaiting((data as Question[]) ?? []));
  }, [familyId, t?.questions]);

  async function add(q: string, category: Category | null) {
    if (!f) return;
    const clean = q.trim();
    if (clean.length < 3) { setError('Write a question first.'); return; }
    setBusy(true); setError(''); setAdded('');
    const { data, error } = await supabase().from('questions')
      .insert({ family_id: f.family.id, text: clean, asked_by: askedBy.trim() || null, category })
      .select().single();
    setBusy(false);
    if (error) { setError(error.message); return; }
    setWaiting((w) => [...w, data as Question]);
    setAdded(`Added: "${clean}"`);
    setText('');
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    add(text, null);
  }

  if (!f) return <Loading />;
  const name = f.family.grandma_name;
  const already = new Set(waiting.map((q) => q.text));

  return (
    <Shell tabs={false}>
      <Back href="/library" />
      <h1>Ask {name} a question</h1>
      <p className="lede">Pupper will ask it when she&apos;s relaxed. She can skip any question.</p>

      <form onSubmit={submit}>
        <label htmlFor="q">Your question</label>
        <input id="q" type="text" maxLength={200} placeholder="What was your wedding day like?" value={text} onChange={(e) => setText(e.target.value)} />
        <label htmlFor="by">Asked by <span className="muted" style={{ fontWeight: 400 }}>(optional, Pupper can say who&apos;s asking)</span></label>
        <input id="by" type="text" maxLength={40} placeholder="Joe" value={askedBy} onChange={(e) => setAskedBy(e.target.value)} />
        <button className="btn" type="submit" style={{ marginTop: 12 }} disabled={busy}>Add to Pupper&apos;s list</button>
      </form>
      {error && <p className="error" role="alert" style={{ marginTop: 8 }}>{error}</p>}
      {added && <p className="muted small" role="status" style={{ marginTop: 8 }}>{added}</p>}

      <h2>Or pick a starter</h2>
      {starters.filter((s) => !already.has(s.text)).map((s) => (
        <button key={s.id} type="button" className="btn plain" style={{ justifyContent: 'flex-start', textAlign: 'left', marginBottom: 8 }}
          onClick={() => add(s.text, s.category)} disabled={busy} aria-label={`Add starter question: ${s.text}`}>
          {s.text}
        </button>
      ))}

      <h2>Waiting for Pupper to ask</h2>
      {waiting.length === 0 && <p className="muted">No questions waiting.</p>}
      {waiting.map((q) => (
        <div className="card" key={q.id}>
          <p style={{ margin: 0 }}>{q.text}</p>
          {(q.asked_by || q.status === 'asked') && (
            <p className="sub">{q.asked_by ? `From ${q.asked_by}. ` : ''}{q.status === 'asked' ? 'Pupper asked; she may answer later.' : ''}</p>
          )}
        </div>
      ))}
    </Shell>
  );
}
