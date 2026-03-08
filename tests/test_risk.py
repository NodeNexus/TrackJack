import pytest

import fleet
import risk

ROAD = [(21.10, 79.00), (21.10, 79.10)]  # ten kilometres, straight east


@pytest.mark.parametrize("a, b, metres", [((0, 0), (0, 1), 111195), ((21.1458, 79.0882), (21.1458, 79.0882), 0), ((28.6139, 77.2090), (19.0760, 72.8777), 1148000)])
def test_distance(a, b, metres):
    assert risk.distance_m(a, b) == pytest.approx(metres, rel=0.005, abs=0.01)


def test_distance_from_route_uses_the_line_not_the_corners():
    assert risk.distance_from_route_m((21.10, 79.05), ROAD) == pytest.approx(0, abs=0.5)
    assert risk.distance_from_route_m((21.101, 79.05), ROAD) == pytest.approx(111.2, abs=1)
    assert risk.distance_from_route_m((21.10, 79.11), ROAD) == pytest.approx(risk.distance_m((21.10, 79.11), ROAD[1]), rel=0.01)
    assert risk.distance_from_route_m((21.11, 79.0), [ROAD[0]]) == pytest.approx(1112, abs=2)
    assert risk.distance_from_route_m((21.11, 79.0), [ROAD[0], ROAD[0]]) == pytest.approx(1112, abs=2)


@pytest.mark.parametrize("off_route, stopped, hour, zone, level", [
    (0, 0, 12, None, "safe"),
    (60, 60, 12, None, "safe"),            # normal GPS error, waiting at a light
    (0, 0, 23, None, "low"),               # a normal ride at night is not an alarm
    (0, 0, 23, "risk", "medium"),          # nor is driving through a risk zone
    (0, 0, 12, "safe", "safe"),
    (500, 0, 12, None, "critical"),        # one serious sign is enough
    (0, 480, 12, None, "high"),
    (0, 480, 23, "risk", "critical"),
])
def test_levels(off_route, stopped, hour, zone, level):
    result = risk.assess(off_route, stopped, hour, zone and {"name": "Test", "kind": zone})
    assert result.level == level


def test_more_danger_never_lowers_the_score():
    scores = [risk.assess(metres, 0, 12).score for metres in range(0, 1000, 10)]
    assert scores == sorted(scores)


def test_reasons_start_with_the_most_serious():
    result = risk.assess(500, 200, 23, {"name": "Test", "kind": "caution"})
    assert result.reasons[0].startswith("500 m away") and len(result.reasons) == 4
    assert risk.assess(0, 0, 12).reasons == []


def test_the_most_serious_zone_wins():
    zones = [{"name": "A", "kind": "caution", "lat": 21.1, "lon": 79.0, "radius_m": 1000}, {"name": "B", "kind": "risk", "lat": 21.1, "lon": 79.0, "radius_m": 500}]
    assert risk.zone_at((21.1, 79.0), zones)["name"] == "B"
    assert risk.zone_at((21.107, 79.0), zones)["name"] == "A"
    assert risk.zone_at((22.0, 79.0), zones) is None


def levels_in_a_lap(ride):
    result = []
    for second in range(0, fleet.LAP_S, 10):
        place = fleet.position(ride, 1000 * fleet.LAP_S + second)
        result.append(risk.assess(risk.distance_from_route_m((place["lat"], place["lon"]), ride.route), place["stopped_s"], 12).level)
    return result


def test_simulated_rides_tell_their_story():
    calm, strays, stops, calm_too = (levels_in_a_lap(ride) for ride in fleet.RIDES)
    assert set(calm) == set(calm_too) == {"safe"}
    assert strays[0] == "safe" and strays[-1] == "critical"
    assert stops[0] == "safe" and stops[-1] == "high"
