(function () {
  "use strict";

  var LANE_COUNT = 8;

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function diffCounts(lines) {
    var added = 0;
    var removed = 0;
    if (Array.isArray(lines)) {
      for (var i = 0; i < lines.length; i++) {
        var line = lines[i];
        if (!line) continue;
        if (line.type === "add") added++;
        else if (line.type === "remove") removed++;
      }
    }
    return { added: added, removed: removed };
  }

  function laneState(status) {
    switch (status) {
      case "running":
      case "target":
      case "suite":
        return "active";
      case "red":
        return "failed";
      case "green":
        return "verified";
      case "cancelled":
        return "cancelled";
      default:
        return "queued";
    }
  }

  function createLiveDemoBoard(grid) {
    var rows = {};

    function boardMode() {
      var dialog = null;
      if (grid && typeof grid.closest === "function") {
        dialog = grid.closest("dialog");
      }
      if (!dialog) {
        dialog = document.querySelector("dialog[data-mode]");
      }
      var mode = dialog && dialog.dataset ? dialog.dataset.mode : "";
      return mode === "breakit" ? "breakit" : "stadium";
    }

    function reset() {
      rows = {};
      if (grid) {
        while (grid.firstChild) grid.removeChild(grid.firstChild);
      }
    }

    function ensureRow(heat) {
      if (rows[heat]) return rows[heat];

      var row = el("section", "demo-heat");
      row.setAttribute("data-heat", String(heat));
      row.setAttribute("aria-label", "Heat " + (heat + 1) + " mutation");

      var headline = el("h3", "demo-headline");
      var diffBox = el("pre", "demo-diff");
      var lanes = el("div", "demo-lanes");
      lanes.setAttribute("role", "list");

      var laneNodes = [];
      for (var i = 0; i < LANE_COUNT; i++) {
        var lane = el("span", "demo-lane");
        lane.setAttribute("data-status", "queued");
        lane.setAttribute("data-state", "queued");
        lane.setAttribute("role", "listitem");
        lane.setAttribute("title", "Lane " + (i + 1) + ": queued");
        lane.setAttribute("aria-label", "Lane " + (i + 1) + ": queued");
        var track = el("span", "demo-lane-track");
        var runner = el("span", "demo-lane-runner");
        runner.setAttribute("aria-hidden", "true");
        track.appendChild(runner);
        var laneLabel = el("span", "demo-lane-label", "L" + (i + 1));
        var laneStatus = el("span", "demo-lane-status", "queued");
        lane.appendChild(track);
        lane.appendChild(laneLabel);
        lane.appendChild(laneStatus);
        lanes.appendChild(lane);
        laneNodes.push({ lane: lane, status: laneStatus, start: null, end: null });
      }

      var proof = el("div", "demo-proof");
      var proofText = el("span", "demo-proof-text");
      proof.appendChild(proofText);

      row.appendChild(headline);
      row.appendChild(diffBox);
      row.appendChild(lanes);
      row.appendChild(proof);
      if (grid) grid.appendChild(row);

      var record = {
        heat: heat,
        row: row,
        headline: headline,
        diffBox: diffBox,
        lanes: laneNodes,
        proof: proof,
        proofText: proofText,
        winner: null,
        time: null,
        t0: null,
        resultT: null,
        frameDrawn: false
      };
      rows[heat] = record;
      return record;
    }

    function renderSabotage(event) {
      var record = ensureRow(event.heat);
      var label = event.label != null ? String(event.label) : "mutation";
      var diffBox = record.diffBox;
      while (diffBox.firstChild) diffBox.removeChild(diffBox.firstChild);

      if (boardMode() === "breakit") {
        var loc = event.file
          ? String(event.file) + (event.line != null ? ":" + event.line : "")
          : "";
        var heading = loc ? "Sabotage \u00b7 " + loc : "Sabotage";
        record.headline.textContent = heading;
        record.row.setAttribute("aria-label", heading);

        if (event.before != null) {
          diffBox.appendChild(el("span", "demo-diff-line demo-diff-minus mono", "- " + event.before));
        }
        if (event.after != null) {
          diffBox.appendChild(el("span", "demo-diff-line demo-diff-plus mono", "+ " + event.after));
        }
        diffBox.appendChild(el("strong", "demo-diff-failed", "pytest failed"));
        if (event.assertion) {
          diffBox.appendChild(el("span", "demo-diff-assertion", String(event.assertion)));
        }
        diffBox.setAttribute("aria-label", "Red diff for heat " + (event.heat + 1));
      } else {
        var shortHeading = "Heat " + (event.heat + 1) + ": " + label;
        record.headline.textContent = shortHeading;
        record.row.setAttribute("aria-label", shortHeading);
        diffBox.removeAttribute("aria-label");
      }
    }

    function renderLane(event) {
      var record = ensureRow(event.heat);
      var index = event.index;
      if (typeof index !== "number" || index < 0 || index >= LANE_COUNT) return;
      var entry = record.lanes[index];
      var lane = entry.lane;
      var status = event.status != null ? String(event.status) : "queued";
      var now = event.timeline_ms != null ? Number(event.timeline_ms) : performance.now();
      if (record.t0 == null) record.t0 = now;
      var t = now - record.t0;
      if (status === "running" && entry.start == null) entry.start = t;
      if (status === "green" || status === "red" || status === "cancelled") entry.end = t;
      var title = "Lane " + (index + 1) + ": " + status;
      lane.setAttribute("data-status", status);
      lane.setAttribute("data-state", laneState(status));
      lane.setAttribute("title", title);
      lane.setAttribute("aria-label", title);
      entry.status.textContent = status;
    }

    function renderResult(event) {
      var record = ensureRow(event.heat);
      if (event.winner != null) record.winner = event.winner;
      if (event.seconds != null) record.time = event.seconds;
      if (record.t0 != null) {
        var resultNow = event.timeline_ms != null ? Number(event.timeline_ms) : performance.now();
        record.resultT = resultNow - record.t0;
      }
      var text;
      if (event.fixed) {
        var label = record.winner != null ? "L" + (record.winner + 1) : "L?";
        var seconds = typeof record.time === "number" ? record.time.toFixed(3) : "0.000";
        text = label + " verified \u00b7 " + seconds + " s";
        record.row.dataset.verified = "true";
      } else {
        text = "No verified fix";
      }
      record.proofText.textContent = text;
      if (event.fixed) drawFinishFrame(record);
    }

    function renderPatch(event) {
      var record = ensureRow(event.heat);
      var counts = diffCounts(event.lines);
      var parts = [];
      if (event.passed_tests != null) parts.push(event.passed_tests + " tests passed");
      parts.push("diff: +" + counts.added + " / -" + counts.removed);
      var patchText = parts.join(" \u00b7 ");
      var existing = record.proofText.textContent;
      record.proofText.textContent = existing ? existing + " \u00b7 " + patchText : patchText;
    }

    function drawFinishFrame(record) {
      if (record.frameDrawn) return;
      record.frameDrawn = true;
      if (record.t0 == null) return;
      var resultT = record.resultT != null ? record.resultT : 0;
      var tMax = resultT;
      for (var i = 0; i < LANE_COUNT; i++) {
        var e = record.lanes[i];
        if (e.end != null && e.end > tMax) tMax = e.end;
      }
      if (tMax <= 0) tMax = 1;
      var W = 280, H = 40, rowH = H / LANE_COUNT;
      function x(t) { return (t / tMax) * W; }
      var winner = record.winner;
      var parts = [];
      for (var j = 0; j < LANE_COUNT; j++) {
        var lane = record.lanes[j];
        if (lane.start == null) continue;
        var end = lane.end != null ? lane.end : resultT;
        var x1 = x(lane.start), x2 = x(end);
        if (x2 <= x1) x2 = x1 + 0.5;
        var fill = winner === j ? "#f5c518" : "rgba(255,255,255,0.35)";
        parts.push('<rect x="' + x1.toFixed(2) + '" y="' + (j * rowH + 0.5).toFixed(2) + '" width="' + (x2 - x1).toFixed(2) + '" height="' + (rowH - 1).toFixed(2) + '" fill="' + fill + '" rx="0.5"/>');
      }
      if (winner != null && record.lanes[winner] && record.lanes[winner].end != null) {
        var wx = x(record.lanes[winner].end).toFixed(2);
        parts.push('<line x1="' + wx + '" y1="0" x2="' + wx + '" y2="' + H + '" stroke="#f5c518" stroke-width="1"/>');
      }
      var svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" style="height:34px;max-width:100%;display:block" role="img" aria-label="Finish frame: lane streaks, winner lane ' + (winner != null ? (winner + 1) : "?") + ' highlighted">' + parts.join("") + '</svg>';
      var frame = el("div", "demo-finish-frame");
      frame.innerHTML = svg;
      var caption = el("span", "demo-finish-caption", "Finish frame");
      frame.insertBefore(caption, frame.firstChild);
      record.proof.appendChild(frame);
      record.frame = frame;
    }

    function render(event) {
      if (!event || typeof event !== "object") return;
      switch (event.type) {
        case "sabotage":
          renderSabotage(event);
          break;
        case "lane":
          renderLane(event);
          break;
        case "result":
          renderResult(event);
          break;
        case "patch":
          renderPatch(event);
          break;
        default:
          break;
      }
    }

    return { reset: reset, render: render };
  }

  window.createLiveDemoBoard = createLiveDemoBoard;
})();
