# TrainingPeaks MCP Server

## Overview
MCP server for TrainingPeaks using the unofficial internal API (`tpapi.trainingpeaks.com`).
Built with Python/FastMCP.

## Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Authentication
Three options (in priority order):

### Option 1: Username/password (recommended)
Set in `.env`:
```
TP_USERNAME=your_email@example.com
TP_PASSWORD=your_password
```
Auto-refreshes when the cookie expires. Or use the `authenticate` MCP tool at runtime.

### Option 2: Manual cookie
Set `TP_AUTH_COOKIE=<value>` in `.env` (extract from browser DevTools > Application > Cookies > `Production_tpAuth`).

### Option 3: Browser cookie extraction
Requires `pip install browser-cookie3`. Uses `auth.extract_browser_cookie()` to grab cookie from an open browser session.

### How it works
The auth cookie is exchanged for a short-lived OAuth bearer token via `POST /users/v3/token`.
The login flow (`auth.py`) mimics the browser: GET login page → extract CSRF token → POST form → extract cookie from response.

## Running
```bash
python -m training_peaks_mcp
```

Or add to Claude Desktop config:
```json
{
  "mcpServers": {
    "trainingpeaks": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "training_peaks_mcp"],
      "env": {
        "TP_USERNAME": "your_email@example.com",
        "TP_PASSWORD": "your_password"
      }
    }
  }
}
```

## Project Structure
```
src/training_peaks_mcp/
├── __init__.py
├── __main__.py      # Entry point
├── auth.py          # Login flow (username/password, browser cookie extraction)
├── client.py        # HTTP client (token exchange, request handling)
└── server.py        # FastMCP tools (auth + read + write)
```

## Tools
### Auth
- `authenticate` - Login with username/password (or use env vars)

### Read
- `get_profile` - Athlete profile
- `get_workouts` - Workouts by date range (filter: all/planned/completed)
- `get_workout` - Single workout details
- `get_fitness` - CTL/ATL/TSB (Performance Management Chart)
- `get_metrics` - Health metrics (weight, HRV, sleep, etc.)
- `get_training_zones` - Power/HR/speed zones
- `get_nutrition` - Nutrition data

### Write
- `create_workout` - Create a planned workout
- `update_workout` - Update an existing workout
- `delete_workout` - Delete a workout
- `log_metrics` - Log health metrics (weight, HRV, sleep, injury, etc.)
- `add_workout_comment` - Add a comment to a workout

## API Endpoints Used
- Base: `https://tpapi.trainingpeaks.com`
- Auth: `/users/v3/token` (cookie → bearer token)
- User: `/users/v3/user`
- Workouts: `/fitness/v6/athletes/{id}/workouts/...`
- Fitness: `/fitness/v1/athletes/{id}/reporting/performancedata/...`
- Metrics: `/metrics/v3/athletes/{id}/consolidatedtimedmetric(s)/...`
- Zones: `/trainingzones/v1/users/{id}/{metric}`
- Nutrition: `/fitness/v1/athletes/{id}/nutrition/...`
- Comments: `/fitness/v2/athletes/{id}/workouts/{id}/comments`

## Future Plans
- Automated training adjustment based on fitness/fatigue trends
- Injury-aware plan modifications
- Frontend widget (TBD: Rust/WASM + TypeScript or pure TypeScript)
