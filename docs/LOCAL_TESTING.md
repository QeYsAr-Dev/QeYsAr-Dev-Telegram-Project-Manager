# Q Buttons local testing

## Plans

The default plan is Free (up to 5 buttons). Premium capacity can be enabled by `QBUTTONS_PREMIUM_USER_IDS` only while pytest is executing. The allowlist is ignored in normal bot processes and must never be treated as a payment or VIP activation mechanism.

PowerShell example for the current terminal session:

```powershell
$env:QBUTTONS_PREMIUM_USER_IDS = "YOUR_NUMERIC_TELEGRAM_USER_ID"
python -m bot.main
```

Multiple IDs can be separated with commas. Remove the variable to return those IDs to the Free plan. The test allowlist is not available when the bot runs normally. It is not a Q Coin payment integration and must not be used as proof of purchase.

## Local button storage

New custom-button configurations are saved in `data/button_projects.json`. This file is separate from the legacy `data/projects.json` registry and the persistent FSM files. It is generated automatically when the first custom-button project is saved.

Older posts that were updated before this store existed cannot have their existing button definitions reconstructed through the Telegram Bot API. Rebuild their buttons once through Q Buttons so their configurations are saved and manageable.

## Permissions

The bot must be an administrator in the target channel and must have permission to edit channel posts. Q Coin wallet, purchase, and transfer operations remain disconnected.
