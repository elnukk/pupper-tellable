'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ReactNode } from 'react';
import { useFamilyState } from '@/lib/useFamily';

const TABS = [
  { href: '/', label: 'Home' },
  { href: '/library', label: 'Library' },
  { href: '/rules', label: "Grandma's rules" },
];

/** Page frame: the help banner (on every screen while a request is open) and the tab bar. */
export default function Shell({ children, tabs = true }: { children: ReactNode; tabs?: boolean }) {
  const path = usePathname();
  const { openHelp, family } = useFamilyState();
  const name = family?.grandma_name ?? 'Grandma';
  return (
    <div className="frame">
      {openHelp && path !== '/help' && (
        <Link href="/help" className="help-banner" role="alert">
          {name} asked Pupper to call for help. Open
        </Link>
      )}
      <main className="page" id="main">{children}</main>
      {tabs && (
        <nav className="tabbar" aria-label="Main">
          {TABS.map((t) => (
            <Link key={t.href} href={t.href} className={path === t.href ? 'tab active' : 'tab'} aria-current={path === t.href ? 'page' : undefined}>
              {t.label}
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}

export function Back({ href = '/' }: { href?: string }) {
  return <Link href={href} className="back">Back</Link>;
}

export function Loading() {
  return <div className="frame"><main className="page"><p className="muted" aria-live="polite">Loading…</p></main></div>;
}
