# AppTracker — TODO / future work

## Done: research agent (enrich applications from the web)

Implemented: **Research this listing** on the application page fetches the
saved or pasted listing URL (SSRF-guarded, 2 MB cap, rate-limited, cached 24h),
extracts fields with the LLM parser, and shows a per-field preview to apply.
Only empty/placeholder fields are proposed unless the user opts into
overwriting. It runs on demand only, never on the email sync path.

Possible follow-ups:

- Discover listing URLs (careers page / Greenhouse / Lever / Workday search)
  when none is known; today only known or pasted URLs are fetched.
- JS-rendered pages (e.g. some Workday sites) may yield little text without
  JSON-LD; a headless fetch could help.

## Other backlog

- Interview calendar (.ics) export
- Resume-tailoring suggestions per listing
- Slack/Discord notifications
- Optional auth for hosted deployments
