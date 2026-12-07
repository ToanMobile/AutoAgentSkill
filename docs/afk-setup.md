# Overnight AFK & Telegram Remote Approval Setup (`AAS v2.1.2`)

## 1. OS User Isolation (Recommended for Overnight Runs)
Create a dedicated non-admin macOS user `aas-afk` (System Settings → Users & Groups) so overnight tasks only have read/write access to repos explicitly cloned under `/Users/aas-afk/work/`. Never run unattended AFK against your personal `~/.ssh` or Keychain.

## 2. Telegram Approval Bot (Dedicated or Shared with `cc-switcher`)
1. **Dedicated bot (default):** Create a bot via `@BotFather`, get your numeric chat ID, and store in `~/.aas/afk.env` (`chmod 600`):
   - `AAS_TELEGRAM_BOT_TOKEN`
   - `AAS_TELEGRAM_CHAT_ID`
2. **Shared bot (with `cc-switcher`):** Keep `cc-switcher` as the sole `getUpdates` poller (avoids `409 Conflict`) and add `AAS_TELEGRAM_SHARED_BOT=1` to `~/.aas/afk.env`. `cc-switcher` writes atomic per-update callbacks to `~/.aas/afk/tg_callbacks/<update_id>.json`, updates Telegram UI immediately, and spawns `aas afk --poll-only`.

## 3. Drop Tasks into the Event Inbox
Create `~/.aas/afk/inbox/<task-id>.md`:

```markdown
repo: /Volumes/Data/Projects/Personal/Tools/AutoAgentSkill
base: main
slug: fix-edge-case
max_rounds: 3

AC-1: Describe the exact bugfix or feature requirement.
AC-2: Add unit tests covering the edge case.
```

## 4. Zero-Daemon `launchd` Schedule (`~/Library/LaunchAgents/com.aas.afk.plist`)
Run `aas afk --once` every 120 seconds (non-blocking `flock` exits `0` immediately if another tick is still active; sleeps with zero token cost when `inbox/` is empty):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.aas.afk</string>
  <key>ProgramArguments</key><array>
    <string>/Users/alex/.local/bin/aas</string><string>afk</string><string>--once</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>AAS_TELEGRAM_BOT_TOKEN</key><string>REPLACE_WITH_DEDICATED_BOT_TOKEN</string>
    <key>AAS_TELEGRAM_CHAT_ID</key><string>REPLACE_WITH_YOUR_CHAT_ID</string>
  </dict>
  <key>StartInterval</key><integer>120</integer>
  <key>StandardOutPath</key><string>/tmp/aas-afk.log</string>
  <key>StandardErrorPath</key><string>/tmp/aas-afk.log</string>
</dict></plist>
```

Load with: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.aas.afk.plist`.
When a UI task exits `3` (`NEEDS_HUMAN_VISUAL`), AAS pushes normalized `<400 KB` JPEG screenshots + `[✅ Duyệt (Tạo PR)]` / `[❌ Từ chối (Hủy)]` directly to Telegram and exits `0` immediately.
