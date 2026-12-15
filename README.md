# Hackathon Radar

A daily Telegram digest of hackathon titles and their official links.

## Set up
1. Create a free key at https://app.tavily.com.
2. In Telegram, send `/newbot` to @BotFather.
3. Put both keys in `keys.env`.
4. Send any message to your bot, run `python3 radar.py --chat-id`, and add the ID to `keys.env`.

## Run
- `python3 radar.py --dry-run` prints the digest without sending it.
- `python3 radar.py` sends it.
- `python3 -m unittest` runs the tests.

Each run makes 10 general searches, 10 company searches (each company in `watch` every other day)\nand up to 3 follow-ups for news headlines: up to about 710 Tavily credits a month at one run a day.

The digest lists hackathons run by companies in your list first, then up to five others.
School-only events are left out. Each hackathon's page is read before sending:
finished ones are dropped, and ones with no readable date are marked 'date not confirmed'.

## Tune
Edit `config.json`: companies, topics, searches, official sites and minimum score.

## Run daily on GitHub
Make this folder its own private repository. Add `TAVILY_API_KEY`, `TELEGRAM_BOT_TOKEN`
and `TELEGRAM_CHAT_ID` under Settings > Secrets and variables > Actions.
