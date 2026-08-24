"""Build TrainingPeaks structured workout wire format.

The TP v6 API expects the `structure` field as a JSON string containing:
- Blocks (steps wrapped in containers with begin/end offsets)
- A polyline array for the visual intensity chart
- Metadata fields (primaryLengthMetric, primaryIntensityMetric, etc.)

Intensity targets are expressed as % of threshold HR by default.
"""

import json
from typing import Any

# Default HR zone targets (% of threshold HR)
ZONE_WARMUP = (50, 70)
ZONE_EASY = (65, 75)
ZONE_THRESHOLD = (88, 92)
ZONE_INTERVAL = (95, 100)
ZONE_STRIDE = (90, 100)


def build_step(
    name: str,
    duration_seconds: int,
    intensity_class: str,
    intensity_min: int = 0,
    intensity_max: int = 0,
) -> dict[str, Any]:
    """Create a single step in the simplified input format."""
    return {
        "name": name,
        "type": "step",
        "duration_seconds": duration_seconds,
        "intensity_min": intensity_min,
        "intensity_max": intensity_max,
        "intensityClass": intensity_class,
    }


def build_repetition(
    reps: int,
    steps: list[dict[str, Any]],
    name: str = "",
) -> dict[str, Any]:
    """Create a repetition block in the simplified input format."""
    return {
        "type": "repetition",
        "name": name,
        "reps": reps,
        "steps": steps,
    }


def _step_to_wire(step: dict[str, Any]) -> dict[str, Any]:
    """Convert a simplified step to wire format."""
    targets: list[dict[str, Any]] = []
    if step.get("intensity_min") is not None and step.get("intensity_max") is not None:
        targets.append({"minValue": step["intensity_min"], "maxValue": step["intensity_max"]})

    return {
        "name": step.get("name", ""),
        "type": "step",
        "length": {"value": step["duration_seconds"], "unit": "second"},
        "targets": targets,
        "intensityClass": step["intensityClass"],
        "openDuration": False,
    }


def _block_duration(block: dict[str, Any]) -> int:
    """Calculate total duration of a block in seconds."""
    if block["type"] == "step":
        return block["duration_seconds"]
    elif block["type"] == "repetition":
        step_total = sum(s["duration_seconds"] for s in block["steps"])
        return step_total * block["reps"]
    return 0


def _polyline_bar(
    t_start: float,
    t_end: float,
    intensity_max: float,
    polyline: list[list[float]],
) -> None:
    """Append a rectangular bar to the polyline."""
    i = intensity_max / 100.0
    polyline.extend([
        [round(t_start, 6), 0.0],
        [round(t_start, 6), round(i, 4)],
        [round(t_end, 6), round(i, 4)],
        [round(t_end, 6), 0.0],
    ])


def build_wire_structure(
    steps: list[dict[str, Any]],
    primary_intensity_metric: str = "percentOfThresholdHr",
) -> str:
    """Convert simplified steps to the TP wire format JSON string.

    Args:
        steps: List of step/repetition dicts from build_step/build_repetition.
        primary_intensity_metric: One of "percentOfFtp", "percentOfThresholdHr",
            "paceInSecsPerKm", "paceInSecsPerMile".

    Returns:
        JSON string ready to set as the workout's `structure` field.
    """
    total_duration = sum(_block_duration(b) for b in steps)
    if total_duration == 0:
        total_duration = 1  # avoid division by zero

    wire_blocks: list[dict[str, Any]] = []
    polyline: list[list[float]] = []
    offset = 0

    for block in steps:
        begin = offset

        if block["type"] == "step":
            duration = block["duration_seconds"]
            end = begin + duration

            t_start = begin / total_duration
            t_end = end / total_duration
            _polyline_bar(t_start, t_end, block.get("intensity_max", 50), polyline)

            wire_blocks.append({
                "type": "step",
                "length": {"value": 1, "unit": "repetition"},
                "steps": [_step_to_wire(block)],
                "begin": begin,
                "end": end,
            })
            offset = end

        elif block["type"] == "repetition":
            reps = block["reps"]
            rep_steps = block["steps"]
            rep_duration = sum(s["duration_seconds"] for s in rep_steps)
            end = begin + (rep_duration * reps)

            # Build polyline for each rep
            for r in range(reps):
                rep_offset = begin + (r * rep_duration)
                for s in rep_steps:
                    s_start = rep_offset
                    s_end = rep_offset + s["duration_seconds"]
                    t_start = s_start / total_duration
                    t_end = s_end / total_duration
                    _polyline_bar(t_start, t_end, s.get("intensity_max", 50), polyline)
                    rep_offset = s_end

            wire_blocks.append({
                "type": "repetition",
                "length": {"value": reps, "unit": "repetition"},
                "steps": [_step_to_wire(s) for s in rep_steps],
                "begin": begin,
                "end": end,
            })
            offset = end

    wire = {
        "structure": wire_blocks,
        "polyline": polyline,
        "primaryLengthMetric": "duration",
        "primaryIntensityMetric": primary_intensity_metric,
        "primaryIntensityTargetOrRange": "range",
    }

    return json.dumps(wire)


# ── Template helpers ─────────────────────────────────────────────────────────


def threshold_template(
    reps: int,
    work_seconds: int,
    rest_seconds: int,
    warmup_seconds: int = 600,
    cooldown_seconds: int = 600,
) -> str:
    """Build a standard threshold workout: warmup → reps×(threshold + jog) → cooldown."""
    return build_wire_structure([
        build_step("Warm Up", warmup_seconds, "warmUp", *ZONE_WARMUP),
        build_repetition(reps, [
            build_step("Threshold", work_seconds, "active", *ZONE_THRESHOLD),
            build_step("Jog Recovery", rest_seconds, "rest", *ZONE_EASY),
        ]),
        build_step("Cool Down", cooldown_seconds, "coolDown", *ZONE_WARMUP),
    ])


def continuous_threshold_template(
    work_seconds: int,
    warmup_seconds: int = 600,
    cooldown_seconds: int = 600,
) -> str:
    """Build a continuous threshold workout: warmup → sustained T → cooldown."""
    return build_wire_structure([
        build_step("Warm Up", warmup_seconds, "warmUp", *ZONE_WARMUP),
        build_step("Threshold", work_seconds, "active", *ZONE_THRESHOLD),
        build_step("Cool Down", cooldown_seconds, "coolDown", *ZONE_WARMUP),
    ])


def interval_template(
    reps: int,
    work_seconds: int,
    rest_seconds: int,
    work_name: str = "Interval",
    warmup_seconds: int = 600,
    cooldown_seconds: int = 600,
) -> str:
    """Build an interval workout: warmup → reps×(I-pace + jog) → cooldown."""
    return build_wire_structure([
        build_step("Warm Up", warmup_seconds, "warmUp", *ZONE_WARMUP),
        build_repetition(reps, [
            build_step(work_name, work_seconds, "active", *ZONE_INTERVAL),
            build_step("Jog Recovery", rest_seconds, "rest", *ZONE_EASY),
        ]),
        build_step("Cool Down", cooldown_seconds, "coolDown", *ZONE_WARMUP),
    ])


def strides_template(
    reps: int = 6,
    stride_seconds: int = 25,
    recovery_seconds: int = 75,
    easy_seconds: int = 600,
    warmup_seconds: int = 600,
    cooldown_seconds: int = 600,
) -> str:
    """Build a strides workout: warmup → easy run → reps×(stride + walk) → cooldown."""
    return build_wire_structure([
        build_step("Warm Up", warmup_seconds, "warmUp", *ZONE_WARMUP),
        build_step("Easy Run", easy_seconds, "active", *ZONE_EASY),
        build_repetition(reps, [
            build_step("Stride", stride_seconds, "active", *ZONE_STRIDE),
            build_step("Walk Recovery", recovery_seconds, "rest", *ZONE_EASY),
        ]),
        build_step("Cool Down", cooldown_seconds, "coolDown", *ZONE_WARMUP),
    ])
