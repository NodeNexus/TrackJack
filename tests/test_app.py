import re
import time

import pytest

import app as trackjack

HERE, THERE = {"lat": 21.10, "lon": 79.00}, [21.10, 79.10]
RIDE = {**HERE, "route": [[21.10, 79.00], THERE], "destination": "Mall", "plate": "MH31"}


@pytest.fixture(scope="session")
def fast_passwords():
    original = trackjack.generate_password_hash
    trackjack.generate_password_hash = lambda password: original(password, "pbkdf2:sha256:1")


@pytest.fixture
def app(tmp_path, fast_passwords):
    return trackjack.create_app({"TESTING": True, "SECRET_KEY": "test", "DATABASE": str(tmp_path / "test.db"), "DEMO": False})


class Person:
    def __init__(self, app, name=None, role="passenger"):
        self.client = app.test_client()
        self.get = self.client.get
        if name:
            self.post("/register", {"username": name, "password": "long enough", "phone": "+91 98765 43210"})
            with app.app_context():
                trackjack.save("UPDATE users SET role = ? WHERE username = ?", role, name)

    def post(self, url, data=None, **kwargs):
        token = re.search(r'name="form-token" content="([^"]+)"', self.get("/").text)[1]
        return self.client.post(url, data=data, headers={"X-Form-Token": token}, **kwargs)

    def api(self, url, **body):
        return self.post(url, json=body)

    def incidents(self):
        return self.get("/api/operations").json["incidents"]


@pytest.fixture
def rider(app):
    return Person(app, "asha")


@pytest.fixture
def operator(app):
    return Person(app, "olu", "operator")


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1_800_000_000 - 1_800_000_000 % 86400 + 6.5 * 3600  # noon in India
    monkeypatch.setattr(trackjack.time, "time", lambda: Clock.now)
    return Clock


def test_nobody_can_register_as_an_admin(app):
    person = Person(app)
    person.post("/register", {"username": "eve", "password": "long enough", "role": "admin"})
    assert person.get("/admin").status_code == 403
    assert person.get("/api/operations").status_code == 403


def test_there_are_no_default_accounts(app):
    assert Person(app).post("/login", {"username": "admin", "password": "admin123"}).status_code == 401


def test_demo_accounts_exist_only_in_demo_mode(tmp_path, fast_passwords):
    demo = trackjack.create_app({"TESTING": True, "SECRET_KEY": "x", "DATABASE": str(tmp_path / "demo.db"), "DEMO": True})
    person = Person(demo)
    assert person.post("/login", {"username": "operator1", "password": "operator123"}).location == "/operations"
    rides = person.get("/api/operations").json["rides"]
    assert len(rides) == 4 and all(ride["simulated"] for ride in rides)


@pytest.mark.parametrize("url", ["/api/operations", "/api/ride"])
def test_data_needs_an_account(app, url):
    assert Person(app).get(url).status_code == 401


def test_login_is_limited(app, rider):
    person = Person(app)
    for _ in range(5):
        assert person.post("/login", {"username": "asha", "password": "wrong"}).status_code == 401
    assert person.post("/login", {"username": "asha", "password": "long enough"}).status_code == 429


def test_posts_need_our_token(rider):
    assert rider.client.post("/api/ride", json=RIDE).status_code == 400
    assert rider.get("/api/ride").json == {"ride": None}


def test_a_wrong_turn_reaches_the_operator_and_the_answer_comes_back(clock, rider, operator):
    assert rider.api("/api/ride", **RIDE).status_code == 201
    assert rider.api("/api/ride", **RIDE).status_code == 409
    clock.now += 60
    assert rider.api("/api/ride/position", lat=21.10, lon=79.01).json["ride"]["level"] == "safe"
    assert operator.incidents() == []
    clock.now += 60
    assert rider.api("/api/ride/position", lat=21.106, lon=79.02).json["ride"]["level"] == "critical"
    rider.api("/api/ride/position", lat=21.107, lon=79.02)
    [incident] = operator.incidents()  # one incident, not one per position
    assert (incident["rider"], incident["phone"], incident["level"]) == ("asha", "+91 98765 43210", "critical")

    volunteer = operator.get("/api/operations").json["volunteers"][0]
    assert operator.api(f"/api/incidents/{incident['id']}", volunteer_id=volunteer["id"]).status_code == 200
    assert rider.get("/api/ride").json["incident"] == {"kind": "Ride looks wrong", "status": "assigned", "volunteer": volunteer["name"]}
    assert operator.api(f"/api/incidents/{incident['id']}", resolve=True).status_code == 200
    rider.api("/api/ride/position", lat=21.107, lon=79.02)
    assert operator.incidents() == []


def test_standing_still_becomes_an_alarm(clock, rider):
    rider.api("/api/ride", **RIDE)
    levels = []
    for _ in range(10):
        clock.now += 60
        levels.append(rider.api("/api/ride/position", lat=21.10, lon=79.0001).json["ride"]["level"])
    assert levels[0] == "safe" and levels[-1] == "high"
    clock.now += 60
    assert rider.api("/api/ride/position", lat=21.10, lon=79.01).json["ride"]["level"] == "safe"


def test_a_quiet_phone_opens_an_incident(clock, rider, operator):
    rider.api("/api/ride", **RIDE)
    clock.now += 119
    assert operator.incidents() == []
    clock.now += 5
    assert [item["kind"] for item in operator.incidents()] == ["No signal"]


def test_panic_works_without_a_ride(clock, rider, operator):
    assert rider.api("/api/ride/panic", **HERE).status_code == 201
    [incident] = operator.incidents()
    assert (incident["kind"], incident["level"]) == ("Panic button", "critical")


def test_panic_uses_the_ride_position_when_the_phone_sends_none(clock, rider, operator):
    rider.api("/api/ride", **RIDE)
    assert rider.api("/api/ride/panic").status_code == 201
    assert operator.incidents()[0]["lat"] == HERE["lat"]


@pytest.mark.parametrize("change", [{"lat": 91}, {"lon": "x"}, {"lat": "nan"}, {"route": []}, {"route": [[1, 2]]}, {"route": [[1, 2], [3]]}, {"route": [[21.1, 79.0]] * 2001}])
def test_bad_rides_are_refused(rider, change):
    assert rider.api("/api/ride", **{**RIDE, **change}).status_code == 400


def test_people_cannot_touch_each_others_data(app, rider):
    rider.post("/contacts", {"name": "Mum", "phone": "+91 11111 11111"})
    other = Person(app, "ben")
    other.post("/contacts/1/delete")
    assert "Mum" in rider.get("/ride").text and "Mum" not in other.get("/ride").text
    assert other.api("/api/incidents/1", resolve=True).status_code == 403


def test_admin_tools(app, clock, rider):
    admin = Person(app, "root", "admin")
    admin.post("/admin/zone", {"name": "<b>Bridge</b>", "kind": "risk", "lat": "21.1", "lon": "79.0", "radius_m": "500"})
    page = admin.get("/admin").text
    assert "&lt;b&gt;Bridge" in page
    admin.post("/admin/role", {"id": "1", "role": "operator"})
    assert rider.get("/operations").status_code == 200
    assert admin.post("/admin/zone", {"name": "x", "kind": "risk", "lat": "0", "lon": "0", "radius_m": "1"}).status_code == 400
    rider.api("/api/ride/panic", **HERE)
    lines = admin.get("/admin/incidents.csv").text.splitlines()
    assert len(lines) == 2 and "Panic button" in lines[1]


def test_csv_cells_cannot_be_formulas(app):
    admin = Person(app, "root", "admin")
    with app.app_context(), app.test_request_context():
        trackjack.open_incident("x", "1", "=cmd()", "", "Test", "high", "-1", 0, 0)
    assert "'=cmd()" in admin.get("/admin/incidents.csv").text


def test_create_admin_command(app):
    runner = app.test_cli_runner()
    assert "Error" in runner.invoke(args=["create-admin", "root", "--password", "short"]).output
    runner.invoke(args=["create-admin", "root", "--password", "long enough"])
    person = Person(app)
    person.post("/login", {"username": "root", "password": "long enough"})
    assert person.get("/admin").status_code == 200


def test_pages_open(app, operator, rider):
    assert [Person(app).get(url).status_code for url in ("/", "/login", "/register")] == [200, 200, 200]
    assert rider.get("/ride").status_code == 200 and operator.get("/operations").status_code == 200
