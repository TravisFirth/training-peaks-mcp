# API Server Plan

REST + WebSocket API server to serve as the platform backend, consumed by web, mobile, and desktop frontends.

## Stack

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Framework | FastAPI | Async-native, auto OpenAPI spec, Pydantic integration |
| ASGI Server | Uvicorn | Standard for FastAPI, production-proven |
| Auth | JWT (python-jose) | Stateless, works across all frontend types |
| WebSockets | FastAPI/Starlette built-in | No extra dependencies |

## Architecture

```
src/training_peaks_mcp/
├── api/
│   ├── __init__.py
│   ├── app.py              # FastAPI app, lifespan, CORS, error handlers
│   ├── config.py           # Settings (secret key, token expiry, CORS origins)
│   ├── auth.py             # JWT creation/validation, auth dependency
│   ├── dependencies.py     # get_current_user, get_tp_client
│   ├── models.py           # Pydantic request/response schemas
│   ├── routes/
│   │   ├── __init__.py     # Router aggregation
│   │   ├── auth.py         # POST /login, POST /refresh
│   │   ├── profile.py      # GET /profile
│   │   ├── workouts.py     # CRUD workouts + comments
│   │   ├── fitness.py      # GET /fitness (PMC data)
│   │   ├── metrics.py      # GET + POST /metrics
│   │   ├── zones.py        # GET /zones
│   │   └── nutrition.py    # GET /nutrition
│   └── ws/
│       ├── __init__.py
│       ├── manager.py      # WebSocket connection manager
│       └── handlers.py     # WS event handlers
├── client.py               # Existing TP HTTP client (shared)
├── auth.py                 # Existing TP login flow (shared)
├── server.py               # Existing MCP server (unchanged)
└── __main__.py             # Launch MCP or API via subcommand
```

## Authentication

TrainingPeaks is the identity provider. No user database needed.

### Login Flow
1. Client sends `POST /api/v1/auth/login` with TP username + password
2. Server validates credentials against TrainingPeaks (reuses `auth.login()`)
3. Server returns a JWT containing an encrypted TP auth cookie
4. Client stores JWT, sends it as `Authorization: Bearer <token>` on all requests

### Token Lifecycle
- JWT expiry: configurable (default 24h)
- `POST /api/v1/auth/refresh` — re-exchanges the TP cookie for a fresh token before expiry
- If the embedded TP cookie expires, the server re-authenticates with stored credentials transparently

### JWT Payload
```json
{
  "sub": "<athlete_id>",
  "tp_cookie": "<encrypted_cookie>",
  "exp": 1234567890,
  "iat": 1234567890
}
```

The TP cookie is encrypted with the server's secret key (Fernet symmetric encryption) so it's opaque to the client.

## API Endpoints

All endpoints prefixed with `/api/v1`.

### Auth
| Method | Path | Description |
|--------|------|-------------|
| POST | `/auth/login` | Login with TP credentials, returns JWT |
| POST | `/auth/refresh` | Refresh JWT |

### Profile
| Method | Path | Description |
|--------|------|-------------|
| GET | `/profile` | Athlete profile (id, name, email, account type) |

### Workouts
| Method | Path | Description |
|--------|------|-------------|
| GET | `/workouts` | List workouts. Query: `start`, `end`, `filter` |
| GET | `/workouts/{id}` | Single workout details |
| POST | `/workouts` | Create a planned workout |
| PUT | `/workouts/{id}` | Update a workout |
| DELETE | `/workouts/{id}` | Delete a workout |
| POST | `/workouts/{id}/comments` | Add a comment |

### Fitness
| Method | Path | Description |
|--------|------|-------------|
| GET | `/fitness` | PMC data. Query: `days`, `start`, `end`, `atl_constant`, `ctl_constant` |

### Metrics
| Method | Path | Description |
|--------|------|-------------|
| GET | `/metrics` | Health metrics. Query: `start`, `end` |
| POST | `/metrics` | Log health metrics for a date |

### Zones
| Method | Path | Description |
|--------|------|-------------|
| GET | `/zones` | Training zones (power, HR, speed) |

### Nutrition
| Method | Path | Description |
|--------|------|-------------|
| GET | `/nutrition` | Nutrition data. Query: `start`, `end` |

## WebSocket

### Connection
```
ws://host/api/v1/ws?token=<jwt>
```

JWT auth on the handshake (browsers can't set WS headers, so token goes in query param).

### Connection Manager
Tracks active connections by athlete ID. Supports:
- Per-user push notifications
- Broadcast to all connections for a given athlete (multiple tabs/devices)
- Automatic cleanup on disconnect

### Events (Future)
| Event | Direction | Description |
|-------|-----------|-------------|
| `workout.synced` | Server → Client | New workout data arrived from TP |
| `metric.alert` | Server → Client | HRV drop, TSB threshold, etc. |
| `plan.updated` | Server → Client | AI adjusted the training plan |
| `subscribe` | Client → Server | Subscribe to specific event types |

## Error Handling

Consistent error envelope across all endpoints:
```json
{
  "error": {
    "code": "WORKOUT_NOT_FOUND",
    "message": "Workout 12345 not found",
    "status": 404
  }
}
```

Error codes:
- `AUTH_INVALID_CREDENTIALS` — bad TP login
- `AUTH_TOKEN_EXPIRED` — JWT expired
- `TP_API_ERROR` — upstream TrainingPeaks error (proxied status code)
- `VALIDATION_ERROR` — bad request body/params
- `RATE_LIMITED` — TP rate limit hit
- `NOT_FOUND` — resource not found

## Middleware

- **CORS** — configured per environment (`localhost:3000` dev, production origins later)
- **Request logging** — structured JSON logs (method, path, status, duration)
- **Error handler** — catches `TPAPIError` and maps to error envelope

## Configuration

Via environment variables (loaded from `.env`):
```
# API Server
API_SECRET_KEY=<random-secret-for-jwt>
API_TOKEN_EXPIRY_HOURS=24
API_CORS_ORIGINS=http://localhost:3000
API_HOST=0.0.0.0
API_PORT=8000

# TrainingPeaks (existing)
TP_USERNAME=...
TP_PASSWORD=...
```

## Entry Point

```bash
# MCP server (existing, unchanged)
python -m training_peaks_mcp

# API server
python -m training_peaks_mcp api

# API server with reload (dev)
python -m training_peaks_mcp api --reload
```

## New Dependencies

```toml
[project.optional-dependencies]
api = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.30.0",
    "python-jose[cryptography]>=3.3.0",
    "cryptography>=43.0.0",
]
```

## Implementation Phases

### Phase 2a: Core API
1. Scaffold `api/` package, FastAPI app, config
2. JWT auth (login, refresh, auth dependency)
3. Error handling middleware
4. Port read endpoints (profile, workouts, fitness, metrics, zones, nutrition)
5. Port write endpoints (create/update/delete workout, log metrics, comments)
6. Pydantic response models for all endpoints
7. Entry point update (`__main__.py`)

### Phase 2b: WebSocket
1. Connection manager
2. WS endpoint with JWT handshake auth
3. Event subscription model
4. Hook into write endpoints to push updates

### Phase 2c: Production Readiness
1. Structured logging
2. Health check endpoint (`GET /health`)
3. OpenAPI spec cleanup (descriptions, examples, tags)
4. Docker containerization
5. Rate limiting (per-user)

## Frontend Consumption

The OpenAPI spec auto-generated by FastAPI enables:
- **Web (TypeScript)**: Generate typed client with `openapi-typescript-codegen` or `orval`
- **Mobile (Swift/Kotlin)**: Generate client from spec, or consume REST directly
- **Desktop**: Same as web (Electron/Tauri) or native (Swift/Kotlin codegen)
