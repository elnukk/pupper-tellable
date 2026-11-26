'use client';

import { FormEvent, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { supabase } from '@/lib/supabase';
import { useFamilyState } from '@/lib/useFamily';
import { Loading } from '@/components/Shell';

export default function LoginPage() {
  const state = useFamilyState();
  const router = useRouter();

  useEffect(() => {
    if (state.status === 'ready') router.replace('/');
  }, [state.status, router]);

  if (state.status === 'loading' || state.status === 'ready') return <Loading />;
  return (
    <div className="frame">
      <main className="page" id="main">
        {state.status === 'no_family' ? <Onboarding onDone={state.reload} onSignOut={state.signOut} /> : <SignIn />}
      </main>
    </div>
  );
}

function SignIn() {
  const [mode, setMode] = useState<'in' | 'up'>('in');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(''); setInfo('');
    const sb = supabase();
    if (mode === 'in') {
      const { error } = await sb.auth.signInWithPassword({ email, password });
      if (error) setError(error.message);
    } else {
      const { data, error } = await sb.auth.signUp({ email, password });
      if (error) setError(error.message);
      else if (!data.session) setInfo('Check your email to confirm the account, then sign in.');
    }
    setBusy(false);
  }

  return (
    <>
      <p className="eyebrow">Family app</p>
      <h1>Grandma&apos;s Pupper</h1>
      <p className="lede">One account for the whole family. Grandma doesn&apos;t need one: she talks to Pupper.</p>
      <form onSubmit={submit}>
        <label htmlFor="email">Email</label>
        <input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" autoComplete={mode === 'in' ? 'current-password' : 'new-password'} required minLength={8}
          value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <p className="error" role="alert" style={{ marginTop: 12 }}>{error}</p>}
        {info && <p className="muted" role="status" style={{ marginTop: 12 }}>{info}</p>}
        <div className="stack" style={{ marginTop: 20 }}>
          <button className="btn" type="submit" disabled={busy}>{mode === 'in' ? 'Sign in' : 'Create family account'}</button>
          <button className="btn link" type="button" onClick={() => { setMode(mode === 'in' ? 'up' : 'in'); setError(''); setInfo(''); }}>
            {mode === 'in' ? 'New here? Create a family account' : 'Already have an account? Sign in'}
          </button>
        </div>
      </form>
    </>
  );
}

function Onboarding({ onDone, onSignOut }: { onDone: () => Promise<void>; onSignOut: () => Promise<void> }) {
  const [name, setName] = useState('');
  const [grandma, setGrandma] = useState('Grandma');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError('');
    const { error } = await supabase().rpc('create_family', { p_name: name.trim(), p_grandma_name: grandma.trim() || 'Grandma' });
    if (error) { setError(error.message); setBusy(false); return; }
    await onDone();
  }

  return (
    <>
      <p className="eyebrow">Welcome</p>
      <h1>Set up your family</h1>
      <p className="lede">Do this together with Grandma. Pupper will ask her before anything from you reaches her.</p>
      <form onSubmit={submit}>
        <label htmlFor="family">Family name</label>
        <input id="family" type="text" required maxLength={80} placeholder="e.g. The Rivera family" value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="grandma">What Pupper calls her</label>
        <input id="grandma" type="text" maxLength={40} value={grandma} onChange={(e) => setGrandma(e.target.value)} />
        {error && <p className="error" role="alert" style={{ marginTop: 12 }}>{error}</p>}
        <div className="stack" style={{ marginTop: 20 }}>
          <button className="btn" type="submit" disabled={busy || !name.trim()}>Continue</button>
          <button className="btn link" type="button" onClick={onSignOut}>Sign out</button>
        </div>
      </form>
    </>
  );
}
