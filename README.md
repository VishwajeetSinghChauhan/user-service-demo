# User Service Microservice

Independent FastAPI microservice for user registration, Argon2id password authentication, and privacy-preserving user profile lookup. Designed for deployment on Kubernetes (`kind`) via the Automated Microservices Deployment Platform.

---

## 1. Architecture & Database Isolation

- **Autonomous Service:** Runs independently on port `8000` (configurable via `HOST` and `PORT` environment variables) with no shared database or code dependencies on the main control-plane platform.
- **Database Isolation:**
  - `APP_ENV=production` **requires** a dedicated PostgreSQL connection string (`DATABASE_URL=postgresql+psycopg://...`) and fails immediately on startup if `DATABASE_URL` is missing or points to SQLite.
  - `APP_ENV=development` or `test` supports an isolated local SQLite file (`sqlite:///./data/user_service.db`) or disposable test databases.
  - **Kubernetes Persistent Storage Plan:** When deployed to Kubernetes, provision a dedicated PostgreSQL instance backed by a `PersistentVolumeClaim` (e.g., `standard` StorageClass in `kind`) inside the project namespace and inject `DATABASE_URL` and `JWT_SECRET_KEY` through environment configuration.

---

## 2. API Endpoints

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Executes `SELECT 1` against DB; returns `200 OK` or `503 Service Unavailable`. |
| `POST` | `/api/v1/users` | Public | Registers a user with normalized lowercase `username`/`email` and Argon2id password hash (`201`, `409`, `422`). |
| `POST` | `/api/v1/auth/login` | Public | Authenticates credentials and issues a signed HS256 JWT (`200`, `401`, `403`). |
| `GET` | `/api/v1/users/me` | Bearer JWT | Returns the authenticated user's full private profile (`200`, `401`). |
| `GET` | `/api/v1/users/{user_id}` | Optional | Returns non-PII public profile (`id`, `username`, `is_active`, `created_at`) publicly; returns full profile (`email`, `full_name`) only to the matching user JWT or valid `X-Internal-Service-Token` (`200`, `401`, `404`). |

---

## 3. Environment Configuration

Copy `.env.example` to `.env` for local runs (never commit `.env`):

```env
APP_ENV=development
HOST=0.0.0.0
PORT=8000
DATABASE_URL=sqlite:///./data/user_service.db
JWT_SECRET_KEY=<generate-a-strong-random-secret>
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=60
INTERNAL_SERVICE_TOKEN=<optional-shared-service-token>
```

---

## 4. Local Execution & Testing

```powershell
# 1. Create an isolated virtual environment for user-service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Run bounded unit tests (uses temporary isolated SQLite DB)
pytest -v

# 3. Run the service locally
python -m app
```

---

## 5. Docker Build & Container Run

Multi-stage `python:3.12-slim` image running as non-root `appuser` with graceful `SIGTERM` handling:

```powershell
# Build image
docker build -t user-service-demo:latest .

# Run in production mode against a dedicated PostgreSQL container
docker run -d --name user-service -p 8000:8000 `
  -e APP_ENV=production `
  -e DATABASE_URL=postgresql+psycopg://user_svc:strongpass@postgres-host:5432/user_service_db `
  -e JWT_SECRET_KEY=replace_with_strong_random_secret `
  user-service-demo:latest
```
