# Global Brief

A news app with a Gemini editor agent. Every morning the agent reads the day's articles from ten international news sources, groups the articles that report on the same event, and builds a front page: a headline, a short summary, a category and an importance score for each of the day's 30–40 stories, with links to every source that covered it.

In the app, readers browse the day's stories by category (World, Business, Technology, Science, Health). "Compare perspectives" shows how each of the reader's chosen sources reports a story.

## How it works

1. **Fetch** ([fetch_news.py](fetch_news.py)): collects the last 24 hours of articles and their images from the feeds in [sources.py](sources.py) (RSS feeds per category, and one sitemap).
2. **Group** ([clustering.py](clustering.py)): one Gemini call groups the articles that report on the same event. The same number of articles is sent from every source, so no single outlet dominates.
3. **Editor agent** ([agent.py](agent.py)): a tool-using Gemini agent fixes grouping mistakes, finds missed coverage, picks the day's stories and writes the headline, summary, category and importance of each. It submits the front page with `submit_front_page`. If it breaks a rule (number of stories, categories, 2–3 sentence summaries, importance 4–5 needs sources from at least two countries…), the agent gets a list of errors and fixes them.
4. **Front page** (`output/front_page.json`): checked against the JSON format the app expects, then written. Sources and links on each card come from the grouping, not from the model.
5. **Compare** (`compare()` in [agent.py](agent.py)): runs only when a reader asks. It reads the full text of the chosen sources' articles and asks Gemini how each one reports the event.

[daily.py](daily.py) runs steps 1–4 and removes files older than 7 days.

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

Run these from the project folder:

```bash
python daily.py              # build today's front page (usually 2–5 minutes)
streamlit run frontend.py    # the app
```

Without `output/front_page.json` the app shows the demo data in [sample_front_page.json](sample_front_page.json). Fetched news and the grouping are cached in `data/` for the day; `python daily.py --refresh` fetches the news again. The agent log is written to `output/`.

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
