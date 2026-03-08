# TrackJack

Watches over a taxi ride and raises an alarm when something looks wrong: a wrong turn, a long stop, a risky area at night.

**[Try it in your browser](https://nodenexus.github.io/TrackJack/)**

[![TrackJack, shown in its browser demo](https://nodenexus.github.io/TrackJack/preview.png)](https://nodenexus.github.io/TrackJack/)

## What it does

- Follows a ride on the map and compares it with the planned route.
- Combines the warning signs into one level, and always says why: "120 m away from the planned route".
- Gives the passenger a panic button that alerts the operators, offers to call 112, and prepares a text to trusted people.
- Shows operators all rides on one map, the most worrying first.
- Lets an administrator look after operators and zones, and save the incidents as a table.

## Run it

The example accounts exist only in the demo. For real use, leave `TRACKJACK_DEMO` out and create the first administrator with `flask --app app create-admin NAME`.

1. Get the code:
   ```bash
   git clone https://github.com/NodeNexus/TrackJack.git
   cd TrackJack
   pip install -r requirements.txt
   ```
2. Start it with example rides and accounts:
   ```bash
   # Windows PowerShell
   $env:TRACKJACK_DEMO = "1"; python app.py
   # Linux and macOS
   TRACKJACK_DEMO=1 python app.py
   ```
3. Open <http://127.0.0.1:5000> and sign in as `priya` / `passenger123`, `operator1` / `operator123` or `admin` / `admin123`.

## Warning signs

From 0.15 the level is low, from 0.30 medium, from 0.50 high and from 0.70 critical. High and critical raise the alarm.

| Sign | Starts at | Full strength | Weight |
|---|---|---|---|
| Away from the route | 80 m | 500 m | 0.75 |
| Stopped | 90 s | 8 min | 0.60 |
| Inside a zone | caution | risk | 0.35 |
| Night | 22:00 to 05:00 |  | 0.20 |

## Settings

Environment variables:

| Setting | Default | What it does |
|---|---|---|
| `TRACKJACK_DEMO` | off | 1 adds example accounts and four simulated rides. |
| `TRACKJACK_DB` | trackjack.db | Where the database is. |
| `SECRET_KEY` | new at every start | Set your own, or everyone is signed out after a restart. |
| `COOKIE_SECURE` | off | 1 when the site runs on https. |
| `HOST`, `PORT` | 127.0.0.1, 5000 | Where it listens. |

## How it works

Each sign has a strength from 0 to 1 and a weight. They combine as 1 − (1 − a)(1 − b)…, so one serious sign is enough for an alarm, and several small ones still add up. Small distances and short stops count as nothing, because GPS is often wrong by tens of metres and traffic lights exist.

## Tested

40 tests: 16 for the risk rules and 24 for the website, among them that nobody sees a ride that is not theirs.

```bash
pytest
```

## Good to know

- A student project, not an emergency service. In danger, call 112.
- The zones in the demo are invented. They say nothing about real places.
- The browser sends the position only while the page is open.
- Alarms appear in the app. It does not send texts by itself.

## Licence

[MIT](LICENSE)
