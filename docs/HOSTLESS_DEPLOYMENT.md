# Q Buttons - Hostless Deployment

## Workload type

Create a **Standalone Worker**, not a web App.

Q Buttons runs a long-lived Telegram polling process and does not expose an HTTP server.

## Source

- Git provider: GitHub
- Repository: `QeYsAr-Dev/QeYsAr-Dev-Telegram-Project-Manager`
- Branch: `main`
- Build system: Docker
- Dockerfile: `Dockerfile`
- Start command: `python -m bot.main`
- Replicas: exactly `1`

Do not run a local copy and the Hostless copy at the same time. Telegram getUpdates polling must have one active consumer.

## Persistent storage

Attach one persistent disk to the Worker.

Mount path:

`/app/data`

The application uses relative `data/` paths from `/app`. The mounted disk must contain the data files before the production worker starts.

The Hostless root filesystem is read-only. Files outside the persistent disk, `/tmp`, `/root`, and `/app/.cache` do not survive a restart.

## Data files to migrate

Keep these files private and transfer them to `/app/data` through a secure method:

- `projects.json`
- `button_projects.json`
- `post_quota.json`
- `post_quota.json.lock` (if present)
- `user_languages.json`
- `fsm.json`
- `states.json` (if present)
- `poller_offset.json` (if present)

Do not add these files to GitHub.

Do not start the production Worker with an empty data disk until the existing user data has been migrated and verified.

## Environment variables

Configure these in Hostless Environment Variables. Do not put secret values in GitHub.

- `BOT_TOKEN`
- `CHANNEL_ID=@QeYsAr_Dev`
- `GITHUB_API_URL=https://api.github.com`
- `TELEGRAM_RELAY_URL`
- `TELEGRAM_RELAY_KEY`

The `TELEGRAM_RELAY_KEY` must match the `RELAY_KEY` secret configured in the Cloudflare Worker.

The Cloudflare Worker is only a Telegram API relay. It does not host the Python process.

## Required channel membership

The current source requires membership in every channel listed in `REQUIRED_CHANNELS` in `src/bot/services/force_join.py`.

The bot must be able to check each required channel with `getChatMember`.

## Runtime rules

- Keep one replica.
- Keep the `/app/data` disk attached.
- Use the Dockerfile CMD or `python -m bot.main`.
- Check Worker Logs after deployment.
- Confirm the log says `Q Buttons worker poller started`.
- Confirm the bot responds to `/start` and `/dashboard`.
- Confirm project data remains present after a Worker restart.

## Local Docker

`docker-compose.yml` uses the named volume `qbuttons-data` mounted at `/app/data`.

This preserves local Docker data across container recreation. It is separate from Hostless storage.
