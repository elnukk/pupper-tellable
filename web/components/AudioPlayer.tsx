'use client';

import { useEffect, useRef, useState } from 'react';
import { signedAudioUrl } from '@/lib/supabase';
import { duration as fmt } from '@/lib/format';

interface Props {
  /** A Storage path (fetched as a signed URL on first play) ... */
  path?: string | null;
  /** ... or a local blob URL (a recording not yet sent). */
  src?: string | null;
  label: string;           // what is played, for screen readers: "Grandma's reply"
  seconds?: number | null; // known length, shown before the audio loads
  variant?: 'round' | 'row';
  onPlay?: () => void;
}

/** A play/pause button; the "row" variant adds a progress bar and the time. */
export default function AudioPlayer({ path, src, label, seconds, variant = 'round', onPlay }: Props) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [len, setLen] = useState(seconds ?? 0);
  const [error, setError] = useState('');

  useEffect(() => {
    // A new recording: start over.
    audio.current?.pause();
    audio.current = null;
    setPlaying(false); setPos(0); setLen(seconds ?? 0); setError('');
  }, [path, src, seconds]);

  useEffect(() => () => { audio.current?.pause(); }, []);

  async function toggle() {
    if (playing && audio.current) { audio.current.pause(); return; }
    setError('');
    if (!audio.current) {
      const url = src ?? (path ? await signedAudioUrl(path) : null);
      if (!url) { setError('Could not load the recording.'); return; }
      const a = new Audio(url);
      a.onplay = () => setPlaying(true);
      a.onpause = () => setPlaying(false);
      a.onended = () => { setPlaying(false); setPos(0); };
      a.ontimeupdate = () => setPos(a.currentTime);
      a.onloadedmetadata = () => { if (isFinite(a.duration)) setLen(a.duration); };
      a.onerror = () => { setPlaying(false); setError('This recording could not be played on this device.'); };
      audio.current = a;
    }
    try {
      await audio.current.play();
      onPlay?.();
    } catch {
      setError('Could not play the recording.');
    }
  }

  const button = (
    <button type="button" className="play" onClick={toggle} aria-label={`${playing ? 'Pause' : 'Play'} ${label}`}>
      {playing ? (
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="6" y="5" width="4" height="14" fill="currentColor" /><rect x="14" y="5" width="4" height="14" fill="currentColor" /></svg>
      ) : (
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor" /></svg>
      )}
    </button>
  );

  if (variant === 'round') {
    return (
      <span className="player-round">
        {button}
        {error && <span className="error small" role="alert">{error}</span>}
      </span>
    );
  }
  const pct = len > 0 ? Math.min(100, (pos / len) * 100) : 0;
  return (
    <div className="player-row">
      {button}
      <div className="bar" role="progressbar" aria-label={`${label} progress`} aria-valuemin={0} aria-valuemax={Math.round(len)} aria-valuenow={Math.round(pos)}>
        <div className="bar-fill" style={{ width: `${pct}%` }} />
      </div>
      <span className="muted tabular">{fmt(playing || pos ? pos : len)}</span>
      {error && <p className="error small" role="alert">{error}</p>}
    </div>
  );
}
