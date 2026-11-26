'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import Shell, { Loading } from '@/components/Shell';
import AudioPlayer from '@/components/AudioPlayer';
import { AUDIO_BUCKET, supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';
import { duration } from '@/lib/format';
import type { Category, Question, Story } from '@/lib/types';

const FILTERS: { id: 'all' | Category; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'recipes', label: 'Recipes' },
  { id: 'childhood', label: 'Childhood' },
  { id: 'songs', label: 'Songs' },
];

export default function LibraryPage() {
  const f = useFamily();
  const [filter, setFilter] = useState<'all' | Category>('all');
  const [stories, setStories] = useState<Story[]>([]);
  const [waiting, setWaiting] = useState<Question[]>([]);
  const [error, setError] = useState('');
  const familyId = f?.family.id;
  const t = f?.ticks;

  useEffect(() => {
    if (!familyId) return;
    const sb = supabase();
    (async () => {
      const [s, q] = await Promise.all([
        sb.from('stories').select('*').eq('family_id', familyId).order('created_at', { ascending: false }),
        sb.from('questions').select('*').eq('family_id', familyId).in('status', ['pending', 'asked']).order('created_at'),
      ]);
      setStories((s.data as Story[]) ?? []);
      setWaiting((q.data as Question[]) ?? []);
    })();
  }, [familyId, t?.stories, t?.questions]);

  async function remove(s: Story) {
    if (!window.confirm(`Delete this story? The recording is removed for everyone.\n\n"${s.title}"`)) return;
    setError('');
    const sb = supabase();
    // The audio goes first, so a story is never listed without being deletable again.
    if (s.audio_path) {
      const { error } = await sb.storage.from(AUDIO_BUCKET).remove([s.audio_path]);
      if (error) { setError(`Could not delete the recording: ${error.message}`); return; }
    }
    const { error } = await sb.rpc('delete_story', { p_id: s.id, p_via: 'app' });
    if (error) { setError(`Could not delete: ${error.message}`); return; }
    setStories((all) => all.filter((x) => x.id !== s.id));
  }

  if (!f) return <Loading />;
  const name = f.family.grandma_name;
  const shown = stories.filter((s) => filter === 'all' || s.category === filter);
  const shownWaiting = waiting.filter((q) => filter === 'all' || q.category === filter);

  return (
    <Shell>
      <p className="eyebrow">In {name}&apos;s own voice</p>
      <h1>Story library</h1>

      <div className="chips" role="group" aria-label="Filter stories">
        {FILTERS.map((x) => (
          <button key={x.id} type="button" className="chip" aria-pressed={filter === x.id} onClick={() => setFilter(x.id)}>{x.label}</button>
        ))}
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {shown.length === 0 && shownWaiting.length === 0 && (
        <p className="muted">No stories here yet. Add a question and Pupper will ask {name} when she&apos;s relaxed.</p>
      )}

      {shown.map((s) => (
        <div className="card split" key={s.id}>
          {s.audio_path && <AudioPlayer path={s.audio_path} seconds={s.duration_s} label={`story: ${s.title}`} />}
          <div className="grow">
            <p className="title">{s.title}</p>
            <p className="sub">
              {s.asked_by ? `Asked by ${s.asked_by}. ` : ''}{duration(s.duration_s)}. Shared with family
            </p>
          </div>
          <button type="button" className="btn link small" onClick={() => remove(s)} aria-label={`Delete story: ${s.title}`}>Delete</button>
        </div>
      ))}

      {shownWaiting.map((q) => (
        <div className="card split" key={q.id}>
          <span className="wait" aria-hidden="true">Wait</span>
          <div className="grow">
            <p className="title">{q.text}</p>
            <p className="sub">{q.status === 'asked' ? 'Pupper asked; she may answer later' : "Not answered yet. Pupper hasn't asked"}</p>
          </div>
        </div>
      ))}

      <Link href="/questions" className="btn secondary" style={{ marginTop: 16 }}>Ask {name} a question</Link>

      <p className="muted small" style={{ marginTop: 16 }}>
        Only recordings in {name}&apos;s own voice are played back. Nothing is made up.
      </p>
    </Shell>
  );
}
