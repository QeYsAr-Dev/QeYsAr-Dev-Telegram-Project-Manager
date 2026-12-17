# Q Buttons Inline Dashboard

- The main dashboard uses a compact two-column Telegram Inline Keyboard attached to one bot message.
- Create is the only green dashboard action. Red is reserved for destructive actions such as confirming deletion. Closing the dashboard uses a neutral style because it does not delete user data.
- Settings is the single entry point for language selection; the duplicate dashboard language shortcut has been removed.
- Analytics, Q Coin, and transaction history remain visible but are clearly marked as coming soon until their backend integrations are available.
- Dashboard pages are edited in place. Close Panel replaces the dashboard with a single Reopen button; reopening edits that same message back to the full dashboard.
- The first dashboard shown after upgrading removes the previous persistent Reply Keyboard and attaches the inline menu to the same newly sent message.
- `/dashboard` remains available to reopen the dashboard. `/start` displays the dashboard or first-run language selection.
- Telegram button styles apply to inline buttons; they cannot color Reply Keyboard buttons.
- Builder and project-management flows continue to use inline keyboards. Color choices are presented in a compact two-column layout.
