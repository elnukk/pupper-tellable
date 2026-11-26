# Tellable family app (Next.js)

The family side of Tellable: send voice messages, ask questions, listen to
Grandma's stories and replies, set Grandma's rules, answer help requests.
Client-side only; Supabase Row Level Security is the security boundary.

## Run locally

```bash
cp .env.example .env.local   # fill in your Supabase URL and publishable key
npm install
npm run dev                  # http://localhost:3000
```

The microphone needs a secure context: `localhost` works, a LAN IP over plain
http does not (use the Vercel URL on a phone).

## Environment

| Variable | Where to find it |
| --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | Supabase: Project Settings, API |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Same page: the publishable (or legacy anon) key |

Never put the service-role key in this app.

## Deploy on Vercel

1. Import the repository in Vercel.
2. Root Directory: `web`. Framework preset: Next.js (detected).
3. Add the two environment variables above (Production and Preview).
4. Deploy. In Supabase, Authentication, URL Configuration: set the Site URL to
   the Vercel URL so confirmation emails link back to the app.

## Screens

`/` Home, `/send` Send a voice message, `/library` Story library,
`/questions` Ask Grandma a question, `/rules` Grandma's rules, `/help` Help
request, `/login` sign in and family setup.
