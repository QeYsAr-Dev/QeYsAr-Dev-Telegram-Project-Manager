# Q Buttons local feature update

## Included

- Persistent per-post button configuration in `data/button_projects.json`, separate from the legacy project registry and FSM files.
- Ownership checks based on numeric Telegram user ID.
- My Projects list and per-post management screen.
- Individual button title, URL, and color edits.
- Individual button deletion; other buttons retain their values and order.
- Remote Telegram post update with local snapshot rollback when Telegram rejects the edit.
- Free capacity of 5 buttons and Premium test capacity of 10 buttons.
- Premium test allowlist through `QBUTTONS_PREMIUM_USER_IDS`; no Q Coin payment is simulated or activated.
- Color selector labels: `شفاف`, `آبی`, `سبز`, `قرمز`, with matching Telegram inline-button styles and no circle/emoji markers.
- Correctly encoded Persian and English UI translations.
- Added service, plan, capacity, and color-selector tests.

## Important constraints

- This is the local-development storage adapter. It is intentionally isolated so its persistence implementation can later be replaced for Hostless or Telegram Serverless.
- Existing `data/projects.json`, FSM files, language data, and `.env` are not modified by the update installer.
- Posts configured before this new store was enabled have no saved button definitions. The Telegram Bot API does not provide a method for reconstructing arbitrary existing inline keyboard configuration, so those posts must be rebuilt once through Q Buttons.
- Q Coin payments, wallet balance, premium purchase, and transfer are not connected.


## Reliability and dashboard update (2026-12-17)

- Switched the main dashboard to a persistent Telegram Reply Keyboard with a compact dashboard-return button for information pages.
- Added `/dashboard` as a direct recovery path.
- Added reply-keyboard language selection after onboarding.
- Documented Telegram's limitation: Reply Keyboard buttons do not support per-button style colors.
- Changed the worker poller to use 20-second long polling instead of frequent idle requests.
- Failed or unparseable updates no longer advance the poller offset; Telegram can redeliver the update rather than the bot silently acknowledging it.
- Restricted `QBUTTONS_PREMIUM_USER_IDS` to pytest execution so the local test allowlist cannot grant VIP in a deployed bot process.
- Updated dashboard and plan regression tests.

Validation in the packaging environment: Python compilation passed. The full pytest suite could not be collected because aiogram 3.34.0 is not installed in this environment and package installation is unavailable.
