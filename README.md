# Location Clone

A location twin for Android: phone B continuously mirrors phone A's live location, and at any moment you can send B on its own detour and have it travel back to rejoin A.

Location Clone runs on a Windows PC and connects two Android phones over a private Tailscale network. Phone A reports its real GPS position through MacroDroid. The PC computes where phone B should be every second and pushes that coordinate to phone B, where MacroDroid forwards it to GPS JoyStick.

It is a sibling project of [mock-gps-follow-live-nav](https://github.com/YangShengWen-0505) and uses the same building blocks: Python, Flask, Waitress, Tailscale, MacroDroid and GPS JoyStick.

This project is for personal use and private testing on devices you own. Only use phone A's location with its owner's consent. Do not use it to falsify attendance, deceive other people, bypass third-party service controls, or violate applicable laws or terms of service.

## How it works

~~~mermaid
flowchart LR
    A[Phone A<br>MacroDroid: Report A Location] -- POST /api/source --> S[PC: Flask API]
    S --> E[Clone engine<br>1 tick per second]
    U[Dashboard or<br>MacroDroid Clone Controller] -- /api/control/* --> S
    E -- GET :8080/gps?lat&lng --> B[Phone B<br>MacroDroid: Move GPS]
    B --> J[GPS JoyStick TELEPORT]
~~~

The clone engine has five modes:

| Mode | What phone B does |
| --- | --- |
| idle | Nothing is sent. This is the state before Start and after Stop. |
| follow | B tracks A's latest position. B never teleports: it chases A at a speed derived from A's own speed, so A's sparse reports (every few seconds) become smooth movement. |
| detour | B walks a planned path through your waypoints at the chosen speed and ignores A. It can dwell at each waypoint. |
| rejoin | B travels back to A while A keeps moving, at least 1.5 times A's speed, and switches to follow within the rejoin distance. |
| hold | B stays where it is and keeps reporting that position. |

A detour ends with either **rejoin** (travel back to A automatically) or **hold** (wait at the last waypoint until you choose Follow or Rejoin).

Other behaviour:

- **Start** places B exactly on A. **Snap** teleports B onto A at any time.
- **Follow delay** makes B replay A's trail N seconds behind. **North/East offset** keeps B a fixed distance from A.
- If A stops reporting for longer than the stale limit, B holds still until A reports again.
- Reports with poor accuracy, and single jumps faster than 120 m/s, are dropped as GPS glitches. A jump that repeats three times is accepted, for example after A really moved while offline.
- **With `GOOGLE_MAPS_API_KEY`**, detours and long rejoins follow real streets from the Directions API, and waypoints may be place names. Speed presets map to walking, bicycling or driving routes. **Without a key**, B moves in straight lines and waypoints must be `lat,lng`.

## Requirements

| Item | Purpose |
| --- | --- |
| Windows PC, Python 3.10+ | Runs the dashboard, API and clone engine |
| Phone A (Android) | MacroDroid reports its location |
| Phone B (Android) | MacroDroid HTTP Server + GPS JoyStick (`com.theappninjas.fakegpsjoystick`) |
| Tailscale | Connects the PC and both phones on one tailnet |
| Google Maps API key | Optional; street routing and place names (Directions API) |

## Step 1: Install

~~~powershell
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
~~~

In VS Code, F5 (**Location Clone (web + engine)**) creates the venv and installs dependencies automatically.

## Step 2: Configure .env

~~~powershell
Copy-Item .env.example .env
~~~

| Setting | Required | Purpose |
| --- | --- | --- |
| API_SECRET_KEY | Yes | Dashboard sign-in password at /login |
| API_ACCESS_KEY | No | Key the phones send in the `API-ACCESS-KEY` header; defaults to API_SECRET_KEY |
| FLASK_SESSION_SECRET | No | Session cookie signing key; defaults to API_SECRET_KEY |
| CLONE_PHONE_TAILSCALE_IP | Yes, to move phone B | Phone B's Tailscale IP |
| CLONE_PHONE_PORT | No | Phone B's MacroDroid HTTP server port; default 8080 |
| BIND_HOST | Yes, for the phones | This PC's Tailscale IP, so phone A can reach the API. 127.0.0.1 always keeps working |
| FLASK_PORT | No | Default 5080. Avoid 5060/5061: Chrome blocks them as unsafe ports |
| GOOGLE_MAPS_API_KEY | No | Enables street routing and place-name waypoints |
| TZ | No | IANA timezone for logs; default Asia/Taipei |

Do not set BIND_HOST to 0.0.0.0. The service speaks plain HTTP; keep it on Tailscale.

## Step 3: Tailscale

Install Tailscale on the PC and both phones, signed in to the same tailnet.

~~~powershell
tailscale ip -4
~~~

Put that PC address in `BIND_HOST`. Put phone B's address (shown in its Tailscale app) in `CLONE_PHONE_TAILSCALE_IP`.

## Step 4: Phone B (the clone)

1. Install GPS JoyStick. Enable Developer options, then choose GPS JoyStick under **Select mock location app**. Move the joystick once to confirm it works. Disable battery optimisation for it.
2. Install MacroDroid, enable its **HTTP Server** on port 8080, and import `macrodroid-example.category`.
3. Enable **Move GPS(example)**. It receives `/gps?lat=…&lng=…` and sends the `theappninjas.gpsjoystick.TELEPORT` intent (Target: Service, Float extras `lat`, `lng`).

Verify it from the PC browser: `http://{CLONE_PHONE_TAILSCALE_IP}:8080/gps?lat=25.0478&lng=121.5170` should return OK and move GPS JoyStick.

## Step 5: Phone A (the source)

Import `macrodroid-example.category` on phone A, open **Report A Location(example)** and finish it by hand. The import contains the HTTP request; these two location parts must be added on the phone:

1. **Replace the trigger.** Delete the placeholder Empty trigger and add **Date/Time → Regular Interval**, for example every 5 seconds.
2. **Add Location → Force Location Update** above the HTTP request, so the last known location is fresh.
3. Set the local variable `g_server_url` to `http://{PC_TAILSCALE_IP}:5080`, and set the `API-ACCESS-KEY` header to your API_ACCESS_KEY.
4. Check the request body. It is text/plain:

   ~~~text
   loc=[last_loc_latlong]
   accuracy=[last_loc_accuracy]
   ~~~

   Open the body in MacroDroid and confirm both tokens appear in its **Magic Text** list under last-known location. If your MacroDroid version names them differently, re-insert them from that list. `loc` must expand to `latitude,longitude`. `accuracy` is optional, and an unexpanded or missing value is ignored.
5. Grant MacroDroid location permission ("Allow all the time"), and disable battery optimisation for MacroDroid and Tailscale.

Shorter intervals make B smoother but use more battery. The engine interpolates between reports, so 3 to 10 seconds works well.

You can also report without MacroDroid. Any client can POST `{"lat": …, "lng": …}` as JSON.

## Step 6: Clone Controller (optional, either phone)

**Clone Controller(example)** shows a menu with 開始, 跟隨 A, 繞路, 原地停留, 回到 A, 瞬移到 A and 停止. For 繞路 it asks for the destination (a place name or `lat,lng`; separate several waypoints with `|`), the speed (走路, 慢跑, 騎腳踏車, 騎機車 or 開車), and what to do afterwards (回到A or 停在終點).

Set `g_server_url` and the `API-ACCESS-KEY` header on every HTTP request in the macro. Add it to the home screen as a MacroDroid shortcut.

## Step 7: Run

~~~powershell
.venv/Scripts/python start_local.py
~~~

Open `http://127.0.0.1:5080/map` and sign in with API_SECRET_KEY. Once A's first report arrives, press **開始**. Click the map to add detour waypoints, or type a place or `lat,lng`, then press **開始繞路**. Advanced settings (delay, offset, speeds, thresholds) are saved to `data/settings.json`.

Only one instance runs per folder (`data/instance.lock`). Ctrl+C stops everything. B's mode is not restored after a restart: press Start again.

## API

Every endpoint takes the `API-ACCESS-KEY` header. `/api/state`, `/api/control/*` and `/api/settings` also accept the dashboard session. `/api/source` accepts only the header key.

Bodies may be JSON, form data, or text/plain `key=value` lines. MacroDroid uses text/plain so that place names containing quotes cannot break the request.

| Endpoint | Body | Description |
| --- | --- | --- |
| POST /api/source | `loc=lat,lng` or `lat`,`lng`; optional `accuracy`, `speed_mps` | Phone A's location |
| POST /api/control/start | — | B appears on A and starts following (409 until A has reported) |
| POST /api/control/follow | — | Follow again; travels back smoothly if B is far away |
| POST /api/control/detour | `waypoints` (list) or `waypoints_text` (separated by `\|`); `preset` or `speed` (walk, jog, bike, scooter, drive, or the Chinese labels) or `speed_mps`; `dwell_s`; `after` (`rejoin` or `hold`) | Detour, then rejoin or hold |
| POST /api/control/rejoin | — | Travel back to A now |
| POST /api/control/hold | — | Freeze B |
| POST /api/control/snap | — | Teleport B onto A |
| POST /api/control/stop | — | Stop sending to phone B |
| GET /api/state | `?trails=0` omits trails | Mode, A and B positions, distance, detour progress, phone B status and events |
| GET or POST /api/settings | JSON object | Read or change engine settings |
| GET /health | — | Liveness |

Example:

~~~powershell
$h = @{ "API-ACCESS-KEY" = "{API_ACCESS_KEY}" }
Invoke-RestMethod http://127.0.0.1:5080/api/source -Method Post -Headers $h -ContentType "application/json" -Body '{"lat":25.0478,"lng":121.5170}'
Invoke-RestMethod http://127.0.0.1:5080/api/control/start -Method Post -Headers $h
Invoke-RestMethod http://127.0.0.1:5080/api/control/detour -Method Post -Headers $h -ContentType "application/json" -Body '{"waypoints":["25.0490,121.5170"],"preset":"jog","after":"rejoin"}'
~~~

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| follow_delay_s | 0 | Replay A's trail this many seconds behind |
| offset_north_m / offset_east_m | 0 | Fixed offset from A while following |
| catchup_seconds | 2 | How quickly B closes the gap to A in follow; lower means tighter but jerkier |
| max_speed_mps | 35 | B never moves faster than this |
| detour_speed_mps | 1.4 | Detour speed when no preset is given |
| rejoin_speed_mps | 2.5 | Minimum rejoin speed (B also goes at least 1.5 times A's speed) |
| rejoin_threshold_m | 15 | Distance at which a rejoin counts as reunited |
| dwell_s | 0 | Default dwell at each detour waypoint |
| source_stale_s | 45 | After this many seconds without a report, A counts as lost and B holds |
| max_accuracy_m | 150 | Reports less accurate than this are ignored |

## Logs

- `logs/app.log`: events, warnings and security log (rotating, 5 MiB × 5).
- `logs/track-YYYY-MM-DD.csv`: one row per second while running, with mode, A, A's report age, B, A–B distance and phone B status.

## Development

~~~powershell
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest
.venv/Scripts/python tools/build_macrodroid.py --check
~~~

`macrodroid-example.category` is generated by `tools/build_macrodroid.py`. Edit the generator, not the JSON. It reuses only trigger and action classes taken from a real MacroDroid export, which is why phone A's location trigger and action are added by hand.

## Project structure

~~~text
location-clone/
├─ start_local.py               # single entry point: web thread + engine tick loop
├─ macrodroid-example.category  # generated MacroDroid import
├─ tools/build_macrodroid.py
├─ location_clone/
│  ├─ engine.py                 # modes, follow/detour/rejoin logic
│  ├─ router.py                 # Google Directions or straight-line paths
│  ├─ geo.py                    # distance, interpolation, PathWalker
│  ├─ phone.py                  # latest-only sender to phone B
│  ├─ api/                      # routes, API-key middleware, rate limiter
│  ├─ templates/ static/        # dashboard (Leaflet + OpenStreetMap)
├─ tests/
├─ data/  logs/                 # created at runtime, not committed
~~~

## Troubleshooting

| Problem | Check |
| --- | --- |
| Start returns 409 | Phone A has not reported yet; check the Report A Location macro, `g_server_url`, the key, and that BIND_HOST is the PC's Tailscale IP |
| /api/source returns 400 | The magic text did not expand to `lat,lng`; re-insert it from MacroDroid's Magic Text list |
| A shows as lost or stale | The phone A macro stopped or the phone is dozing; check battery optimisation and the interval trigger |
| Phone B shows "unreachable" | Tailscale on phone B, `CLONE_PHONE_TAILSCALE_IP`, the HTTP server on port 8080, and the Move GPS macro |
| Phone B returns OK but does not move | GPS JoyStick must be the mock location app, running, with Target Service and Float extras |
| A place-name detour fails | Set GOOGLE_MAPS_API_KEY or use `lat,lng` |
| Browser says ERR_UNSAFE_PORT | Do not use port 5060 or 5061 |

## License

MIT. See LICENSE.
