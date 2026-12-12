# Upgrade notes

- Stream page XSS fixed (Jinja2 autoescape + `tojson` for the JS string).
- Stream/download links are now HMAC-signed with an expiry (`STREAM_SECRET`, `STREAM_LINK_TTL`, default 24h). Old links stop working. New env vars are optional; the secret falls back to a key derived from BOT_TOKEN.
- `confirm_del_` and `broadcast_cancel` callbacks are admin-only.
- Group-settings buttons: fixed `str(userid) not in ADMINS` and the crash for non-members.
- Stream server: robust Range parsing, off-by-one chunk fix, no error leaks, same-origin CORS (set `CORS_ORIGIN` to allow another site), safe Content-Disposition, aborts on Telegram errors instead of sending a short file.
- Premium expiry loop: every 60s (was 1s), survives DB errors, index on `expiry_time`, fixed unclosed `<b>`.
- Procfile has a single `web` process, heroku.yml uses `web`, duplicate ping task removed.
- New neon-aurora colour theme for `web/techifybots.html`.
- Search results auto-delete after DELETE_TIME (or group setting delete_time); user's search text is kept unless DELETE_USER_QUERY=True.
