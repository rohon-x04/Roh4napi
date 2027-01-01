# Deploy Roh4nAPI on Render with PostgreSQL

## 1. Create PostgreSQL
1. Push this project to a GitHub repository.
2. In Render, create a **PostgreSQL** database in the same region as the web service.
3. Copy its **Internal Database URL** (preferred when the web service is on Render).

## 2. Create the Web Service
1. In Render choose **New → Blueprint** and select the repository containing `render.yaml`, or create a **Web Service** from the repository and choose Docker.
2. For a manual Web Service, set the Root Directory to `roh4napi_build` if the folder is nested in your repository. The Dockerfile is in that directory.
3. Set the health check path to `/health`.
4. Add environment variables from the list below. Set `DATABASE_URL` to the PostgreSQL Internal Database URL.

## 3. Required environment variables

| Variable | Value |
| --- | --- |
| `ADMIN_TOKEN` | Long random secret used by `/admin/keys` |
| `DATABASE_URL` | Render PostgreSQL Internal Database URL |
| `WAIFUS_API_KEY` | Separate long random secret for Waifus write endpoints |
| `NSFW_API_KEY` | Separate long random secret for NSFW routes |
| `MONGO_URI` | MongoDB connection URI for the existing `/youtube` integration |
| `MONGO_DB_NAME` | `roh4napi_youtube` |
| `START_BOT` | `false` |
| `ENABLE_BOT` | `false` |

The Render Blueprint generates `ADMIN_TOKEN`, `WAIFUS_API_KEY`, and `NSFW_API_KEY`. `DATABASE_URL` and `MONGO_URI` must be supplied by you. If MongoDB is not configured, the optional `/youtube` plugin may fail to load; the core and other plugins can still start.

## 4. PostgreSQL persistence

The core API-key table and the Waifus catalogue use the same `DATABASE_URL` PostgreSQL database. The app creates their tables automatically at startup. Existing SQLite Waifus records are not automatically migrated; export/import them separately if you need to preserve them.

The roh4n YouTube integration still stores its download counter in a JSON file, and its short-lived download tokens are in memory. Media cache files are also on the service filesystem. These are not PostgreSQL-backed and may be lost on redeploy/restart. The upstream YTAPI integration uses MongoDB for its own storage, not this PostgreSQL database.

## 5. Verify

After deployment, open:

- `/health`
- `/docs`
- `/waifus/Stats`
- `/admin/usage?owner=YOUR_OWNER` (requires `X-Admin-Token`)

Create an API key:

```bash
curl -X POST 'https://YOUR-SERVICE.onrender.com/admin/keys?owner=rohan' \
  -H 'X-Admin-Token: YOUR_ADMIN_TOKEN'
```

Keep all secrets private. Never commit `.env`, cookies, or database credentials.
