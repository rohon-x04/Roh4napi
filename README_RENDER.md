# Roh4nAPI — Render + PostgreSQL deployment

## Render setup

1. Push the project to your GitHub repository.
2. In Render, choose **New → Blueprint** and connect the repository containing `render.yaml`.
3. Review the web service and PostgreSQL resources described by the Blueprint.
4. Set `DATABASE_URL` to the PostgreSQL Internal Database URL. Set `MONGO_URI` if you plan to enable the existing `/youtube` integration.
5. Confirm the generated secrets and deploy. Render uses `/health` for its health check.

## Environment variables

- `ADMIN_TOKEN`: protects administrative key-management endpoints.
- `DATABASE_URL`: PostgreSQL connection URL for core API keys and Waifus records.
- `WAIFUS_API_KEY`: protects Waifus write endpoints.
- `NSFW_API_KEY`: optional key protecting content-moderation routes.
- `MONGO_URI`: MongoDB URI for the existing `/youtube` integration.
- `MONGO_DB_NAME`: MongoDB database name; defaults to `roh4napi_youtube`.
- `START_BOT=false` and `ENABLE_BOT=false`: keep Telegram bot processes disabled in the web service.

## PostgreSQL coverage and limitations

The core API-key table and Waifus table use PostgreSQL when `DATABASE_URL` is configured. Tables are created automatically. Existing local SQLite Waifus data is not migrated automatically.

Other integrated services retain their own storage: YouTube download statistics may be stored in a JSON file, temporary download tokens are in process memory, media caches use the service filesystem, and the `/youtube` integration uses MongoDB. These are not made PostgreSQL-persistent by this deployment. Render filesystems are ephemeral unless a persistent disk is configured; in-memory tokens are lost on restart regardless.

## Test after deployment

- `https://YOUR-SERVICE.onrender.com/health`
- `https://YOUR-SERVICE.onrender.com/docs`
- `https://YOUR-SERVICE.onrender.com/waifus/Stats`
- `https://YOUR-SERVICE.onrender.com/roh4n-yt/health`

Create an API key:

```bash
curl -X POST 'https://YOUR-SERVICE.onrender.com/admin/keys?owner=rohan' \
  -H 'X-Admin-Token: YOUR_ADMIN_TOKEN'
```

Keep `ADMIN_TOKEN`, `DATABASE_URL`, cookies, and other secrets private. Never commit `.env` or credentials.
