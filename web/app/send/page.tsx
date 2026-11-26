'use client';

import { KeyboardEvent, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import Shell, { Back, Loading } from '@/components/Shell';
import AudioPlayer from '@/components/AudioPlayer';
import { AUDIO_BUCKET, supabase } from '@/lib/supabase';
import { useFamily } from '@/lib/useFamily';

const MAX_SECONDS = 60;
const MIN_SECONDS = 0.7;
// Chrome/Firefox record webm/opus, Safari mp4/aac. The type is stored with the file.
const TYPES = [
  { mime: 'audio/webm;codecs=opus', content: 'audio/webm', ext: 'webm' },
  { mime: 'audio/webm', content: 'audio/webm', ext: 'webm' },
  { mime: 'audio/mp4', content: 'audio/mp4', ext: 'm4a' },
  { mime: 'audio/ogg;codecs=opus', content: 'audio/ogg', ext: 'ogg' },
];

interface Take { blob: Blob; url: string; seconds: number; content: string; ext: string }

export default function SendPage() {
  const f = useFamily();
  const router = useRouter();
  const [take, setTake] = useState<Take | null>(null);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [hint, setHint] = useState('');
  const [error, setError] = useState('');
  const [from, setFrom] = useState('Your family');
  const [policy, setPolicy] = useState<'when_free' | 'at_time'>('when_free');
  const [offerAt, setOfferAt] = useState('');
  const [sending, setSending] = useState(false);

  const stream = useRef<MediaStream | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const startedAt = useRef(0);
  const holding = useRef(false);
  const tick = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => {
    if (tick.current) clearInterval(tick.current);
    stream.current?.getTracks().forEach((t) => t.stop());
  }, []);
  useEffect(() => () => { if (take) URL.revokeObjectURL(take.url); }, [take]);

  async function getStream(): Promise<MediaStream | null> {
    if (stream.current) return stream.current;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('This browser cannot record audio. Try Chrome or Safari.');
      return null;
    }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      return stream.current;
    } catch {
      setError('Microphone permission is needed to record a message.');
      return null;
    }
  }

  async function start() {
    if (recording) return;
    setError(''); setHint('');
    holding.current = true;
    const firstTime = !stream.current;
    const s = await getStream();
    if (!s) return;
    if (firstTime && !holding.current) {
      // The permission prompt took the press; ask for a fresh one.
      setHint('Microphone ready. Hold the button while you talk.');
      return;
    }
    const type = TYPES.find((t) => MediaRecorder.isTypeSupported(t.mime)) ?? TYPES[0];
    const rec = new MediaRecorder(s, MediaRecorder.isTypeSupported(type.mime) ? { mimeType: type.mime } : undefined);
    const chunks: Blob[] = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      if (tick.current) clearInterval(tick.current);
      const seconds = (performance.now() - startedAt.current) / 1000;
      setRecording(false);
      if (seconds < MIN_SECONDS) { setHint('That was very short. Hold the button while you talk.'); return; }
      const actual = rec.mimeType || type.mime;
      const t = TYPES.find((x) => actual.startsWith(x.content)) ?? type;
      const blob = new Blob(chunks, { type: t.content });
      setTake({ blob, url: URL.createObjectURL(blob), seconds: Math.min(MAX_SECONDS, Math.round(seconds * 10) / 10), content: t.content, ext: t.ext });
    };
    recorder.current = rec;
    startedAt.current = performance.now();
    rec.start(250);
    setRecording(true);
    setElapsed(0);
    tick.current = setInterval(() => {
      const secs = (performance.now() - startedAt.current) / 1000;
      setElapsed(secs);
      if (secs >= MAX_SECONDS) stop();
    }, 200);
  }

  function stop() {
    holding.current = false;
    if (recorder.current && recorder.current.state === 'recording') recorder.current.stop();
  }

  function onKey(e: KeyboardEvent) {
    // Keyboard and switch users: Space or Enter starts, pressing again stops.
    if (e.key !== ' ' && e.key !== 'Enter') return;
    e.preventDefault();
    if (e.repeat) return;
    if (recording) stop(); else start();
  }

  function reRecord() {
    setTake(null); setHint(''); setError('');
  }

  async function send() {
    if (!f || !take) return;
    if (policy === 'at_time' && !offerAt) { setError('Pick a time for Pupper to offer it.'); return; }
    setSending(true); setError('');
    const sb = supabase();
    const id = crypto.randomUUID();
    const path = `${f.family.id}/messages/${id}.${take.ext}`;
    const up = await sb.storage.from(AUDIO_BUCKET).upload(path, take.blob, { contentType: take.content, upsert: false });
    if (up.error) { setError(`Upload failed: ${up.error.message}`); setSending(false); return; }
    const { error } = await sb.from('messages').insert({
      id,
      family_id: f.family.id,
      sender_name: from.trim() || 'Your family',
      audio_path: path,
      duration_s: take.seconds,
      offer_policy: policy,
      offer_at: policy === 'at_time' ? new Date(offerAt).toISOString() : null,
    });
    if (error) { setError(`Could not send: ${error.message}`); setSending(false); return; }
    router.push('/');
  }

  if (!f) return <Loading />;
  const name = f.family.grandma_name;
  const left = Math.max(0, Math.ceil(MAX_SECONDS - elapsed));

  return (
    <Shell tabs={false}>
      <Back />
      <h1>Send a voice message</h1>
      <p className="lede">Pupper will ask {name} before playing it.</p>

      <div className="card recorder">
        <button
          type="button"
          className={recording ? 'mic recording' : 'mic'}
          aria-label={recording ? 'Recording. Release, or press again, to stop' : 'Hold to record a message'}
          aria-pressed={recording}
          onPointerDown={(e) => { e.preventDefault(); (e.target as Element).setPointerCapture?.(e.pointerId); start(); }}
          onPointerUp={stop}
          onPointerCancel={stop}
          onKeyDown={onKey}
          onContextMenu={(e) => e.preventDefault()}
        >
          <svg viewBox="0 0 24 24" width="40" height="40" aria-hidden="true"><path fill="currentColor" d="M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z" /></svg>
        </button>
        <p style={{ marginTop: 16 }} aria-live="polite">
          {recording ? `Recording… ${left} s left` : `Hold to record. Up to ${MAX_SECONDS} seconds.`}
        </p>
        {hint && <p className="muted small" role="status">{hint}</p>}
        <hr />
        {take ? <AudioPlayer src={take.url} seconds={take.seconds} label="your message" variant="row" />
              : <p className="muted small">Your recording will appear here to listen to before sending.</p>}
      </div>

      <label htmlFor="from">Your name <span className="muted" style={{ fontWeight: 400 }}>(Pupper says who it&apos;s from)</span></label>
      <input id="from" type="text" maxLength={40} value={from} onChange={(e) => setFrom(e.target.value)} />

      <h2 id="when-label" style={{ color: 'var(--text)' }}>When should Pupper offer it?</h2>
      <div className="segmented" role="group" aria-labelledby="when-label">
        <button type="button" aria-pressed={policy === 'when_free'} onClick={() => setPolicy('when_free')}>When she&apos;s free</button>
        <button type="button" aria-pressed={policy === 'at_time'} onClick={() => setPolicy('at_time')}>At a set time</button>
      </div>
      {policy === 'at_time' && (
        <>
          <label htmlFor="at">Offer it at</label>
          <input id="at" type="datetime-local" value={offerAt} onChange={(e) => setOfferAt(e.target.value)} />
        </>
      )}
      <p className="muted small" style={{ marginTop: 8 }}>{name} can always say &quot;not now&quot;.</p>

      {error && <p className="error" role="alert" style={{ marginTop: 12 }}>{error}</p>}
      <div className="stack" style={{ marginTop: 28 }}>
        <button className="btn" type="button" onClick={send} disabled={!take || sending || recording}>
          {sending ? 'Sending…' : 'Send to Pupper'}
        </button>
        <button className="btn link" type="button" onClick={reRecord} disabled={!take || sending}>Re-record</button>
      </div>
    </Shell>
  );
}
