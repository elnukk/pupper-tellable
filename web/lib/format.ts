/** 161 -> "2:41" */
export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !isFinite(seconds)) return '0:00';
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** "9:12 am" */
export function clock(iso: string | null | undefined): string {
  if (!iso) return '';
  return new Date(iso)
    .toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    .replace('AM', 'am').replace('PM', 'pm');
}

/** "9:12 am" today, "Tue 9:12 am" this week, else "Nov 3, 9:12 am" */
export function when(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return clock(iso);
  const days = (now.getTime() - d.getTime()) / 86400000;
  if (days < 6) return `${d.toLocaleDateString([], { weekday: 'short' })} ${clock(iso)}`;
  return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${clock(iso)}`;
}

/** "Just now, 3:42 pm" / "5 minutes ago, 3:42 pm" */
export function ago(iso: string | null | undefined): string {
  if (!iso) return '';
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  const rel = mins < 1 ? 'Just now' : mins === 1 ? '1 minute ago' : mins < 60 ? `${mins} minutes ago` : when(iso);
  return mins < 60 ? `${rel}, ${clock(iso)}` : rel;
}

export const ONLINE_WINDOW_MS = 90_000;

export function isOnline(lastSeen: string | null | undefined): boolean {
  return !!lastSeen && Date.now() - new Date(lastSeen).getTime() < ONLINE_WINDOW_MS;
}
