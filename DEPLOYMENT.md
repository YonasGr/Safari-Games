# Deployment Guide

Ethio Bingo has no local database to run - all game state lives in Cloud
Firestore, a fully-managed service. Deploying the app is therefore just
"run the Python process somewhere with the right environment variables."
This guide covers the Firebase setup (once) and three common hosting
options.

## 1. One-time Firebase setup

1. Go to the [Firebase console](https://console.firebase.google.com/) and
   click **Add project** (you can attach it to an existing Google Cloud
   project, or let Firebase create one).
2. Once the project is created, open **Build -> Firestore Database** and
   click **Create database**. Choose *Production mode* and pick a region
   close to your users.
3. Open **Project settings -> Service accounts** and click
   **Generate new private key**. This downloads a JSON file - treat it
   like a password. You'll use it as either:
   - `FIREBASE_CREDENTIALS_FILE` (a mounted/uploaded file path), or
   - `FIREBASE_CREDENTIALS_BASE64` (the file's contents, base64-encoded,
     pasted as a single environment variable - the easiest option on most
     PaaS platforms).

   To base64-encode the file:
   ```bash
   base64 -w0 firebase-service-account.json   # Linux
   base64 -i firebase-service-account.json    # macOS
   ```
4. Note your **Project ID** (Project settings -> General) - this is
   `FIREBASE_PROJECT_ID`.

That's the entire database setup. No schema migrations, no connection
pool tuning, no server to patch.

### Firestore security rules

The app talks to Firestore using the Admin SDK / service account, which
bypasses security rules entirely, so the defaults are fine. If you ever
add direct client-side Firestore access, lock the collections down first
(Build -> Firestore Database -> Rules).

### Recommended composite indexes

Firestore creates single-field indexes automatically. The app also
queries `cards` by `room_id` + `owner_id` together; Firestore will show a
console link to auto-create that composite index the first time the
query runs in production - just click it once.

## 2. Get a Telegram bot token

Message [@BotFather](https://t.me/BotFather) on Telegram, run `/newbot`,
and follow the prompts. You'll get a token like
`123456789:AAExampleTokenValue`. That's `TELEGRAM_BOT_TOKEN`.

## 3. Choose a hosting platform

The app is a standard Python/FastAPI process (plus an optional
long-polling bot process); any platform that runs a Docker container or a
Python buildpack works. Three good, generous-free-tier options:

### Option A: Render (simplest)

1. Push this repo to GitHub.
2. In Render, **New -> Web Service**, connect the repo.
3. Environment: **Docker** (Render will use the included `Dockerfile`).
4. Add the environment variables from `.env.example` under
   **Environment**, using your real values (paste the service-account
   JSON as `FIREBASE_CREDENTIALS_BASE64`).
5. Set `PUBLIC_BASE_URL` to the `.onrender.com` URL Render assigns you
   (or a custom domain once attached).
6. Deploy. Render gives you HTTPS automatically.
7. For the Telegram bot process, add a second service: **New -> Background
   Worker**, same repo/image, start command `python main.py bot`, same
   environment variables.

### Option B: Railway

1. **New Project -> Deploy from GitHub repo**.
2. Railway auto-detects the `Dockerfile`. Add the same environment
   variables under **Variables**.
3. Under **Settings -> Networking**, generate a public domain; use it as
   `PUBLIC_BASE_URL`.
4. Add a second service from the same repo with start command
   `python main.py bot` for the Telegram bot.

### Option C: Fly.io

```bash
fly launch --no-deploy        # generates fly.toml from the Dockerfile
fly secrets set \
  TELEGRAM_BOT_TOKEN=... \
  FIREBASE_PROJECT_ID=... \
  FIREBASE_CREDENTIALS_BASE64=... \
  SECRET_KEY=... \
  PUBLIC_BASE_URL=https://your-app.fly.dev
fly deploy
```
Run the bot as a second Fly "process group" (add a `[processes]` block in
`fly.toml` mapping `bot = "python main.py bot"` and `api = "python main.py
api"`), or run a second small VM with `fly machine run` using the bot
command.

### Option D: Google Cloud Run

Since you're already using a Google Cloud project for Firestore, Cloud
Run is a natural fit and can use the project's Application Default
Credentials instead of a service-account key:

```bash
gcloud run deploy ethio-bingo-api \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars TELEGRAM_BOT_TOKEN=...,FIREBASE_PROJECT_ID=...,SECRET_KEY=...,PUBLIC_BASE_URL=https://ethio-bingo-api-xyz.a.run.app
```
Leave `FIREBASE_CREDENTIALS_FILE` / `FIREBASE_CREDENTIALS_BASE64` unset -
Cloud Run's default service account already has access to Firestore in
the same project (grant it the **Cloud Datastore User** role if it
doesn't). Deploy the bot the same way with
`--command python,--args main.py,bot` and no public ingress needed
(`--no-allow-unauthenticated`).

## 4. Telegram webhook vs. polling

By default (`python main.py bot`) the bot uses long-polling, which needs
no public endpoint and works everywhere out of the box - this is the
simplest option and what the commands above assume. If you'd rather use
webhooks (lower latency, no idle polling connection), see the
[python-telegram-bot webhook docs](https://docs.python-telegram-bot.org/)
and point Telegram at `https://<PUBLIC_BASE_URL>/telegram/webhook`
(you'll need to add that route - it isn't included by default since
polling is sufficient for most deployments of this size).

## 5. Verifying the deployment

```bash
curl https://<your-domain>/health
# {"status": "healthy", "timestamp": "..."}
```

Then open your bot in Telegram and send `/start`. If Firestore
credentials are wrong, the API will fail fast on startup - check your
platform's logs for a `DefaultCredentialsError` or `PermissionDenied`,
which almost always means `FIREBASE_PROJECT_ID` or the credentials
variable is missing/incorrect.

## 6. Updating a deployment

All three platforms above redeploy automatically on `git push` to your
connected branch (Render/Railway) or on `fly deploy` / `gcloud run
deploy`. There's no database migration step to run - Firestore is
schemaless, so new fields just start appearing in new documents.

## 7. Scaling notes

- **API/WebSocket service**: safe to run multiple instances behind a load
  balancer for HTTP traffic. WebSocket broadcasts are currently
  in-process (matching the original design), so players in the same room
  should be routed to the same instance for real-time updates - use
  sticky sessions, or scale to a single instance per region for small/
  medium deployments. A future enhancement would move broadcast to a
  pub/sub layer (e.g. Firestore listeners or Cloud Pub/Sub) to support
  fully stateless horizontal scaling.
- **Bot process**: run exactly one long-polling instance (Telegram
  rejects concurrent polling connections for the same token). If you need
  multiple instances, switch to webhooks instead.
- **Firestore**: scales automatically; no capacity planning needed for
  typical Bingo room traffic.

## 8. Cost

- Firestore's free tier (50K reads / 20K writes / 20K deletes per day) is
  generous for casual/small-scale play; a single game room with a dozen
  players and a fast draw interval uses a handful of writes per number
  called.
- Render/Railway/Fly.io all have free or low-cost tiers suitable for a
  hobby deployment; check current pricing on each platform before
  committing to production traffic.

---

**Security note:** never commit `.env`, `firebase-service-account.json`,
or any real credentials to version control. `.gitignore` already excludes
these files.

## 9. Automated deploys to Azure Container Instances via GitHub Actions

If you're running on Azure Container Instances (as opposed to
Render/Railway/Fly.io above), `.github/workflows/deploy.yml` automates
what would otherwise be manual `az container create` commands: every push
to `main` runs the test suite, builds the Docker image, pushes it to your
Azure Container Registry, and redeploys both the API and bot container
instances from it.

### One-time setup

**Create an Azure service principal for GitHub Actions** (don't reuse
your personal `az login` credentials):

```bash
az ad sp create-for-rbac \
  --name "bingo-github-actions" \
  --role contributor \
  --scopes /subscriptions/<YOUR_SUBSCRIPTION_ID>/resourceGroups/bingo-rg \
  --sdk-auth
```

(Get your subscription ID with `az account show --query id -o tsv`.)

This prints a JSON block - copy the whole thing, you'll paste it into a
GitHub secret below. Treat it like a password; it grants contributor
access to your `bingo-rg` resource group only.

**Add these repository secrets** (Settings -> Secrets and variables ->
Actions -> New repository secret):

| Secret name | Value |
|---|---|
| `AZURE_CREDENTIALS` | The entire JSON block from the command above |
| `ACR_USERNAME` | `az acr credential show --name <your-acr> --query username -o tsv` |
| `ACR_PASSWORD` | `az acr credential show --name <your-acr> --query "passwords[0].value" -o tsv` |
| `TELEGRAM_BOT_TOKEN` | Your bot token from @BotFather |
| `TELEGRAM_BOT_USERNAME` | *(optional)* Your bot's `@username`, no `@`. Only used to build the one-tap deep link in the web app's account-linking flow; leave it empty and that flow still works, just with a manual `/link CODE` step instead of a button. |
| `FIREBASE_PROJECT_ID` | Your Firebase project ID |
| `FIREBASE_ADMIN_SDK_JSON` | The entire contents of your Firebase service account JSON file (paste the whole file - GitHub secrets support multi-line values) |
| `SECRET_KEY` | Your app's secret key |
| `SUPER_ADMIN_TELEGRAM_ID` | Your Telegram numeric ID |
| `ADMIN_TELEGRAM_IDS` | Comma-separated admin Telegram IDs |
| `ADMIN_PANEL_ACCESS_TOKEN` | A long random value (`openssl rand -hex 32`) for admin-panel-outside-Telegram access, or leave empty to disable that fallback |

None of these are ever written to the repo or printed to logs - the
workflow only references them as `${{ secrets.NAME }}`.

Non-secret config (resource group name, ACR login server, container
names, region, your domain, game/deposit/withdrawal tuning values) is
hardcoded directly in `.github/workflows/deploy.yml` near the top and in
each `--environment-variables` block - edit those and push if you need to
change them, no need to touch Azure directly.

### Deploying

```bash
git push origin main
```

Watch it run under the repo's **Actions** tab: test -> build & push ->
deploy. You can also trigger it manually without a new commit from
**Actions -> Test, Build, and Deploy to Azure -> Run workflow**.

### How it handles updates

ACI doesn't reliably support swapping just the image on a running
container group, so (matching what manual deploys required) each run
deletes and recreates both container instances from the freshly-pushed
image. There's a brief gap - usually under a minute - while the new
container pulls and starts; the Mini App and bot both reconnect on their
own.

### Rollback

Revert the bad commit and push (redeploys the previous code), or re-run
an older successful workflow from the Actions tab ("Re-run all jobs") to
redeploy that exact commit again.

### Still manual

- First-time infrastructure (ACR, resource group, custom domain/DNS) -
  the pipeline only manages the two container instances, not the
  registry, resource group, or DNS records.
- Rotating secrets - update the GitHub secret; the workflow always reads
  the current value on the next run.

