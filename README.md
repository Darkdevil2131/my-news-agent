# Top Five

Remove the old news script's daily trigger first (Apps Script > Triggers), or you get duplicate emails.

1. Push these files to a GitHub repo. Render > New > Blueprint.
   Set MAILER_SECRET to a long random string. Put any placeholder in MAILER_URL for now.
2. script.google.com > New project. Paste mailer.gs. Set SECRET (same string) and APP_URL.
3. Run `setup` once and approve. This creates the subscriber sheet and daily triggers. After a subscriber confirms, a one-time trigger sends their first digest about a minute later.
4. Deploy > New deployment > Web app. Execute as: Me. Access: Anyone. Copy the /exec URL.
5. Put that URL in MAILER_URL on Render and redeploy.
6. Subscribe with your own email on the site, confirm it, then run `sendDaily` in Apps Script.

After editing the script: Deploy > Manage deployments > edit > New version.

Local preview: `pip install -r requirements.txt && python app.py`

## Testing
- `sendTest` emails you today's tech and internship openings right away.
- `diagnose` logs the site status, triggers, quota and subscriber states. Send that log when something breaks.
- Internships are openings from the company job boards listed in agent.py.
- If a selected internship field has no openings, the site and email show the latest openings from other fields with a label.
