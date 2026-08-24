"""Shared constants for TrainingPeaks MCP server."""

from typing import Any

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

# Miles to kilometres conversion factor
MILE_TO_KM = 1.60934
