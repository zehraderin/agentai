# Daily News Briefing

A news agent built with Gemini. It reads today's articles from international news sources, groups the articles that report on the same event, and writes a short English briefing that compares how each source covers the main events.

The user picks 4 sources in a Streamlit app. The briefing is shown on the page and can be sent by email. Users can also subscribe to get a briefing every morning.

## How it works

1. **Fetch** ([fetch_news.py](fetch_news.py)): collects the last 24 hours of articles from the sources in [sources.py](sources.py) (RSS feeds and one sitemap).
2. **Group** ([clustering.py](clustering.py)): one Gemini call groups the articles that report on the same event.
3. **Editor agent** ([agent.py](agent.py)): a tool-using Gemini agent picks the main events, fixes grouping mistakes, reads the full articles and compares the sources. It submits its draft with `submit_digest`. If the draft breaks a rule, the agent gets a list of errors and fixes them.
4. **Output** ([email_format.py](email_format.py), [send_email.py](send_email.py)): the briefing is rendered as HTML and plain text and sent with Gmail.

[daily.py](daily.py) sends the morning briefing to subscribers. Subscribers are stored in a local `subscribers.json` file ([subscribers.py](subscribers.py)).

## Setup

Requires Python 3.10 or newer.

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your own values:

```bash
cp .env.example .env
```

## Run

```bash
streamlit run app.py                               # the app
python agent.py --sources "BBC,Al Jazeera,TRT World,CGTN"   # one briefing from the command line
python daily.py --dry-run                          # morning run without sending emails
```

A briefing usually takes 1–4 minutes. Fetched news is cached in `data/` for the day, and briefings and agent logs are written to `output/`.

## Accounts (optional)

The news frontend ([frontend.py](frontend.py)) works without an account: categories and sources are kept for the current session. With Supabase configured, users can sign up, log in, and their preferences are saved to their account ([auth.py](auth.py)).

1. Create a free project at [supabase.com](https://supabase.com).
2. In Authentication > Sign In / Providers > User Signups, turn off **Confirm email** (otherwise every new user must confirm by email first).
3. In the SQL Editor, run:

```sql
create table user_preferences (
  user_id uuid primary key references auth.users on delete cascade,
  categories text[] not null,
  sources text[] not null
);
alter table user_preferences enable row level security;
create policy "own row" on user_preferences
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);
grant select, insert, update, delete on public.user_preferences to authenticated;
```

4. In Project Settings > API Keys, copy the Project URL and the **publishable** key (never the secret key) into `.env`:

```
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_ANON_KEY=sb_publishable_...
```

5. Run the frontend:

```bash
streamlit run frontend.py
```

If the two Supabase values are missing, the Account button shows that accounts are not configured and the app keeps working without login.
