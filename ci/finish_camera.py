"""Render a deterministic finish-camera SVG from replay frames."""
import argparse
import json
import math
import os
import xml.etree.ElementTree as ET

W, H = 980, 280
PAD_L, PAD_R, PAD_T, PAD_B = 64, 24, 28, 40
BG, GRID, LANE, AUTO, YELLOW, RED, MUTED = (
    "#0a0b0d", "#30343a", "#d7dce3", "#aeb4be", "#fff878", "#ff99a2", "#aeb4be")
ROWS = ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "Auto"]
STATUS = {"running": (4.0, LANE, None), "target": (4.0, LANE, None),
          "suite": (4.0, LANE, None), "green": (4.0, LANE, None),
          "red": (3.0, RED, None), "cancelled": (2.0, MUTED, "3 3")}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def render_svg(frames, winner, seconds):
    if not _num(seconds) or seconds < 0:
        raise ValueError("seconds must be a non-negative number")
    if not isinstance(winner, int) or isinstance(winner, bool) or not 0 <= winner < 8:
        raise ValueError("winner must be an int in 0..7")
    end = max(1.0, math.ceil(seconds + max(2.0, seconds * 0.35)))
    plot_w = W - PAD_L - PAD_R
    row_h = (H - PAD_T - PAD_B) / len(ROWS)

    def x(t):
        return PAD_L + (min(max(t, 0.0), end) / end) * plot_w

    def y(r):
        return PAD_T + (r + 0.5) * row_h

    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg",
                              "width": str(W), "height": str(H),
                              "viewBox": f"0 0 {W} {H}"})
    ET.SubElement(root, "rect", {"width": str(W), "height": str(H), "fill": BG})
    for i, label in enumerate(ROWS):
        ET.SubElement(root, "text", {"x": str(PAD_L - 10), "y": f"{y(i) + 4:.1f}",
                                     "fill": LANE, "font-family": "monospace",
                                     "font-size": "12", "text-anchor": "end"}).text = label
        ET.SubElement(root, "line", {"x1": str(PAD_L), "y1": f"{y(i):.1f}",
                                     "x2": str(W - PAD_R), "y2": f"{y(i):.1f}",
                                     "stroke": GRID, "stroke-width": "1",
                                     "opacity": "0.8"})
    for frac in (0.0, 1 / 3, 2 / 3, 1.0):
        gx = x(end * frac)
        ET.SubElement(root, "line", {"x1": f"{gx:.1f}", "y1": str(PAD_T),
                                     "x2": f"{gx:.1f}", "y2": str(H - PAD_B),
                                     "stroke": GRID, "stroke-width": "1",
                                     "opacity": "0.8"})
    segs, last, auto_seen, last_auto_t = {r: [] for r in range(len(ROWS))}, {}, False, 0.0
    for t, ev in frames:
        if not _num(t) or t < 0 or not isinstance(ev, dict) or ev.get("type") != "lane":
            continue
        mode, idx, status = ev.get("mode"), ev.get("index"), ev.get("status")
        if status not in STATUS or not isinstance(idx, int) or isinstance(idx, bool):
            continue
        if mode == "race" and 0 <= idx < 8:
            row = idx
        elif mode == "auto":
            row, auto_seen, last_auto_t = 8, True, max(last_auto_t, t)
        else:
            continue
        if row in last and t > last[row][0]:
            prev_t, prev_status = last[row]
            if prev_status in ("running", "target", "suite"):
                seg_end = t
                if row == winner and status == "green":
                    seg_end = seconds
                if seg_end > prev_t:
                    segs[row].append((prev_t, seg_end, prev_status))
        last[row] = (t, status)
    for row, (t, status) in last.items():
        if status in ("red", "cancelled"):
            color = RED if status == "red" else MUTED
            ET.SubElement(root, "circle", {"cx": f"{x(t):.1f}", "cy": f"{y(row):.1f}",
                                           "r": "2.5", "fill": color})
    for row, items in segs.items():
        for t0, t1, status in items:
            width, color, dash = STATUS[status]
            if row == 8:
                color, dash = AUTO, "5 4"
            if row == winner:
                width, color, dash = 6.0, YELLOW, None
            x0, x1 = x(t0), x(t1)
            if x1 - x0 < 0.5:
                continue
            attrs = {"x1": f"{x0:.1f}", "y1": f"{y(row):.1f}", "x2": f"{x1:.1f}",
                     "y2": f"{y(row):.1f}", "stroke": color,
                     "stroke-width": f"{width:.1f}", "stroke-linecap": "round"}
            if dash:
                attrs["stroke-dasharray"] = dash
            ET.SubElement(root, "line", attrs)
    wx = x(seconds)
    ET.SubElement(root, "line", {"x1": f"{wx:.1f}", "y1": str(PAD_T), "x2": f"{wx:.1f}",
                                 "y2": str(H - PAD_B), "stroke": YELLOW,
                                 "stroke-width": "1", "stroke-dasharray": "4 3"})
    ET.SubElement(root, "circle", {"cx": f"{wx:.1f}", "cy": f"{y(winner):.1f}",
                                   "r": "4", "fill": YELLOW})
    if auto_seen and last_auto_t > end:
        ay = y(8)
        ET.SubElement(root, "line", {"x1": f"{W - PAD_R - 22:.1f}", "y1": f"{ay:.1f}",
                                     "x2": f"{W - PAD_R:.1f}", "y2": f"{ay:.1f}",
                                     "stroke": AUTO, "stroke-width": "1.5",
                                     "marker-end": "url(#arrow)"})
        marker = ET.SubElement(ET.SubElement(root, "defs"), "marker",
                               {"id": "arrow", "viewBox": "0 0 10 10", "refX": "9",
                                "refY": "5", "markerWidth": "6", "markerHeight": "6",
                                "orient": "auto"})
        ET.SubElement(marker, "path", {"d": "M0,0 L10,5 L0,10 z", "fill": AUTO})
    ET.SubElement(root, "text", {"x": str(PAD_L), "y": str(H - 12), "fill": LANE,
                                 "font-family": "monospace", "font-size": "12"}).text = "Elapsed time"
    ET.SubElement(root, "text", {"x": str(W - PAD_R), "y": str(H - 12), "fill": LANE,
                                 "font-family": "monospace", "font-size": "12",
                                 "text-anchor": "end"}).text = f"Finish {seconds:.2f} s"
    for frac in (0.0, 1 / 3, 2 / 3, 1.0):
        tx = x(end * frac)
        ET.SubElement(root, "text", {"x": f"{tx:.1f}", "y": str(H - PAD_B + 12),
                                     "fill": LANE, "font-family": "monospace",
                                     "font-size": "12", "text-anchor": "middle"}).text = f"{end * frac:.1f}s"
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ci.finish_camera")
    p.add_argument("--replay", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args(argv)
    with open(args.replay, encoding="utf-8") as fh:
        data = json.load(fh)
    frames, result = [], None
    for item in data.get("frames", []):
        if not isinstance(item, list) or len(item) != 2 or not _num(item[0]):
            continue
        frames.append((item[0] / 1000.0, item[1]))
        if (
            isinstance(item[1], dict)
            and item[1].get("type") == "result"
            and item[1].get("mode") == "race"
        ):
            result = item[1]
    if result is None:
        raise SystemExit("no result event in replay")
    svg = render_svg(frames, result.get("winner"), result.get("seconds"))
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(svg)


if __name__ == "__main__":
    main()
