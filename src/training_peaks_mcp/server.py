"""TrainingPeaks MCP Server - tools for reading and modifying training data."""

import json
from datetime import date, timedelta
from typing import Any

from fastmcp import FastMCP

from training_peaks_mcp.auth import AuthError, get_cookie, login, save_credentials
from training_peaks_mcp.client import TPClient, TPAPIError

# Ensure we're authenticated before the server starts accepting connections.
# If no credentials exist, this opens a browser login form automatically.
get_cookie()

mcp = FastMCP(
    "TrainingPeaks",
    instructions=(
        "MCP server for TrainingPeaks. Provides tools to read athlete profile, "
        "workouts, fitness metrics (CTL/ATL/TSB), health metrics, and training zones. "
        "Also supports creating, updating, and deleting planned workouts."
    ),
)

# Sport type mapping: name -> (familyId, valueId)
SPORT_TYPES: dict[str, tuple[int, int]] = {
    "Swim": (1, 1),
    "Bike": (2, 2),
    "Run": (3, 3),
    "Brick": (4, 4),
    "Crosstrain": (5, 5),
    "Race": (6, 6),
    "DayOff": (7, 7),
    "MtnBike": (8, 8),
    "Strength": (9, 9),
    "Custom": (10, 10),
    "XCSki": (11, 11),
    "Rowing": (12, 12),
    "Walk": (13, 13),
    "Other": (100, 100),
}

# Reverse lookup: valueId -> sport name
SPORT_BY_ID: dict[int, str] = {v[1]: k for k, v in SPORT_TYPES.items()}

# Metric type IDs for health data
METRIC_TYPES: dict[str, dict[str, Any]] = {
    "pulse": {"type": 5, "label": "Pulse", "units": "bpm"},
    "weight_kg": {"type": 9, "label": "Weight", "units": "kg"},
    "injury": {"type": 23, "label": "Injury", "units": ""},
    "sleep_hours": {"type": 6, "label": "Sleep", "units": "hours"},
    "hrv": {"type": 60, "label": "HRV", "units": ""},
    "spo2": {"type": 53, "label": "SPO2", "units": "%"},
    "steps": {"type": 58, "label": "Steps", "units": "steps"},
}


def _fitness_status(tsb: float) -> str:
    if tsb > 25:
        return "Very Fresh (detraining risk)"
    elif tsb > 10:
        return "Fresh (race ready)"
    elif tsb > 0:
        return "Neutral (normal training)"
    elif tsb > -10:
        return "Tired (absorbing training)"
    elif tsb > -25:
        return "Very Tired (high fatigue)"
    else:
        return "Exhausted (overreaching risk)"


# ── Auth Tools ────────────────────────────────────────────────────────────────


@mcp.tool()
async def authenticate(username: str, password: str) -> dict[str, Any]:
    """Log into TrainingPeaks and store credentials for this and future sessions.

    Credentials are saved to ~/.config/training-peaks-mcp/credentials.json
    and will auto-refresh when the cookie expires.

    Args:
        username: TrainingPeaks email/username.
        password: TrainingPeaks password.
    """
    try:
        cookie = login(username, password)
        save_credentials(cookie, username=username, password=password)
    except AuthError as e:
        return {"success": False, "error": str(e)}

    # Clear caches and verify
    try:
        import os
        os.environ["TP_AUTH_COOKIE"] = cookie
        TPClient._cached_user_data = None
        TPClient._cached_athlete_id = None
        TPClient._token_cache.clear()

        async with TPClient() as client:
            user = await client.get_user_data()
            athlete_id = await client.get_athlete_id()
            first = user.get("firstName", "")
            last = user.get("lastName", "")
            return {
                "success": True,
                "message": "Authenticated and credentials saved",
                "athlete_id": athlete_id,
                "name": user.get("fullName") or f"{first} {last}".strip(),
                "email": user.get("email"),
            }
    except Exception as e:
        return {"success": False, "error": f"Login succeeded but verification failed: {e}"}


# ── Read Tools ────────────────────────────────────────────────────────────────


@mcp.tool()
async def get_profile() -> dict[str, Any]:
    """Get the authenticated athlete's TrainingPeaks profile.

    Returns athlete ID, name, email, and account type (premium/basic).
    """
    async with TPClient() as client:
        user = await client.get_user_data()
        athlete_id = await client.get_athlete_id()
        is_premium = user.get("settings", {}).get("account", {}).get("isPremium", False)
        first = user.get("firstName", "")
        last = user.get("lastName", "")

        return {
            "athlete_id": athlete_id,
            "name": user.get("fullName") or f"{first} {last}".strip(),
            "email": user.get("email"),
            "account_type": "premium" if is_premium else "basic",
        }


@mcp.tool()
async def get_workouts(
    start_date: str,
    end_date: str,
    filter: str = "all",
) -> dict[str, Any]:
    """Get workouts for a date range.

    Args:
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).
        filter: "all", "planned", or "completed".
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v6/athletes/{athlete_id}/workouts/{start_date}/{end_date}"
        data = await client.get(endpoint)

        if not data:
            return {"workouts": [], "count": 0, "date_range": {"start": start_date, "end": end_date}}

        workouts = []
        for w in data if isinstance(data, list) else [data]:
            completed = bool(w.get("completedDate") or w.get("totalTime"))
            if filter == "planned" and completed:
                continue
            if filter == "completed" and not completed:
                continue

            workouts.append({
                "id": w.get("workoutId"),
                "date": (w.get("workoutDay") or "").split("T")[0],
                "title": w.get("title"),
                "sport": w.get("workoutTypeDescription") or SPORT_BY_ID.get(w.get("workoutTypeValueId", 0), "Unknown"),
                "completed": completed,
                "duration_planned_min": round(w.get("totalTimePlanned", 0) * 60, 1) if w.get("totalTimePlanned") else None,
                "duration_actual_min": round(w.get("totalTime", 0) * 60, 1) if w.get("totalTime") else None,
                "distance_planned_km": round(w.get("distancePlanned", 0) / 1000, 2) if w.get("distancePlanned") else None,
                "distance_actual_km": round(w.get("distance", 0) / 1000, 2) if w.get("distance") else None,
                "tss_planned": w.get("tssPlanned"),
                "tss_actual": w.get("tssActual"),
                "description": w.get("description"),
            })

        return {
            "workouts": workouts,
            "count": len(workouts),
            "date_range": {"start": start_date, "end": end_date},
        }


@mcp.tool()
async def get_workout(workout_id: int) -> dict[str, Any]:
    """Get full details for a single workout by ID.

    Args:
        workout_id: The workout ID.
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        w = await client.get(endpoint)

        if not w or not isinstance(w, dict):
            raise TPAPIError(f"Workout {workout_id} not found", 404)

        structure = w.get("structure")
        if isinstance(structure, str):
            try:
                structure = json.loads(structure)
            except (json.JSONDecodeError, TypeError):
                pass

        return {
            "id": w.get("workoutId"),
            "date": (w.get("workoutDay") or "").split("T")[0],
            "title": w.get("title"),
            "sport": w.get("workoutTypeDescription") or SPORT_BY_ID.get(w.get("workoutTypeValueId", 0), "Unknown"),
            "description": w.get("description"),
            "completed": bool(w.get("completedDate") or w.get("totalTime")),
            "rpe": w.get("rpe"),
            "feeling": w.get("feeling"),
            "metrics": {
                "duration_planned_min": round(w.get("totalTimePlanned", 0) * 60, 1) if w.get("totalTimePlanned") else None,
                "duration_actual_min": round(w.get("totalTime", 0) * 60, 1) if w.get("totalTime") else None,
                "tss_planned": w.get("tssPlanned"),
                "tss_actual": w.get("tssActual"),
                "if_planned": w.get("ifPlanned"),
                "if_actual": w.get("if"),
                "distance_planned_km": round(w.get("distancePlanned", 0) / 1000, 2) if w.get("distancePlanned") else None,
                "distance_actual_km": round(w.get("distance", 0) / 1000, 2) if w.get("distance") else None,
                "avg_power": w.get("powerAverage"),
                "normalized_power": w.get("normalizedPower"),
                "avg_hr": w.get("heartRateAverage"),
                "avg_cadence": w.get("cadenceAverage"),
                "elevation_gain": w.get("elevationGain"),
                "calories": w.get("caloriesBurned"),
            },
            "structured_workout": structure,
            "comments": w.get("workoutComments", []),
        }


@mcp.tool()
async def get_fitness(
    days: int = 90,
    start_date: str | None = None,
    end_date: str | None = None,
    atl_constant: int = 7,
    ctl_constant: int = 42,
) -> dict[str, Any]:
    """Get fitness/fatigue/form data (CTL/ATL/TSB) - the Performance Management Chart.

    Args:
        days: Days of history (default 90). Ignored if start_date/end_date set.
        start_date: Optional start date (YYYY-MM-DD).
        end_date: Optional end date (YYYY-MM-DD).
        atl_constant: ATL decay constant in days (default 7).
        ctl_constant: CTL decay constant in days (default 42).
    """
    if start_date and end_date:
        q_start = start_date
        q_end = end_date
    else:
        q_end = date.today().isoformat()
        q_start = (date.today() - timedelta(days=days)).isoformat()

    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v1/athletes/{athlete_id}/reporting/performancedata/{q_start}/{q_end}"
        body = {
            "atlConstant": atl_constant,
            "atlStart": 0,
            "ctlConstant": ctl_constant,
            "ctlStart": 0,
            "workoutTypes": [],
        }
        data = await client.post(endpoint, json=body)

        if not data:
            return {"start_date": q_start, "end_date": q_end, "daily_data": [], "current": None}

        daily = [
            {
                "date": entry.get("workoutDay", "").split("T")[0],
                "tss": entry.get("tssActual", 0),
                "ctl": round(entry.get("ctl", 0), 1),
                "atl": round(entry.get("atl", 0), 1),
                "tsb": round(entry.get("tsb", 0), 1),
            }
            for entry in data
        ]

        current = None
        if daily:
            latest = daily[-1]
            current = {
                "ctl": latest["ctl"],
                "atl": latest["atl"],
                "tsb": latest["tsb"],
                "status": _fitness_status(latest["tsb"]),
            }

        return {
            "start_date": q_start,
            "end_date": q_end,
            "days": len(daily),
            "current": current,
            "daily_data": daily,
        }


@mcp.tool()
async def get_metrics(start_date: str, end_date: str) -> dict[str, Any]:
    """Get health metrics (weight, HRV, sleep, pulse, SPO2, steps, injury) for a date range.

    Args:
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/metrics/v3/athletes/{athlete_id}/consolidatedtimedmetrics/{start_date}/{end_date}"
        data = await client.get(endpoint)

        if not data:
            return {"metrics": [], "count": 0, "date_range": {"start": start_date, "end": end_date}}

        return {
            "metrics": data if isinstance(data, list) else [data],
            "count": len(data) if isinstance(data, list) else 1,
            "date_range": {"start": start_date, "end": end_date},
        }


@mcp.tool()
async def get_training_zones() -> dict[str, Any]:
    """Get the athlete's configured training zones (power, heart rate, speed/pace)."""
    async with TPClient() as client:
        user = await client.get_user_data()
        user_id = user.get("userId")
        if not user_id:
            raise TPAPIError("Could not get user ID for zones lookup")

        zones = {}
        for metric in ("power", "heartrate", "speed"):
            endpoint = f"/trainingzones/v1/users/{user_id}/{metric}"
            try:
                data = await client.get(endpoint)
                if data:
                    zones[metric] = data
            except TPAPIError:
                zones[metric] = None

        return {"zones": zones}


@mcp.tool()
async def get_nutrition(start_date: str, end_date: str) -> dict[str, Any]:
    """Get nutrition data for a date range.

    Args:
        start_date: Start date (YYYY-MM-DD).
        end_date: End date (YYYY-MM-DD).
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v1/athletes/{athlete_id}/nutrition/{start_date}/{end_date}"
        data = await client.get(endpoint)

        if not data:
            return {"nutrition": [], "count": 0}

        return {
            "nutrition": data if isinstance(data, list) else [data],
            "count": len(data) if isinstance(data, list) else 1,
            "date_range": {"start": start_date, "end": end_date},
        }


# ── Write Tools ───────────────────────────────────────────────────────────────


@mcp.tool()
async def create_workout(
    date: str,
    sport: str,
    title: str,
    duration_minutes: int | None = None,
    description: str | None = None,
    distance_km: float | None = None,
    tss_planned: float | None = None,
) -> dict[str, Any]:
    """Create a planned workout.

    Args:
        date: Workout date (YYYY-MM-DD).
        sport: Sport type - one of: Swim, Bike, Run, Brick, Crosstrain, Race,
               DayOff, MtnBike, Strength, Custom, XCSki, Rowing, Walk, Other.
        title: Workout title.
        duration_minutes: Planned duration in minutes.
        description: Workout description/instructions.
        distance_km: Planned distance in kilometres.
        tss_planned: Planned Training Stress Score.
    """
    if sport not in SPORT_TYPES:
        raise TPAPIError(f"Unknown sport '{sport}'. Valid: {', '.join(SPORT_TYPES)}")

    family_id, type_id = SPORT_TYPES[sport]

    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()

        payload: dict[str, Any] = {
            "athleteId": athlete_id,
            "workoutDay": f"{date}T00:00:00",
            "workoutTypeFamilyId": family_id,
            "workoutTypeValueId": type_id,
            "title": title,
        }
        if duration_minutes is not None:
            payload["totalTimePlanned"] = duration_minutes / 60.0
        if description:
            payload["description"] = description
        if distance_km is not None:
            payload["distancePlanned"] = distance_km * 1000
        if tss_planned is not None:
            payload["tssPlanned"] = tss_planned

        endpoint = f"/fitness/v6/athletes/{athlete_id}/workouts"
        result = await client.post(endpoint, json=payload)

        return {
            "success": True,
            "workout_id": result.get("workoutId") if isinstance(result, dict) else None,
            "title": title,
            "date": date,
            "sport": sport,
        }


@mcp.tool()
async def update_workout(
    workout_id: int,
    title: str | None = None,
    description: str | None = None,
    date: str | None = None,
    sport: str | None = None,
    duration_minutes: float | None = None,
    distance_km: float | None = None,
    tss_planned: float | None = None,
) -> dict[str, Any]:
    """Update an existing workout. Fetches current data, merges changes, and saves.

    Args:
        workout_id: The workout ID to update.
        title: New title.
        description: New description.
        date: New date (YYYY-MM-DD).
        sport: New sport type.
        duration_minutes: New planned duration in minutes.
        distance_km: New planned distance in km.
        tss_planned: New planned TSS.
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()

        # Fetch existing workout (TP requires full object on PUT)
        get_endpoint = f"/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        existing = await client.get(get_endpoint)
        if not existing or not isinstance(existing, dict):
            raise TPAPIError(f"Workout {workout_id} not found", 404)

        # Merge changes
        if title is not None:
            existing["title"] = title
        if description is not None:
            existing["description"] = description
        if date is not None:
            existing["workoutDay"] = f"{date}T00:00:00"
        if sport is not None:
            if sport not in SPORT_TYPES:
                raise TPAPIError(f"Unknown sport '{sport}'. Valid: {', '.join(SPORT_TYPES)}")
            fam, val = SPORT_TYPES[sport]
            existing["workoutTypeFamilyId"] = fam
            existing["workoutTypeValueId"] = val
        if duration_minutes is not None:
            existing["totalTimePlanned"] = duration_minutes / 60.0
        if distance_km is not None:
            existing["distancePlanned"] = distance_km * 1000
        if tss_planned is not None:
            existing["tssPlanned"] = tss_planned

        result = await client.put(get_endpoint, json=existing)

        return {
            "success": True,
            "workout_id": workout_id,
            "updated_fields": [
                k for k, v in {
                    "title": title, "description": description, "date": date,
                    "sport": sport, "duration_minutes": duration_minutes,
                    "distance_km": distance_km, "tss_planned": tss_planned,
                }.items() if v is not None
            ],
        }


@mcp.tool()
async def delete_workout(workout_id: int) -> dict[str, Any]:
    """Delete a workout by ID.

    Args:
        workout_id: The workout ID to delete.
    """
    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        await client.delete(endpoint)
        return {"success": True, "deleted_workout_id": workout_id}


@mcp.tool()
async def log_metrics(
    date: str,
    weight_kg: float | None = None,
    pulse: int | None = None,
    hrv: float | None = None,
    sleep_hours: float | None = None,
    spo2: float | None = None,
    steps: int | None = None,
    injury: int | None = None,
) -> dict[str, Any]:
    """Log health metrics for a date.

    Args:
        date: Date (YYYY-MM-DD).
        weight_kg: Body weight in kg.
        pulse: Resting heart rate in bpm.
        hrv: Heart rate variability.
        sleep_hours: Hours of sleep.
        spo2: Blood oxygen saturation (%).
        steps: Step count.
        injury: Injury severity (1-10 scale).
    """
    values: dict[str, float] = {}
    if weight_kg is not None:
        values["weight_kg"] = weight_kg
    if pulse is not None:
        values["pulse"] = float(pulse)
    if hrv is not None:
        values["hrv"] = hrv
    if sleep_hours is not None:
        values["sleep_hours"] = sleep_hours
    if spo2 is not None:
        values["spo2"] = spo2
    if steps is not None:
        values["steps"] = float(steps)
    if injury is not None:
        values["injury"] = float(injury)

    if not values:
        raise TPAPIError("At least one metric must be provided")

    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()

        details = []
        for key, value in values.items():
            meta = METRIC_TYPES[key]
            details.append({
                "type": meta["type"],
                "label": meta["label"],
                "value": value,
                "time": f"{date}T12:00:00",
                "temporaryId": 0,
                "units": meta["units"],
                "formatedUnits": meta["units"],
            })

        payload = {
            "athleteId": athlete_id,
            "timeStamp": f"{date}T00:00:00",
            "id": None,
            "details": details,
        }

        endpoint = f"/metrics/v3/athletes/{athlete_id}/consolidatedtimedmetric"
        await client.post(endpoint, json=payload)

        return {
            "success": True,
            "date": date,
            "logged": list(values.keys()),
        }


@mcp.tool()
async def add_workout_comment(workout_id: int, comment: str) -> dict[str, Any]:
    """Add a comment to a workout.

    Args:
        workout_id: The workout ID.
        comment: Comment text.
    """
    if not comment.strip():
        raise TPAPIError("Comment must not be empty")

    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        endpoint = f"/fitness/v2/athletes/{athlete_id}/workouts/{workout_id}/comments"
        await client.post(endpoint, json={"value": comment.strip()})
        return {"success": True, "workout_id": workout_id, "comment": comment.strip()}
