# Demo video script (about 2 min 30 s)

José narrates it himself. The rules forbid AI voice and AI video. Read it in your own words. The timings are targets, not rules.

The rules ask for the problem, the build and a **live example**. Recorded replays aren't live, so scene 2 must be a real run with the key, on camera. Use the replays only for the slow-motion and summary shots, and say they're recordings.

## Before recording

This setup was tested live on Dec 17 (OrbStack, key loaded from an owner-only file).

- Docker running (OrbStack on this Mac) and the image built:
  `printf 'FROM python:3.12-slim\nRUN pip install --no-cache-dir pytest==8.4.2\n' | docker build -t photo-finish-pytest:local -`
- A clean Boltons tree at the pinned revision, outside the repo:
  `git clone https://github.com/mahmoud/boltons ~/Projects/photo-finish-fixtures/boltons-src`
  `mkdir -p ~/Projects/photo-finish-fixtures/boltons-clean && git -C ~/Projects/photo-finish-fixtures/boltons-src archive d31d821d56c8f7756af9c30a864077f2e5855321 | tar -x -C ~/Projects/photo-finish-fixtures/boltons-clean`
- Start the server with the key loaded from its file, never typed on screen:
  `set -a; . ~/.config/photo-finish/env; set +a; .venv/bin/python web.py --root demo/watch_sample --test tests/test_rates.py::test_discount --source rates.py --live-demos --boltons-fixture ~/Projects/photo-finish-fixtures/boltons-clean`
- Use the **Boltons Break it** button. The toy fixture's lanes all find the same one-character fix, which looks thin on camera.
- Do one warm-up run off camera.
- Browser at 1920×1080, dark theme. Close other tabs and notifications.
- Have the Nexus Analytics page open in another tab, with the key and any account details cropped or hidden.
- Budget: a live Boltons Break it run cost $0.089 in testing, Stadium $0.023. Ten takes of each come to about $1.10.

## 1. The problem (0:00–0:20)

*Screen: a terminal with a red pytest failure.*

> "A test goes red. You ask an AI for a fix. Most of the time it's quick, but sometimes it isn't. The first try is wrong, the retry is slow, and you're waiting thirty seconds or more. That slow case is what breaks your focus. Photo Finish deals with it."

## 2. Live: Break it (0:20–1:05)

*Screen: race screen, normal mode. Click **Break it**. This is a real run.*

> "This is a real open-source library, Boltons, with over 600 passing tests. I'll click Break it, which plants a real bug." *(red diff and failure appear)* "Now one test fails."
>
> "Photo Finish sends eight fixes to Fireworks Ultra-fast at the same time. Each one runs in its own sealed Docker copy, with no network. The first fix that passes the failing test *and* the whole suite wins, and the other lanes are cancelled."
>
> *(winner appears)* "Verified in about five seconds. Here's the diff, and the proof: the whole suite passes. *(read the number on screen; it was 621 in testing)* Nothing touched my code. Applying it is my choice."

If several lanes show "Duplicate candidate", say so: "Several lanes found the same fix, which is a good sign." Don't hide it.

## 3. Photo finish replay (1:05–1:25)

*Screen: Present mode, `?demo=` default replay, slow-mo finish camera, then the proof card.*

> "This is a recording of an earlier race, slowed down. Lane 1 verified at 6.8 seconds. Nexus Auto, working one attempt at a time, took 33 seconds on this one. That's one of the bigger gaps we recorded."

## 4. Scale: Stadium (1:25–1:45)

*Screen: `?demo=stadium&broadcast=1`, or live if time and budget allow.*

> "Four broken tests, so 32 lanes at once. Ultra-fast handled all of them in parallel. Suite green in under 14 seconds, for about two cents."

## 5. Honest numbers (1:45–2:10)

*Screen: `/standings`. The headline row has everything for this scene: same accuracy, the p90 drop (highlighted), the median and the cost. Point at each tile as you say it.*

> "Is it more accurate? No. On 30 planted bugs, Auto alone and Auto with Photo Finish both fixed 29. What changes is the wait. The median halves, and the slowest ten percent drop from about 12 seconds to about 4. It costs more, about five cents a fix instead of half a cent. A single lane is just as fast but misses more, and eight lanes recover those misses."

## 6. Nexus (2:10–2:30)

*Screen: Nexus Analytics, redacted.*

> "My favorite feature about Fireworks Nexus is **Ultra-fast routers that hold up under parallel load**. In this build I fired 32 Ultra-fast requests at the same moment for Stadium, and every one came back. Time to first token stayed under 0.7 seconds at p95. That's what makes racing eight fixes practical instead of wasteful. And Nexus Auto gave me an honest baseline to compare against."

## Close (2:30)

> "Photo Finish. CI goes red, eight fixes race, your tests pick the winner. The code is MIT-licensed on GitHub."

## Things not to say

- "More accurate than Auto." It isn't.
- "13× faster" or "16× faster" as if it were typical. Say "typically about 1.8×, up to 16× in our runs."
- "No rate limits." We measured 32 concurrent requests once, that's all.
- Anything about Cloudbeds internal repos, CI data or customers.
