#!/usr/bin/env python3
"""Create the 14-week JD Marathon + FightCamp training plan in TrainingPeaks.

Deletes existing planned workouts in the date range, then creates all new
workouts with structured steps on quality days (for Garmin watch sync).
"""

import asyncio
import sys
from datetime import date, timedelta
from typing import Any

sys.path.insert(0, "src")

from training_peaks_mcp.client import TPClient
from training_peaks_mcp.constants import MILE_TO_KM, SPORT_TYPES
from training_peaks_mcp.structure import (
    build_step,
    build_repetition,
    build_wire_structure,
    continuous_threshold_template,
    interval_template,
    strides_template,
    threshold_template,
    ZONE_EASY,
    ZONE_STRIDE,
    ZONE_THRESHOLD,
    ZONE_WARMUP,
)
PLAN_START = date(2026, 8, 24)
PLAN_END = date(2026, 11, 29)

# Quality session descriptions (for workout description field)
QUALITY_DESCRIPTIONS: dict[str, str] = {
    "3x8 T": "Warmup 1-2 mi easy, then 3x8 min at Threshold pace with 2 min jog recovery between reps. Cooldown 1 mi easy.",
    "2x12 T": "Warmup 1-2 mi easy, then 2x12 min at Threshold pace with 3 min jog recovery. Cooldown 1 mi easy.",
    "3x10 T": "Warmup 1-2 mi easy, then 3x10 min at Threshold pace with 2 min jog recovery. Cooldown 1 mi easy.",
    "strides": "Easy run with 4-6 strides (20-30 sec pickups at fast but controlled pace, full recovery between).",
    "20-25 min T": "Warmup 1-2 mi easy, then 20-25 min continuous at Threshold pace. Cooldown 1 mi easy.",
    "5x800 I": "Warmup 1-2 mi easy, then 5x800m at Interval pace (5K effort) with 400m jog recovery. Cooldown 1 mi easy.",
    "2x15 min T": "Warmup 1-2 mi easy, then 2x15 min at Threshold pace with 3 min jog recovery. Cooldown 1 mi easy.",
    "5x1K I": "Warmup 1-2 mi easy, then 5x1K at Interval pace (5K effort) with 400m jog recovery. Cooldown 1 mi easy.",
    "30 min T": "Warmup 1-2 mi easy, then 30 min continuous at Threshold pace. Cooldown 1 mi easy.",
    "2x10 min T": "Warmup 1-2 mi easy, then 2x10 min at Threshold pace with 2 min jog recovery. Cooldown 1 mi easy.",
    "short T/strides": "Easy run with a short 10 min Threshold segment and 4 strides. Keep it light — marathon in 5 days.",
}
# "3x10 min T" is an alias for "3x10 T"
QUALITY_DESCRIPTIONS["3x10 min T"] = QUALITY_DESCRIPTIONS["3x10 T"]

# Quality session structured workout templates
_3x10_T = threshold_template(3, 600, 120)
QUALITY_STRUCTURES: dict[str, str] = {
    "3x8 T": threshold_template(3, 480, 120),
    "2x12 T": threshold_template(2, 720, 180),
    "3x10 T": _3x10_T,
    "3x10 min T": _3x10_T,
    "2x15 min T": threshold_template(2, 900, 180),
    "2x10 min T": threshold_template(2, 600, 120),
    "20-25 min T": continuous_threshold_template(1320),
    "30 min T": continuous_threshold_template(1800),
    "5x800 I": interval_template(5, 195, 150, "800m Interval"),
    "5x1K I": interval_template(5, 240, 150, "1K Interval"),
    "strides": strides_template(),
    "short T/strides": build_wire_structure([
        build_step("Warm Up", 600, "warmUp", *ZONE_WARMUP),
        build_step("Threshold", 600, "active", *ZONE_THRESHOLD),
        build_step("Easy Jog", 120, "rest", *ZONE_EASY),
        build_repetition(4, [
            build_step("Stride", 25, "active", *ZONE_STRIDE),
            build_step("Walk Recovery", 75, "rest", *ZONE_EASY),
        ]),
        build_step("Cool Down", 300, "coolDown", *ZONE_WARMUP),
    ]),
}


# ── Plan builder ─────────────────────────────────────────────────────────────


def _add(
    workouts: list[dict[str, Any]],
    dt: date,
    sport: str,
    miles: float | None,
    title: str,
    desc: str = "",
    structure: str | None = None,
) -> None:
    """Append a workout dict to the plan."""
    w: dict[str, Any] = {"date": dt.isoformat(), "sport": sport, "title": title}
    if desc:
        w["description"] = desc
    if miles is not None:
        w["distance_km"] = miles * MILE_TO_KM
    if structure is not None:
        w["structure"] = structure
    workouts.append(w)


def _add_fc(
    workouts: list[dict[str, Any]],
    dt: date,
    light: bool = False,
) -> None:
    """Append a Hiit (FightCamp) workout."""
    desc = "Light FightCamp session" if light else "FightCamp session"
    _add(workouts, dt, "Other", None, "Hiit", desc)


def _standard_week(
    workouts: list[dict[str, Any]],
    start: date,
    mon_mi: float,
    tue_mi: float,
    tue_quality: str,
    wed_mi: float,
    thu_mi: float,
    fri_mi: float,
    sat_mi: float,
    fc_days: dict[int, bool] | None = None,
    sat_title: str = "Long Run",
    sat_desc: str = "Easy pace long run",
) -> None:
    """Generate a standard training week.

    Args:
        fc_days: Map of weekday (0=Mon) to light flag. None = FC on Mon-Fri (all full).
            Example: {0: False, 1: False, 2: True} = FC Mon(full), Tue(full), Wed(light).
    """
    if fc_days is None:
        fc_days = {0: False, 1: False, 2: False, 3: False, 4: False}

    # Mon/Wed/Thu/Fri easy runs
    easy_days = {0: mon_mi, 2: wed_mi, 3: thu_mi, 4: fri_mi}
    for day_offset, miles in easy_days.items():
        d = start + timedelta(days=day_offset)
        _add(workouts, d, "Run", miles, "Easy Run", "Easy pace")
        if day_offset in fc_days:
            _add_fc(workouts, d, light=fc_days[day_offset])

    # Tuesday quality
    d = start + timedelta(days=1)
    tue_title = f"JD Quality - {tue_quality}"
    tue_desc = QUALITY_DESCRIPTIONS.get(tue_quality, f"Quality session: {tue_quality}")
    tue_structure = QUALITY_STRUCTURES.get(tue_quality)
    _add(workouts, d, "Run", tue_mi, tue_title, tue_desc, tue_structure)
    if 1 in fc_days:
        _add_fc(workouts, d, light=fc_days[1])

    # Saturday long run
    _add(workouts, start + timedelta(days=5), "Run", sat_mi, sat_title, sat_desc)

    # Sunday rest
    _add(workouts, start + timedelta(days=6), "DayOff", None, "Rest Day", "Recovery day")


def build_plan() -> list[dict[str, Any]]:
    """Build the full 14-week plan as a list of workout dicts."""
    workouts: list[dict[str, Any]] = []
    full_fc = None  # default: Mon-Fri, all full intensity

    # Weeks 1-11: standard weeks with full FC
    week_data = [
        # (start, mon, tue, quality, wed, thu, fri, sat)
        (date(2026, 8, 24), 3, 4, "3x8 T", 3, 2, 3, 8),
        (date(2026, 8, 31), 3, 5, "2x12 T", 3, 2, 3, 9),
        (date(2026, 9, 7), 3, 6, "3x10 T", 3, 3, 3, 10),
        (date(2026, 9, 14), 3, 4, "strides", 3, 2, 4, 8),
        (date(2026, 9, 21), 3, 6, "20-25 min T", 3, 3, 4, 11),
        (date(2026, 9, 28), 3, 6, "5x800 I", 3, 3, 5, 12),
        (date(2026, 10, 5), 4, 6, "3x10 min T", 3, 3, 6, 13),
        (date(2026, 10, 12), 3, 5, "strides", 3, 3, 5, 10),
        (date(2026, 10, 19), 4, 6, "2x15 min T", 3, 3, 6, 14),
        (date(2026, 10, 26), 4, 6, "5x1K I", 3, 4, 6, 15),
        (date(2026, 11, 2), 4, 7, "30 min T", 3, 4, 6, 16),
    ]
    for start, mon, tue, quality, wed, thu, fri, sat in week_data:
        _standard_week(workouts, start, mon, tue, quality, wed, thu, fri, sat, full_fc)

    # Week 12: taper begins — light FC on Mon/Wed/Fri, full on Tue/Thu
    _standard_week(
        workouts, date(2026, 11, 9), 4, 6, "2x10 min T", 3, 3, 4, 12,
        fc_days={0: True, 1: False, 2: True, 3: False, 4: True},
    )

    # Week 13: race week — custom taper into marathon Sunday
    s = date(2026, 11, 16)
    _add(workouts, s, "Run", 3, "Easy Run", "Easy pace - marathon week")
    _add_fc(workouts, s, light=True)
    tue_struct = QUALITY_STRUCTURES["short T/strides"]
    _add(workouts, s + timedelta(days=1), "Run", 4, "JD Quality - short T/strides",
         QUALITY_DESCRIPTIONS["short T/strides"], tue_struct)
    _add_fc(workouts, s + timedelta(days=1), light=True)
    _add(workouts, s + timedelta(days=2), "Run", 3, "Easy Run", "Easy shakeout run")
    _add(workouts, s + timedelta(days=3), "Run", 2, "Easy Run", "Short easy shakeout")
    _add(workouts, s + timedelta(days=4), "Run", 2, "Easy Run", "Pre-race shakeout - stay loose")
    _add(workouts, s + timedelta(days=5), "Run", 2, "Easy Run", "Day before marathon - very short and easy")
    _add(workouts, s + timedelta(days=6), "Race", 26.2, "MARATHON",
         "Marathon day! Trust your training. Target: enjoy the race.")

    # Week 14: recovery + half marathon
    s = date(2026, 11, 23)
    _add(workouts, s, "DayOff", None, "Rest Day", "Recovery from marathon")
    _add(workouts, s + timedelta(days=1), "Run", 2, "Recovery Run", "Very easy recovery run")
    _add(workouts, s + timedelta(days=2), "Run", 3, "Easy Run", "Easy recovery run")
    _add(workouts, s + timedelta(days=3), "Run", 2, "Easy Run + Strides",
         "Easy run with 4 strides to shake out the legs before the half marathon.")
    _add(workouts, s + timedelta(days=4), "DayOff", None, "Rest Day", "Pre-race rest")
    _add(workouts, s + timedelta(days=5), "Race", 13.1, "HALF MARATHON",
         "Half marathon! Run relaxed off marathon fitness.")
    _add(workouts, s + timedelta(days=6), "DayOff", None, "Rest Day", "Recovery day")

    return workouts


# ── API operations ───────────────────────────────────────────────────────────


async def delete_planned_workouts(client: TPClient, athlete_id: int) -> int:
    """Delete all planned (non-completed) workouts in the plan date range."""
    data = await client.get(
        f"/fitness/v6/athletes/{athlete_id}/workouts/{PLAN_START}/{PLAN_END}"
    )
    if not data:
        return 0

    existing = data if isinstance(data, list) else [data]
    planned = [w for w in existing if not (w.get("completedDate") or w.get("totalTime"))]
    completed_count = len(existing) - len(planned)
    print(f"Found {len(planned)} planned workouts to delete (preserving {completed_count} completed)")

    for i, w in enumerate(planned):
        wid = w["workoutId"]
        day = (w.get("workoutDay") or "").split("T")[0]
        title = w.get("title", "Untitled")
        await client.delete(f"/fitness/v6/athletes/{athlete_id}/workouts/{wid}")
        print(f"  Deleted {i + 1}/{len(planned)}: {day} - {title}")

    return len(planned)


async def create_workouts(
    client: TPClient, athlete_id: int, plan: list[dict[str, Any]]
) -> tuple[int, int]:
    """Create all workouts from the plan. Returns (created, errors)."""
    created = errors = 0
    for w in plan:
        family_id, type_id = SPORT_TYPES[w["sport"]]
        payload: dict[str, Any] = {
            "athleteId": athlete_id,
            "workoutDay": f"{w['date']}T00:00:00",
            "workoutTypeFamilyId": family_id,
            "workoutTypeValueId": type_id,
            "title": w["title"],
        }
        if w.get("description"):
            payload["description"] = w["description"]
        if w.get("distance_km"):
            payload["distancePlanned"] = w["distance_km"] * 1000
        if w.get("structure"):
            payload["structure"] = w["structure"]

        try:
            result = await client.post(
                f"/fitness/v6/athletes/{athlete_id}/workouts", json=payload
            )
            created += 1
            wid = result.get("workoutId") if isinstance(result, dict) else "?"
            print(f"  Created {created}/{len(plan)}: {w['date']} - {w['title']} (id={wid})")
        except Exception as e:
            errors += 1
            print(f"  ERROR creating {w['date']} - {w['title']}: {e}")

    return created, errors


async def main():
    plan = build_plan()
    print(f"Plan has {len(plan)} workouts to create")

    async with TPClient() as client:
        athlete_id = await client.get_athlete_id()
        print(f"Athlete ID: {athlete_id}")

        print("\n--- Deleting existing planned workouts ---")
        await delete_planned_workouts(client, athlete_id)

        print(f"\n--- Creating {len(plan)} new workouts ---")
        created, errors = await create_workouts(client, athlete_id, plan)

        print(f"\n--- Done! Created {created} workouts, {errors} errors ---")


if __name__ == "__main__":
    asyncio.run(main())
