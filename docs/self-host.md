# Self-host Raphael

Run the core and console yourself instead of using the hosted instance. You
keep all data in your own infrastructure. Ignis, the sandbox executor, is always
run by you, in both modes.

Two ways to do it:

| Option | Use it for | Needs |
| --- | --- | --- |
| **Local** | Trying Raphael, development, a private pilot | Python 3.12+, Node 24.x, Git |
| **Your own Vercel + Supabase** | The same setup as the hosted service | A Vercel project, a Supabase project, a GitHub App |

## Option 1: local

1. Follow **Install** and **Start the core** in the [README](../README.md#getting-started).
   `python run.py` serves the agent and dispatch routes with JSON or SQLite
   storage under `.raphael-agent-data`.
2. Start the console from `frontend/` (see the [console guide](../frontend/README.md)).
   Set `VITE_RAPHAEL_DEMO=1` (with `VITE_RAPHAEL_API_URL` unset) for demo data, or set
   `RAPHAEL_DEV_API_PROXY=true` and `VITE_RAPHAEL_API_URL=/api` to talk to your
   local core.
3. Configure webhook intake, dispatch tokens and the Ignis connector with the
   [pilot installation guide](pilot-install.md). That guide uses static tokens
   rather than GitHub sign-in, which is fine for one operator.
4. Keep `RAPHAEL_PUBLISH_MODE=dry_run` until you have reviewed several runs.

## Option 2: your own Vercel and Supabase

The steps are in [docs/deploy-vercel.md](deploy-vercel.md) (maintained
separately; if it is missing from your checkout, use
[the Vercel and Supabase plan](vercel-supabase-plan-2026-11-29.md) for the design
and the [Supabase setup](../supabase/README.md) for the database). In short:

1. Create a Supabase project and apply the migrations in `supabase/migrations/`.
2. Create a GitHub App with the callback URL described in the
   [console guide](../frontend/README.md#signed-in-deployment-vercel) and
   point its webhook at your core.
3. Deploy the repository to Vercel for the core (root `vercel.json`) and the
   console (`frontend/`), then set the environment variables from
   `.env.example` and the deploy guide.
4. Run your own Ignis connector with a credential created in your console.

## Things to know

- **Bring your own LLM key.** It goes into your Ignis connector, never into core
  or Vercel environment variables.
- **Webhook secrets and tokens** belong in environment variables, never in git.
  The repository ignores `.env` files.
- **Free tiers have limits.** Vercel Hobby is for non-commercial use and has
  function time limits; Supabase free projects pause when idle.
- **You own compliance.** If you host for other people, publish your own
  privacy and terms pages; [PRIVACY.md](../PRIVACY.md) and [TERMS.md](../TERMS.md)
  describe the hosted instance only and are drafts.
- **Report security issues** privately: [SECURITY.md](../SECURITY.md).
