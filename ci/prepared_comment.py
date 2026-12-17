import argparse
import asyncio
import re
import sys
import time

import photo_finish
from ci import camera_publish, finish_camera


async def prepare(args, event, repository, sha):
    from ci import pr_repair

    frames = []
    origin = time.monotonic()

    async def run(mode):
        def emit(event):
            if event.get("type") == "lane":
                frames.append((time.monotonic() - origin, {
                    "type": "lane", "mode": mode,
                    "index": event.get("index"), "status": event.get("status"),
                }))

        settings = argparse.Namespace(
            root=args.root, test=args.node, source=list(args.source),
            image=args.image, pythonpath=args.pythonpath, min_passed=args.min_passed,
            max_rounds=pr_repair._MAX_ROUNDS, mode=mode, edit_format="blocks",
        )
        return await photo_finish.run_repair(settings, emit=emit)

    race, auto = await asyncio.gather(run("race"), run("auto"))
    patch = pr_repair._verified_patch(race)
    if patch is None or not pr_repair._valid_metrics(race):
        return
    winner = race.get("winner")
    for lane in race.get("lanes", []):
        if lane.get("index") == winner and lane.get("round") == race.get("winning_round"):
            race["model_sent"] = lane.get("model_sent")
            break
    body = pr_repair._render_comment(race, patch, sha, auto=auto, sources=args.source)
    args.prepare_dir.mkdir(parents=True, exist_ok=True)
    if frames and type(winner) is int and 0 <= winner < 8:
        svg = finish_camera.render_svg(frames, winner, race["seconds"])
        url = None
        if args.publish_camera:
            try:
                url = camera_publish.publish_camera(event, repository, sha, svg)
            except RuntimeError:
                print("pr_repair: camera publication failed; using an artifact instead", file=sys.stderr)
        if url:
            body = pr_repair._insert_before_footer(body, f"![Finish camera]({url})")
        else:
            (args.prepare_dir / "finish-camera.svg").write_text(svg, encoding="utf-8")
    (args.prepare_dir / "comment.md").write_text(body, encoding="utf-8")


def post(args, repository, number):
    from ci import pr_repair

    body = (args.post_dir / "comment.md").read_text(encoding="utf-8")
    if args.artifact_url:
        if not re.fullmatch(rf"https://github\.com/{re.escape(repository)}/actions/runs/[0-9]+/artifacts/[0-9]+", args.artifact_url):
            pr_repair._fail("invalid camera artifact URL")
        body = pr_repair._insert_before_footer(
            body, f"[Download the finish camera SVG]({args.artifact_url})"
        )
    if len(body) > 65000:
        pr_repair._fail("prepared comment too large")
    pr_repair._post_comment(repository, number, body)
