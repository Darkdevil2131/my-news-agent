# Top Five

Remove the old news script's daily trigger first (Apps Script > Triggers), or you get duplicate emails.

1. Push these files to a GitHub repo. Render > New > Blueprint.
   Set MAILER_SECRET to a long random string. Put any placeholder in MAILER_URL for now.
2. script.google.com > New project. Paste mailer.gs. Set SECRET (same string) and APP_URL.
3. Run `setup` and approve. This creates the subscriber sheet and schedules the daily email for around 7 AM India time, with an 8 AM retry for anyone not yet sent that day. It is safe to run `setup` again to update the schedule; it preserves pending welcome emails. After a subscriber confirms, a one-time trigger sends their first digest about a minute later.
4. Deploy > New deployment > Web app. Execute as: Me. Access: Anyone. Copy the /exec URL.
5. Put that URL in MAILER_URL on Render and redeploy.
6. Subscribe with your own email on the site, confirm it, then run `sendDaily` in Apps Script.

After editing the script: Deploy > Manage deployments > edit > New version.

Local preview: `pip install -r requirements.txt && python app.py`

## Testing
- `sendTest` emails you today's tech and internship openings right away.
- `diagnose` logs the site status, triggers, quota and subscriber states. Send that log when something breaks.
- The daily schedule runs independently of website visits. Apps Script may run near the scheduled minute rather than exactly on it.
- Render Free web services sleep after 15 minutes without inbound traffic; waking one can take about a minute. This hosting delay cannot be fixed by frontend changes. Use a paid, always-on instance if the site must respond immediately after idle periods.
- When a restart leaves the news cache empty, the homepage reports that feeds are loading, checks for completed results for up to 90 seconds, and reloads when data is ready.
- Internship listings are fetched from public Greenhouse, Lever, and Ashby career-board APIs. Only India-based or explicitly India-eligible remote roles posted within the last 7 days are included, and an application URL must respond over HTTPS before it is shown or emailed.
- A stale news API request starts a background refresh and responds with a temporary 503 instead of occupying a web worker; the mailer retries while the refresh runs. This works with the single Gunicorn worker configured in `render.yaml`, which keeps the in-memory cache shared by all web threads. The site and email show at most 12 internships for the selected field; if none match, they report that rather than substituting openings from another field.
