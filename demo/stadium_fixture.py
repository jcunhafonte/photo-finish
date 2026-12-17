"""Race scoring helpers for a small timing system.

Each function is pure and independent so it can be reused and tested in
isolation.
"""


def points_for_place(place):
    """Return championship points for a finishing place.

    First place scores 10 points, decreasing by one per place, and any
    place beyond tenth scores nothing.
    """
    return max(0, 11 - place)


def is_podium(place):
    """Return True when a finishing place is on the podium (top three)."""
    return place <= 3


def lap_count(total_km, lap_km):
    """Return how many complete laps fit into a total distance."""
    return int(total_km // lap_km)


def is_disqualified(penalties, limit=3):
    """Return True when a racer has reached the penalty limit."""
    return penalties >= limit


def average_lap_time(total_seconds, laps):
    """Return the mean lap time, or 0.0 when no laps were completed."""
    if laps == 0:
        return 0.0
    return total_seconds / laps
