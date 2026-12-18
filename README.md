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

Create a `.env` file in the project folder:

```
GEMINI_API_KEY=...          # required
ACCESS_CODE=...             # required by the Streamlit app
GMAIL_ADDRESS=...           # optional: to send emails
GMAIL_APP_PASSWORD=...      # optional: a Gmail app password, not the normal password
GEMINI_MODEL=gemini-3.5-flash-lite   # optional
```

## Run

```bash
streamlit run app.py                               # the app
python agent.py --sources "BBC,Al Jazeera,TRT World,CGTN"   # one briefing from the command line
python daily.py --dry-run                          # morning run without sending emails
```

A briefing usually takes 1–4 minutes. Fetched news is cached in `data/` for the day, and briefings and agent logs are written to `output/`.
