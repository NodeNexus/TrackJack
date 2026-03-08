"""How risky is a ride right now?

Each warning sign gets a strength from 0 to 1 and a weight. They combine as
1 - (1 - a)(1 - b)..., so one serious sign is enough to raise an alarm, and
several small ones still add up.
"""
import math
from dataclasses import dataclass, field

EARTH_KM = 6371.0088
WEIGHTS = {"off_route": 0.75, "stopped": 0.60, "zone": 0.35, "night": 0.20}
LEVELS = [(0.70, "critical"), (0.50, "high"), (0.30, "medium"), (0.15, "low"), (0.0, "safe")]
ALARM_LEVELS = {"critical", "high"}

OFF_ROUTE_IGNORE_M, OFF_ROUTE_FULL_M = 80, 500    # GPS is often wrong by tens of metres
STOP_IGNORE_S, STOP_FULL_S = 90, 480              # shorter than this is a traffic light
ZONE_STRENGTH = {"safe": 0.0, "caution": 0.45, "risk": 0.9}


@dataclass
class Risk:
    score: float
    level: str
    reasons: list = field(default_factory=list)


def distance_m(a, b):
    """Metres between two (latitude, longitude) points."""
    lat_a, lon_a, lat_b, lon_b = map(math.radians, (*a, *b))
    h = math.sin((lat_b - lat_a) / 2) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin((lon_b - lon_a) / 2) ** 2
    return 2000 * EARTH_KM * math.asin(math.sqrt(h))


def distance_from_route_m(point, route):
    """Metres from a point to the nearest part of a route, not just to its corner points."""
    if len(route) == 1:
        return distance_m(point, route[0])
    metres_per_degree = 1000 * EARTH_KM * math.pi / 180
    shrink = math.cos(math.radians(point[0]))
    flat = [((lon - point[1]) * metres_per_degree * shrink, (lat - point[0]) * metres_per_degree) for lat, lon in route]
    nearest = math.inf
    for (ax, ay), (bx, by) in zip(flat, flat[1:]):
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        along = 0 if length == 0 else max(0, min(1, -(ax * dx + ay * dy) / length))
        nearest = min(nearest, math.hypot(ax + along * dx, ay + along * dy))
    return nearest


def zone_at(point, zones):
    """The most serious zone that contains the point, or None."""
    inside = [zone for zone in zones if distance_m(point, (zone["lat"], zone["lon"])) <= zone["radius_m"]]
    return max(inside, key=lambda zone: ZONE_STRENGTH[zone["kind"]], default=None)


def ramp(value, start, full):
    return max(0.0, min(1.0, (value - start) / (full - start)))


def assess(off_route_m, stopped_s, hour, zone=None):
    """Combine the warning signs of a ride into one score, a level and the reasons."""
    signs = {
        "off_route": ramp(off_route_m, OFF_ROUTE_IGNORE_M, OFF_ROUTE_FULL_M),
        "stopped": ramp(stopped_s, STOP_IGNORE_S, STOP_FULL_S),
        "zone": ZONE_STRENGTH[zone["kind"]] if zone else 0.0,
        "night": 1.0 if hour >= 22 or hour < 5 else 0.0,
    }
    calm = math.prod(1 - WEIGHTS[name] * strength for name, strength in signs.items())
    score = round(1 - calm, 3)
    text = {
        "off_route": f"{round(off_route_m, -1):.0f} m away from the planned route",
        "stopped": f"Stopped for {stopped_s / 60:.0f} min",
        "zone": f"Inside the {zone['name']} {zone['kind']} zone" if zone else "",
        "night": "Travelling between 10 pm and 5 am",
    }
    order = sorted((name for name in signs if signs[name] > 0), key=lambda name: -WEIGHTS[name] * signs[name])
    level = next(name for limit, name in LEVELS if score >= limit)
    return Risk(score, level, [text[name] for name in order])
