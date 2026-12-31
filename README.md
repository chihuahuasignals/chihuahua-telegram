# Chihuahua Telegram

Your own build of Telegram for Android with the account limit raised (32 accounts instead of 3) plus:

- Optionally, a row at the top of the Setup tab for a group of your choice (off in every app now). Tapping it
  opens the group; joining is Telegram's own button at the bottom of the chat, so nobody is signed up
  to anything without pressing it. `config.env` sets the username and the label shown
  (`PROMO_GROUP`, `PROMO_TITLE` — the label is used as written, so it stays one tidy line whatever
  the group's real title is); empty, there is no row.
- **Add to Group**, **Copy ID** and **Ban from all my groups** in every user's profile menu (⋮).
- **Admins** in a group or channel's ⋮ menu — the full admin list in one tap, in any group you are in, not just ones you manage (Telegram only offers this through Manage Group, which needs admin rights).
- The estimated month the account was created shown next to their online status in profiles (worked out from the ID), and the user's ID on its own row below — tap it to copy. Both switchable.
- Group and channel profiles get the same ID row, under the invite link, in the form bots and the API use (`-100…` for supergroups and channels, `-…` for basic groups). Tap to copy.
- The Accounts card on the Settings tab shows each account's number under its name, with the flag of its country code (e.g. 🇸🇬 +65 8835 7983).
- Tap the phone number under your name at the top of the Settings tab to copy it (the number as shown, e.g. +44 7468 350735).
- The accounts there can be dragged into any order: hold the ≡ handle at the right of a row (or long-press the row) and move it. The order is kept and used wherever accounts are listed — the account switcher menu too. Telegram sorts accounts by the time they were added, so a new account still goes to the end.
- Tapping an account in that card switches to it and stays on the Settings tab (Telegram jumps to Chats).
- **Add Account** at the bottom of the Accounts card on the Settings tab, just above Account.
- **Sync Contacts** is unticked by default when adding an account (tick it yourself if you want it).
- The Contacts tab is a **Setup** tab instead: the settings worth touching on a freshly logged-in
  account, on one page, each changed where it stands — **Two-Step Verification**, **Devices** (every
  logged-in session, with the count on the row; this is Telegram's own Devices screen), **Terminate
  old sessions if inactive for**, **Delete my account if away for**, **Username** (opens Telegram's
  own username screen), **Birthday**, and the privacy of
  **Last Seen & Online**, **Date of Birth** and **Invites** (Everybody / My Contacts / Nobody).
  Telegram spreads these over three screens and up to four taps each. Everything but Two-Step
  Verification, Devices and Username applies the moment you pick it; exception lists you have set for a privacy
  rule are kept. The contact list is still there — a **Contacts** row at the bottom of the page, and
  on a long press of the tab.
- Every account that logs in is set once to **sessions 1 year**, **account 24 months** and
  **birthday visible to everybody**, against Telegram's 6 months, 18 months and contacts only. Once
  per account: change any of them by hand on its Setup tab afterwards and it stays changed. Accounts
  that were already logged in are left alone until **Settings → Chihuahua → New accounts → Apply to
  every account now** (which spaces the calls out), and the whole thing switches off there too.
- No **Invite Friends** list on the Contacts screen. Telegram lists everyone in the phone's own address book who is not on Telegram; this build shows only real Telegram contacts.
- The QR button on a profile's username row is grey instead of white (Telegram tints it for the title bar, so on this theme's light cards it was invisible).
- A **select-all** tick in the contact list's selection bar: long-press one contact, tap the tick and every contact of that account is selected (not just the ones on screen), then Delete. Telegram's own confirmation and undo still apply.
- The Administrators list shows one line of each admin's bio where Telegram shows "Promoted by …" (admins without a bio keep that text).
- The button row on a group profile is **Message · Mute · Admins · Recent Actions** (Telegram's Video Chat, Add Story and Leave are gone; Leave is still in the ⋮ menu). On a channel it is **Mute · Invite Links · Recent Actions** (no Live Stream or Add Story). Admin buttons only appear where you have the rights.
- Long-press a message in a group you moderate for three one-item actions, instead of Telegram's
  separate checkboxes. In every group you manage, each one first finds that sender's messages and
  reports them to Telegram for spam (the same call Telegram's own "Report spam" tick makes), then
  deletes every message *and* reaction of theirs there; they differ in what else they do:
  **Ban, wipe & report** (removes them from every group you manage, cannot rejoin) ·
  **Mute, wipe & report** (silences them — no posting, media, reactions, invites or pins — in every
  group you manage, without removing them) ·
  **Wipe & report** (clean-up only: no ban, no mute).
  Wipe runs the moment you tap it. Ban and Mute ask first, naming how many groups.
- **One-tap Mute in member lists**: long-press a member in a group's member list (in the group's
  profile, or Manage group → Members) and **Mute** sits next to Remove from group — tapped, the
  member can no longer post, react, pin, invite or edit info, for good, with no permissions screen
  and no confirmation; they stay in the group and can read. On a member who is already muted the
  same item says **Unmute**. This group only (the moderation items above cover every group);
  supergroups only, never on admins. Telegram's Send message item is gone from that menu — tapping
  a member still opens their profile.
- **Forwarding in one go**: hold a message and the bar underneath has only **Forward** (no Reply). In
  "Forward to…" a tap ticks a chat instead of picking it, so tick as many as you like and press Send —
  Telegram had this, but only after a long press. Forwards go out **without the "Forwarded from"
  header** by default, from the field panel and from the share sheet alike; the share sheet's
  long-press menu switches it back on. The picker's Send is the send: one chat or many, the
  messages leave the moment you press it (Telegram opened a single chat with the forward panel
  and waited for a second Send).
- A bot's **Menu** opens with seven commands instead of four, in smaller text.
- In group chats the sender's estimated account age next to their name (red when newer than your threshold), so throwaway spam accounts stand out without opening profiles.
- A **Chihuahua 98** colour theme (Windows 98 palette: navy title bars, grey chrome, teal chat background), applied once on first start and listed under Settings → Chat Settings; the chat list is titled "Chihuahua".
- **Settings → Chihuahua**: the Ban-wipe-report item, flag new accounts in groups (with the age threshold), notifications on/off per logged-in account (only the first account you log in starts on; every account added after it starts off), ghost mode (no read receipts, no typing indicator, stay offline), video calls start with the back camera, hide the Stories bar, hide Telegram Premium promotions, toggle the ID display.

Nothing else in Telegram is changed. Built on GitHub's servers from the official
[DrKLO/Telegram](https://github.com/DrKLO/Telegram) source (GPL v2).

## Nine apps

Every build produces **nine** APKs from the same code: `Chihuahua1-….apk` … `Chihuahua9-….apk`. The
application id differs (`com.chihuahua.messenger`, `…2`, `…3`, `…4`, `…5`, `…6`, `…7`, `…8`, `…9`), so Android treats them as separate apps and installs them side by side: 32 accounts
each, their own settings. Install any or all; they update independently from the same release. Each has its own animal on the icon — the dogs, two cats, and both dogs
together on Chihuahua 9 (Chihuahua 6 shares the kitten of 3 for now).

The **country-code apps** are named after an international dialling code and carry that country's
flag (`flags/<code>/`, made by `flags/make_flag_icons.py` from the flag-icons 7.5.0 SVGs): 1, 595,
54, 44, 62, 65, 57, 46, 237, 972, 968, 856, 852, 387, 386, 370, 358, 351, 357, 84, 66, 60, 55, 56, 31,
34, 33, 27, 49 (Germany), 420 (Czech Republic), 371 (Latvia), 372 (Estonia) and **44 #2**, a second UK app with its own id
(`com.chihuahua.c44n2`). Each one starts every login, the first and every Add Account, with its own
code in the code box (`APP<n>_DIAL_CODE`, plus `APP<n>_DIAL_COUNTRY` for codes several countries share).

There is also a plain **Chihuahua** (`com.chihuahua.clean`, `Chihuahua-….apk`): Chihuahua 1 with no group or
channel anywhere in it, and no auto-join. It is the `APP38_` block in
`config.env`; `APP<n>_PROMO_GROUP` / `APP<n>_PROMO_TITLE` override the plain promo settings per app, and left
empty they remove the row.

**No app keeps a cache.** A minute after an app leaves the screen, everything it downloaded is deleted
from the phone: photos, videos, files, voice messages, stories, stickers, profile pictures and what the
built-in browser saved (videos, files and voice messages of the last 15 minutes go in a second round).
The media stays on Telegram and downloads again when it is looked at. `ChihuahuaCleaner` does it in a
JobScheduler job, because Android freezes a closed app within seconds; it also runs by itself 2–20
minutes after an update is installed. While an app is open Telegram's own clean-up holds the cache to
1 day / 300 MB. Never touched: logins, messages of private and secret chats, drafts, unsent messages,
voice messages and stories still being made, notification sounds, and anything saved to the gallery or
Downloads. Nothing is downloaded before it is looked at either (Telegram's download queue for new
messages, reaction animations); the apps that notify still fetch the pictures their notifications show,
and keep the small profile pictures for the same reason.

The apps without notifications also **clear the saved posts of groups and channels** once an account has
more than 500 of them (`MessagesStorage.chihuahuaTrimGroups`: all but the newest post of each chat; the
gap is recorded the way Telegram's own "Clear local database" does it, so history loads from Telegram when
the chat is opened). With many accounts in busy groups those databases were far larger than the media.
These apps do not start with the phone, not even for Android's contact sync.
Chihuahua 1 and the plain Chihuahua do not do this by themselves, because a post that was deleted on
Telegram cannot be loaded again. Settings → Chihuahua → Storage → **Clean up now** does all of it at once in
any app, after asking.

All of this is checked on a real Android after every change of the code: `smoke/cache_test.py` fills an app
of each kind, in an emulator without internet, with made-up accounts, downloads and thousands of posts, and
looks what is left after leaving it, after an update, while groups are being joined and after a restart
(results on the branches `smoke-status` and `smoke-status-two`).

Every APK is **universal** (`arm64-v8a` + `x86_64`): the one file installs on a phone and on a PC
Android emulator (BlueStacks-style), and updates over either. `BUILD_ABI` in `config.env` controls
this — set it back to `arm64-v8a` alone for smaller, phone-only APKs. To run the apps on a Windows
PC, see [`pc/`](pc/): Android Studio's own emulator, a desktop shortcut, and one PowerShell line
that installs all nine.

`config.env` gives every app after the first a block of `APP<n>_` settings, and any of them
overrides the plain setting for that app alone; anything the block does not mention stays the same
as app one. That is the whole mechanism, so a new app is a block of a few lines plus an icon folder.
The per-app switches are `PROMPT_2FA` (offer Two-Step Verification after a login), `PROMPT_CHANNEL`
(offer to create a channel after a login — "Create" opens Telegram's own New Channel screen; asked
once per account), `INVITES_NOBODY` (each login sets Invites to Nobody, so no one can add the
account to groups or channels; accounts logged in before the app had it get it once at the next
start — Chihuahua 9 only), `AUTO_JOIN` (the groups a new login joins, muted) and `NOTIFICATIONS`.

**Only Chihuahua 1 notifies.** Every other app is built with `APP<n>_NOTIFICATIONS=false`, which
means no notification, sound or badge for any account, ever: the app's own notification code is
switched off for every account, Telegram's "enable notifications" prompt never appears, and the
app does not even request Android's notification permission, so from Android 13 the system itself
drops anything else it could post (download progress, the keep-alive service's ongoing notice,
incoming-call alerts). To make another app notify, set its `APP<n>_NOTIFICATIONS=true` (the plain
`NOTIFICATIONS=true` is what Chihuahua 1 uses).

An app without notifications **does nothing while it is closed** (`ChihuahuaBackground`). Its accounts are
connected while it is open and let go a few seconds after it leaves the screen; only new logins that are
still joining their groups, and messages or files on their way, are finished first. It does not start with
the phone. If it has not been opened for a month its accounts connect once, so no login expires. Until
December 2026 these apps stayed connected for every account around the clock, which stored every post of
every group once per account and was most of the load on a phone with many of them. Settings → Chihuahua →
**Keep every account connected** (off) brings that back for one app.

**Chihuahua 2** to **Chihuahua 8** (the same app under further names and icons, so more phone-fulls
of accounts can run it) use it for two things Chihuahua 1 does not do:

- After a login it offers to set up **Two-Step Verification** (once per account — answer either way
  and it does not come back, and it never asks for an account that already has a password).
- A newly logged-in account **joins the groups and channels in `APP3_AUTO_JOIN`, muted**. Joining is
  paced — one group every six seconds, one account at a time, marked done per account and group so
  nothing is tried twice and a restart carries on where it stopped. A Telegram rate limit parks that
  account until the app is started again rather than being retried into a harder limit.
  **Settings → Chihuahua → New accounts** shows how many are left and taps to resume. Clear
  `APP3_AUTO_JOIN` (or any other app's `APP<n>_AUTO_JOIN`) and that app joins nothing.

**Chihuahua 9** is Chihuahua 3 without the Two-Step Verification offer: after a login it offers to
**create a channel** instead, and it auto-joins its own, shorter list (`APP9_AUTO_JOIN`).

  Worth knowing before you use it: many accounts on one phone joining the same list of groups is the
  shape Telegram's anti-spam is built to notice, whatever the accounts are for. The pacing helps; it
  is not a guarantee.

## Get the APK

1. Open the **Actions** tab. A yellow dot = building (1–3 hours), green tick = done, red cross = failed.
2. Since 19 Dec 2026 the **Releases** page only holds locked copies (`.apk.locked`): each APK is
   encrypted with a fresh AES-256 key, and that key with the public key in `.github/apk-lock.pub.pem`
   (RSA-OAEP, the first 512 bytes of the file). The private half is not on GitHub; the APKs are
   delivered directly. Builds before that date are plain `.apk` files.
3. Android will ask to allow installs from wherever the APK was opened — allow it once.

Updates install over the old version and keep all your logins, because every build is signed with the same key.

## First-time setup (once)

Repository **Settings → Secrets and variables → Actions → New repository secret**, four times:

| Name | Value |
|---|---|
| `TG_API_ID` | your api_id from https://my.telegram.org |
| `TG_API_HASH` | your api_hash from https://my.telegram.org |
| `KEYSTORE_BASE64` | contents of `keystore-base64.txt` (the signing key, one long line) |
| `KEYSTORE_PASSWORD` | contents of `keystore-password.txt` |
| `ACTIVATION_CODE` | optional. A long passphrase; once set, every install asks for it once before it can be used. |

Keep `chihuahua-release.jks` and its password somewhere safe. Lose them and future builds
cannot update the installed app — you would have to uninstall and log in again.

## Keep it private

Make the repository **private** (Settings → General → Danger Zone → Change visibility) so only you can download
the APKs; builds then take ~45 minutes instead of ~22 and use your 2,000 free Actions minutes per month.
Add the `ACTIVATION_CODE` secret so that even a copied APK is useless without the code.

## Change something

Edit `config.env` on GitHub (pencil icon), commit, and a new build starts automatically.

- `APP_NAME` — the name under the icon.
- `MAX_ACCOUNTS` — the account cap (32).
- `TELEGRAM_COMMIT` — which Telegram version to build. To update to a newer Telegram, put the newest
  commit id from https://github.com/DrKLO/Telegram/commits/master here. If Telegram moved things
  around, the build fails with a clear "anchor found 0x" message in `customize.py` — that needs a small fix.
- `icons/`, `icons2/` … `icons5/`, `icons7/` … `icons9/` — the launcher icons: each animal inside a
  chat bubble on the theme's navy-to-blue. `icons/source/make_icons_v3.py one|two|three|four|five|seven|eight|nine`
  regenerates a set from that animal's background-removed photo (`cutout_u2net.png`,
  `cutout2_u2net.png`, `cutout3_u2net.png`, `cutout4_sam.png`, `cutout5_u2net.png`,
  `cutout7_u2net.png`, `cutout8_u2net.png`, `cutout9_u2net.png` — the last five made by
  `cutout4_sam.py`, which levels the sleeping dog's head and gives it a neck, `cutout5_u2net.py`,
  `cutout7_u2net.py`, which keeps only the grey tabby's head, levels it and gives it a neck too,
  `cutout8_u2net.py`, and `cutout9_u2net.py`, which fills the pillow between the two dogs' chests) — scale, framing and where the ears may cross the
  rim are per-animal settings in its `PROFILES` table.
  `make_desktop_icons.py` builds the Windows set from dog one; the older sunset-sticker design is
  still there as `make_icons_v2.py`.

You can also press **Actions → Build Android APK → Run workflow** to rebuild without changing anything.

## After installing

- **Notifications (Chihuahua 1 and the plain Chihuahua; the other apps never notify, see above).**
  These apps do not use Google push (that would take a Firebase project of our own, with its key
  registered at my.telegram.org), so notifications come from Telegram's own background ("push")
  connection, one per account. Only the accounts switched on under Settings → Chihuahua →
  Notifications are kept connected, whichever slot they are in, and also when the app is started by
  the phone (Telegram asks the first account's setting for all of them). Telegram's keep-alive service is a plain background service that Android 8+ stops
  a minute after the app leaves the screen; here it is a real foreground service, declared
  `specialUse` so Android 15's six-hour daily cap on `dataSync` services does not apply.
  A sleeping phone breaks Telegram's chain in two places: tgnet's 3-minute check-ins stop with the
  processor, so Telegram drops the connection, and the job meant to keep the phone awake while news
  is fetched is held back while it dozes. So `ChihuahuaKeepAlive` wakes the phone every 3 minutes
  with an exact alarm allowed while dozing (`USE_EXACT_ALARM`), has every notifying account check
  in and waits for Telegram's answer (starting a connection again when there is none), restarts
  the connections at once when the network changes, keeps the phone awake 20 s when Telegram
  signals news, and starts again after a restart or an update. The same check also opens the
  account's main connection for a moment and asks Telegram what is new, so a signal that never came
  costs minutes and not the message. A message found that way, although Telegram answers on the
  connection for signals, has the account registered for them again; the second in a row also holds
  its main connection open in the background, which brings messages at once without signals but costs
  battery on a busy account (12 hours, longer each time it goes on). tgnet asks Telegram to keep a
  quiet push connection 15 minutes instead of 7 (Android may space the wake-ups 9 minutes apart in
  deep sleep), starts it as soon as the daily key has changed, and goes back to the registered
  session if it left it. The service's ongoing notification is a status line read from tgnet itself —
  "Connected — notifications are working" or "Not connected to Telegram — reconnecting" — and
  Settings → Chihuahua → **Notification check** shows every link: service, permission, battery,
  exact wake-ups, last and next check, network, and per account the connection, Telegram's last
  answer, the last news, the last notification shown and the reconnects. It has a test
  notification button. When a notification is late, a screenshot of that page says which link broke.
  Opening the app says so when a switch keeps notifications from showing (the phone's own, no
  account switched on, Telegram's "all accounts" or "private chats" switch, a restricted battery),
  and **Fix it** puts it right or opens the phone's screen for it. `.github/scripts/notify_test.py`
  checks all of this in an emulator against a stand-in for Telegram's servers, without any account
  (results on the branches `smoke-notify-36` and `smoke-notify-35`).
- Android must also be told not to sleep the app. Settings → Chihuahua → Notifications offers
  **Stop Android sleeping the app** (the battery-optimisation exemption). On Samsung also check
  Settings → Battery → **Background usage limits** and remove the app from Sleeping/Deep sleeping
  apps; on Xiaomi/Redmi turn on **Autostart**. Locking the app in Recents helps on both.
- Log-in codes for a third-party app are usually delivered to your existing Telegram session, not by SMS.
  Keep each account logged in on the official app the first time you add it here.
- Telegram's anti-spam runs on their servers. Many accounts on one phone doing marketing-like
  things get restricted no matter which app is used.

## Windows desktop

`.github/workflows/build-windows.yml` builds Telegram Desktop 7.1.5 (x64, Release) with the same name, icon
and 32-account limit, from `desktop/customize_desktop.py`. The third-party libraries (Debug and Release —
a Release app cannot link against the Debug-only libraries Telegram's own CI builds) take ~2-3 hours to
compile the first time and are then cached; a run that compiled them stops there and automatically starts
a second run, which produces the app from the cached libraries in ~1-2 hours.
Releases are tagged `desktop-v…`; unzip and run the .exe. It is portable: on Windows, Telegram Desktop
keeps its data in a `tdata` folder **next to the .exe** whenever that folder is writable, and falls back
to `%APPDATA%\<app name>` only when it is not (Program Files, say). So to update, unzip the new .exe into
the same folder as the old one, beside `tdata`, and run it — logins carry over. The app's name is not
part of that path, so renaming the app changes nothing for an install that runs this way.

The desktop build has the name, icon, 32-account limit and the same three moderation items on a
message's right-click menu — **Ban, wipe & report**, **Mute, wipe & report**, **Wipe & report** —
with the same behaviour as on the phone: in every group you manage, find the sender's messages,
report them for spam, then delete every message and reaction of theirs; Wipe runs at once, Ban and
Mute ask first. Right-click a member in a group's member list and **Mute** / **Unmute** sits next to
Remove from group, applied the moment it is clicked, as on the phone. The account rows in the ☰ menu and in Settings show each account's calling code
after the name (Quah Kee · +65). It also shows two extra rows in a
user's profile: **ID** (right-click → Copy ID) and **Account created** (the month estimated from
that ID), and group and channel profiles get the same **ID** row above the description, in the
`-100…` / `-…` form the phone shows. Both apps read the same anchor table out of `patches/ChihuahuaConfig.java`, so their
estimates cannot drift apart (`customize_desktop.py` generates `Telegram/SourceFiles/chihuahua_age.h`
from it). In group chats a sender under three months old gets ` · new` or ` · 2mo` after their name —
plain, not red, and shown only for new accounts, so the badge appearing at all is the warning.
**Admins** is in a group or channel's ⋮ menu here too. A big group's title bar **and its profile panel** show **members, online** as the phone does — Telegram Desktop only counted online among the ~200 members it had loaded, so above that size both showed the member count alone; this build asks `messages.getOnlines`, the one-int call the phone makes, at most once a minute per group. Scrolling through a busy group no longer stalls on the wheel: history is fetched 100 messages at a time, 6 screens ahead, instead of 50 and 3. In Settings, a left click on your phone number copies it (the right-click menu still has Copy Phone Number). Videos play louder: the player's volume slider goes up to 2× (+6 dB) on a gentler curve (stock Telegram Desktop cubes the slider, so its default 90% plays at 73% and 50% at 12.5%), and OpenAL's output limiter is on so a boosted loud video is limited instead of clipping. It keeps no cache from one run to the next: the image and media caches of every account are emptied when the app starts, and hold 200 MB per account at most while it runs (Telegram Desktop: 2 GB per account, for a month); limits you change under Settings → Manage local storage are kept. The Android app is Java and the desktop app is
C++/Qt, so nothing ports across: every feature is written twice. Still only on Android:
Settings → Chihuahua, so on desktop the age threshold is fixed at three months and every feature is
always on. Two Android features have no desktop equivalent and never will — the
back-camera default (no camera) and the notification keep-alive service (a desktop app holds its
own connection). `desktop/theme/ChihuahuaTelegram98.tdesktop-theme` is the Windows 98 palette for desktop —
in the app: Settings → Chat Settings → Choose theme → **Load from file**. Regenerate it with
`desktop/theme/make_desktop_theme.py <tdesktop>/Telegram/Resources/day-blue.tdesktop-theme`.
Keep the repository public while Windows builds are running: Windows minutes count double against the
2,000 free minutes of a private repository, and private repositories get slower runners.

## Files

- `.github/workflows/build-android.yml` — the build recipe GitHub runs.
- `customize.py` — the changes applied to Telegram's source (account limit, name, package, icon, API keys).
- `desktop/customize_desktop.py` — the same idea for Telegram Desktop; `icons/desktop/` its icons; `desktop/patch_prepare.py` drops the crash-report symbol tool (needs ATL) from the library recipe.
- `config.env` — the settings above.
- `icons/` — launcher icons.
