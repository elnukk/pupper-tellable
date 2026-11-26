'use client';

import { ReactNode } from 'react';
import { FamilyProvider } from '@/lib/useFamily';

export default function Providers({ children }: { children: ReactNode }) {
  return <FamilyProvider>{children}</FamilyProvider>;
}
