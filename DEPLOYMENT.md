# Safari Games deployment

This is the current production deployment guide. Historical Firestore,
Supabase, Azure, and alternative-hosting instructions are archived under
[`docs/archive/`](docs/archive/).

## Production topology

```text
Telegram Mini App / browsers
          |
       Caddy 2
          |
     FastAPI API ---- AWS RDS PostgreSQL
          |
   local uploads volume

Telegram Bot (separate container, one long-polling instance)
```

Production runs on one AWS EC2 host with Docker Compose:

- `bingo-api`: FastAPI, REST, WebSockets, and background game loops
- `bingo-bot`: one Telegram long-polling process
- `bingo-caddy`: HTTPS reverse proxy
- AWS RDS PostgreSQL in `eu-central-1`

The API currently runs as one process. Game coordination and WebSocket
broadcasts are process-local; do not add API workers or a second API host
until the distributed-coordination work is complete.

## Required production configuration

The server stores its environment in `~/bingo/.env`. Required values include:

- `TELEGRAM_BOT_TOKEN`
- `DATABASE_URL` pointing directly to RDS PostgreSQL with SSL
- `SECRET_KEY`
- `PUBLIC_BASE_URL`
- admin and payment configuration from `env.example`

Never commit `.env` or print its contents.

## RDS recovery

Automated backups and point-in-time recovery must be enabled on the production
RDS instance. Keep the retention period appropriate for the business need,
verify `LatestRestorableTime`, and periodically restore to a separate test
instance. Take a manual snapshot before destructive schema changes.

## First-time setup

```bash
cp env.example .env
# edit .env with development values
./quickstart.sh
```

For local development, use a non-production PostgreSQL database. Unit tests
that use fakes do not require a live database.

## Production deployment

The GitHub Actions workflow `.github/workflows/deploy.yml`:

1. Runs the test suite.
2. Syncs the repository to `ubuntu@<EC2_HOST>:~/bingo/`.
3. Writes the protected production `.env`.
4. Builds and restarts the Compose stack.
5. Waits for `/health`.

The equivalent manual command on EC2 is:

```bash
cd ~/bingo
IMAGE_TAG="$(git rev-parse --short=12 HEAD)" \
  docker compose -f docker-compose.production.yml up -d --build --remove-orphans
```

Inspect status and logs:

```bash
docker compose -f docker-compose.production.yml ps
docker compose -f docker-compose.production.yml logs --tail=100 api bot caddy
curl -fsS https://safari.yonasgr.me/health
```

## Database migrations

PostgreSQL schema history is kept in `supabase/migrations/`. The directory
name is historical; the migrations are ordinary PostgreSQL migrations and do
not require a provider-specific CLI. Apply and verify migrations against the
production RDS database using the approved database-operations procedure.

## Uploads and backups

Payment screenshots are stored on the EC2 host at `~/bingo/uploads` and
mounted into the containers as `/app/uploads`. This survives container
replacement but is not a substitute for backups. Include this directory in
the host backup plan or migrate it to an AWS-managed object store before
running multiple hosts.

## Rollback

Keep the previous image tag available until the new deployment passes health
and smoke checks. To roll back, restore the previous source/image and run:

```bash
IMAGE_TAG="<previous-tag>" \
  docker compose -f docker-compose.production.yml up -d --remove-orphans
```

For schema changes, restore from the pre-change RDS snapshot only through an
approved recovery procedure; never run an ad-hoc destructive rollback against
the live database.
