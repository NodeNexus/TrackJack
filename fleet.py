"""Simulated rides around Nagpur, so the operator screen can be tried without any phones.

A position is worked out from the clock alone. There is no background thread, and
several server processes always agree with each other.
"""
from dataclasses import dataclass

from risk import distance_m

LAP_S = 15 * 60  # every ride starts again after this long


@dataclass(frozen=True)
class SimulatedRide:
    id: str
    rider: str
    driver: str
    plate: str
    destination: str
    route: tuple
    speed_kmh: float
    stop_at_s: int = 0       # stops moving at this moment of the lap
    stray_at_s: int = 0      # starts to leave the route at this moment of the lap


RIDES = (
    SimulatedRide("SIM-1", "Ananya (simulated)", "Suresh", "MH31 XX 0001", "Dharampeth",
                  ((21.1530, 79.0890), (21.1498, 79.0806), (21.1440, 79.0735), (21.1391, 79.0650), (21.1356, 79.0603)), 22),
    SimulatedRide("SIM-2", "Kavita (simulated)", "Rajesh", "MH31 XX 0002", "Nagpur airport",
                  ((21.1458, 79.0882), (21.1330, 79.0800), (21.1195, 79.0700), (21.1060, 79.0610), (21.0922, 79.0560)), 28, stray_at_s=240),
    SimulatedRide("SIM-3", "Rohan (simulated)", "Vikram", "MH31 XX 0003", "Manewada",
                  ((21.1540, 79.0980), (21.1430, 79.1040), (21.1290, 79.1100), (21.1120, 79.1150), (21.0950, 79.1200)), 26, stop_at_s=300),
    SimulatedRide("SIM-4", "Meera (simulated)", "Sneha", "MH31 XX 0004", "Koradi Road",
                  ((21.1500, 79.0800), (21.1640, 79.0830), (21.1790, 79.0850), (21.1950, 79.0880)), 24),
)
STRAY_STEP = 0.0000045   # degrees per second, east: a slow drift away from the planned road


def along(route, metres):
    """The point that is this many metres from the start of a route."""
    for start, end in zip(route, route[1:]):
        length = distance_m(start, end)
        if metres <= length:
            part = metres / length
            return start[0] + (end[0] - start[0]) * part, start[1] + (end[1] - start[1]) * part
        metres -= length
    return route[-1]


def position(ride, now):
    """Where a simulated ride is, how fast it moves, how long it has stood still, and its lap number."""
    lap, seconds = divmod(now, LAP_S)
    moving = min(seconds, ride.stop_at_s) if ride.stop_at_s else seconds
    metres = moving * ride.speed_kmh / 3.6
    lat, lon = along(ride.route, metres)
    if ride.stray_at_s and seconds > ride.stray_at_s:
        lon += (seconds - ride.stray_at_s) * STRAY_STEP * 5
    stopped = seconds - moving
    return {"lat": lat, "lon": lon, "speed_kmh": 0 if stopped else ride.speed_kmh, "stopped_s": stopped, "lap": int(lap),
            "arrived": metres >= sum(map(distance_m, ride.route, ride.route[1:])) and not ride.stop_at_s and not ride.stray_at_s}
