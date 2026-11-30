# Daily News Reels — AI & Tech (Phase 1)

Every morning this module, by itself:

1. Reads Google News and 12 tech news websites and picks the **5 most covered stories**
   (a story needs at least 2 different outlets, so single-source rumours are skipped).
2. Uses **Gemini (free)** to write 6 Hinglish scripts: 1 roundup reel of all 5 stories + 1 reel per story,
   each with an Instagram caption and hashtags. Facts come only from the news articles.
3. Records a **male Hindi voiceover** (Azure, free tier; Kokoro is the automatic backup).
4. Draws **6 animated 9:16 videos** (1080×1920, 30 fps) with captions, icons, numbers and music.
5. Sends everything to your **Telegram** by about 6–7 AM, plus a daily report with sources.
6. Sends a **reminder with the video and caption** before each posting time:

| Time (IST) | Video |
|---|---|
| 8:00 AM | Roundup (all 5 stories) |
| 9:00 AM | Story #1 (top story) |
| 12:30 PM | Story #2 |
| 3:30 PM | Story #3 |
| 6:30 PM | Story #4 |
| 9:00 PM | Story #5 |

Everything runs free on **GitHub Actions**. Nothing runs on your computer.

---

## One-time setup (about 30 minutes)

Use **anshchaudhary574@gmail.com** for every account below (except Telegram).

### Step 1 — GitHub
1. Sign up at **github.com** with the Gmail.
2. Click **+ → New repository**. Name: `news-reels`. Choose **Public** (free unlimited minutes). Click **Create repository**.
3. On the new repo page click **uploading an existing file**. Unzip `news-reels.zip` on your computer and
   drag **all files and folders inside it** into the page (including the `.github` folder — on a Mac press
   `Cmd + Shift + .` in Finder to see it). Click **Commit changes**.
4. Check that the repo shows a `.github/workflows` folder. If not, upload that folder again.

### Step 2 — Gemini key (free)
1. Open **aistudio.google.com** and sign in with the Gmail.
2. Click **Get API key → Create API key**. Copy it.

### Step 3 — Azure Speech key (free F0 tier)
1. Open **portal.azure.com** and sign up with the Gmail (Azure may ask for a card to verify you; the
   F0 tier does not charge).
2. Search **Speech services** → **Create**.
   - Region: **Central India**
   - Pricing tier: **Free F0**
3. When it is created, open it → **Keys and Endpoint** → copy **Key 1**.
4. If you chose a region other than Central India, note its short name (for example `eastus`) for Step 5.

### Step 4 — Telegram bot
1. In Telegram search **@BotFather** → send `/newbot` → give a name and a username ending in `bot`.
2. Copy the **token** it gives you.
3. Open your new bot, press **Start** and send `hi` (this lets the bot find your chat).

### Step 5 — Put the keys in GitHub (kept secret, never visible)
Repo → **Settings → Secrets and variables → Actions → New repository secret**. Add:

| Name | Value |
|---|---|
| `GEMINI_API_KEY` | key from Step 2 |
| `AZURE_SPEECH_KEY` | key from Step 3 |
| `TELEGRAM_BOT_TOKEN` | token from Step 4 |

Only if your Azure region is not Central India: open the **Variables** tab → **New repository variable**
→ name `AZURE_SPEECH_REGION`, value e.g. `eastus`.

### Step 6 — Check everything works
1. Open the **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Check setup → Run workflow → Run workflow**.
3. Open the run → **check** → **Test keys**. You should see ✅ for Gemini, Azure and Telegram, and the line
   `Telegram chat id: 123456789`. You also get a "connected" message on Telegram.
4. Add one more secret: `TELEGRAM_CHAT_ID` = that number.

### Step 7 — First run
1. **Actions → Daily news reels → Run workflow**, tick **Test with saved sample scripts** → Run.
   In ~10 minutes 2 sample videos arrive on Telegram (look/voice test only — don't post these).
2. Run it again **without** the tick. This is a real run with today's news: 6 videos + captions + report
   in ~15–20 minutes.
3. From tomorrow it runs by itself at **5:17 AM IST**.

---

## Changing things
Open `config/ai_tech.yaml` in GitHub (pencil icon to edit, then **Commit changes**):

- `handle:` — your Instagram handle (shown on every video). Change after you create the account.
- `feeds:` / `google_news:` — news sources.
- `theme:` — colours.
- `voice:` — Azure voice name and speed.
- `schedule:` — posting times. If you change times, also change the matching lines in
  `.github/workflows/slots.yml` (they are in UTC = IST − 5:30, set ~8 minutes before each slot).
- `send_reminders: false` — stop the reminder messages.

## What you get on Telegram
- One message per video: the video, then its **caption + hashtags as plain text** (long-press → copy → paste in Instagram).
- **Daily report**: today's 5 stories, which outlets covered them, links, and any problems.
- ⚠️ If a number shown in a video was not found in the source articles, the report lists it —
  check that video before posting.

## Phase 2 — automatic posting (later)
The code is already included (`newsreel/instagram.py`, official Instagram Graph API) but switched off.
When ready: make the Instagram account Business/Creator, create a Meta developer app with
`instagram_business_content_publish`, add secrets `IG_USER_ID` and `IG_ACCESS_TOKEN`, then set
`auto_post: true` in the config. Videos with a ⚠️ number warning are never auto-posted; they come to
Telegram for you to check. Instagram tokens last ~60 days, so they need renewing.

## Good to know
- **Cost:** ₹0. Gemini free tier, Azure F0 (0.5M characters/month; this uses ~1 lakh), GitHub Actions free for public repos.
- **Public repo:** anyone can see the code and the day's videos under Actions, but **keys stay secret**.
- **Timing:** GitHub sometimes starts scheduled jobs 5–30 minutes late. That's why the morning job starts at 5:17.
- **Keep-alive:** GitHub pauses schedules in repos with no activity for 60 days; the *Keep schedules alive* workflow prevents that.
- **If something fails** you get a ❌ message on Telegram. Open **Actions**, click the red run to see the reason.
- **Copyright:** all visuals and music are generated by code; no news photos or clips are used.

## For developers
```
pip install -r requirements.txt          # plus: ffmpeg, libcairo2-dev, fonts in assets/fonts
python -m newsreel check                 # test keys
python -m newsreel run --account ai_tech --fixture tests/fixtures/sample_videos.json --no-send
python -m newsreel run --account ai_tech # live
python -m newsreel slot --account ai_tech --slot 0
python tests/test_offline.py             # offline tests (fake feeds + fake Gemini)
```
Layout: `news.py` (find stories) → `writer.py` (Gemini scripts + number check) → `tts.py` (voice) →
`assemble.py` / `render.py` / `audio.py` (video) → `telegram.py` / `instagram.py` (delivery) →
`pipeline.py` (morning job, slot job, setup check).
