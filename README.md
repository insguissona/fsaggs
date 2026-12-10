# Fortnite Island Alerts

Get an alert on your phone (and Discord) when any of your Fortnite islands goes above a player threshold, so you never miss a peak.

- Uses Epic's public Fortnite Data API (no API key needed).
- Finds every island of a creator automatically (set `CREATOR` in the script).
- Runs for free on GitHub Actions, triggered every 5 minutes by cron-job.org. Your PC can be off.
- Sends a phone notification with [ntfy](https://ntfy.sh) and, optionally, a Discord embed.

## Setup

1. Put these files in a **public** repository: `fortnite_alerta_nube.py` and `.github/workflows/alerta.yml`.
2. In **Settings → Secrets and variables → Actions**, create:
   - `NTFY_TOPIC` – a long, unique topic name (also subscribe to it in the ntfy phone app)
   - `DISCORD_WEBHOOK` – optional, a Discord webhook URL
3. Edit `CREATOR` and `THRESHOLD` at the top of `fortnite_alerta_nube.py`.
4. Run the workflow once from the **Actions** tab.
5. (Recommended) GitHub often delays or skips scheduled runs. Use cron-job.org to call
   `POST https://api.github.com/repos/<user>/<repo>/actions/workflows/alerta.yml/dispatches`
   every 5 minutes with a fine-grained token (Actions: read and write) and the body `{"ref":"main"}`.

## Notes

- Epic only reports data for islands with at least 5 players in that minute.
- The script checks the peak of the last 45 minutes, so short spikes are not missed.
- Never publish your ntfy topic, Discord webhook or GitHub token in the repo.
