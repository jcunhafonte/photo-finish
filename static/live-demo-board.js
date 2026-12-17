(function () {
  "use strict";

  var LANE_COUNT = 8;
  var SVG_NS = "http://www.w3.org/2000/svg";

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

  function isMarkerLine(text) {
    var t = String(text).trim();
    if (t === "...") return true;
    if (t.indexOf("@@") === 0) return true;
    if (t.indexOf("+++") === 0) return true;
    if (t.indexOf("---") === 0) return true;
    if (t.indexOf("FILE:") === 0) return true;
    if (t.indexOf("<<<<<<<") === 0) return true;
    if (t.indexOf("=======") === 0) return true;
    if (t.indexOf(">>>>>>>") === 0) return true;
    return false;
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
    var sabotage = null;

    function reset() {
      rows = {};
      sabotage = null;
      if (grid) {
        while (grid.firstChild) grid.removeChild(grid.firstChild);
      }
    }

    function ensureRow(heat) {
      if (rows[heat]) return rows[heat];

      var row = el("section", "demo-heat");
      row.setAttribute("data-heat", String(heat));
      row.setAttribute("aria-label", "Heat " + (heat + 1) + " mutation");

      var headline = el("h3", "demo-headline", "Heat " + (heat + 1));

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
        var laneLabel = el("span", "demo-lane-label", "L" + (i + 1));
        var laneTrack = el("span", "demo-lane-track");
        var laneRunner = el("span", "demo-lane-runner");
        laneRunner.setAttribute("aria-hidden", "true");
        laneTrack.appendChild(laneRunner);
        var laneStatus = el("span", "demo-lane-status", "queued");
        lane.appendChild(laneLabel);
        lane.appendChild(laneTrack);
        lane.appendChild(laneStatus);
        lanes.appendChild(lane);
        laneNodes.push({ lane: lane, status: laneStatus, points: [] });
      }

      var code = el("div", "demo-code");
      var codeLabel = el("span", "demo-code-label", "Live candidate");
      var codePre = el("pre", "demo-code-pre");
      codePre.textContent = "Waiting for first token";
      code.appendChild(codeLabel);
      code.appendChild(codePre);

      var proof = el("div", "demo-proof");
      var proofText = el("span", "demo-proof-text");
      proof.appendChild(proofText);

      row.appendChild(headline);
      row.appendChild(lanes);
      row.appendChild(code);
      row.appendChild(proof);
      if (grid) grid.appendChild(row);

      var record = {
        heat: heat,
        row: row,
        headline: headline,
        lanes: laneNodes,
        codeLabel: codeLabel,
        codePre: codePre,
        proof: proof,
        proofText: proofText,
        winner: null,
        time: null,
        t0: null,
        diff: null,
        file: null,
        svg: null
      };
      rows[heat] = record;
      return record;
    }

    function renderSabotage(event) {
      if (!grid) return;
      if (sabotage && sabotage.parentNode) sabotage.parentNode.removeChild(sabotage);

      var hero = el("section", "demo-sabotage");
      hero.setAttribute("data-heat", String(event.heat));

      var tag = el("span", "demo-sabotage-tag", "Sabotage");
      var headline = el("h3", "demo-headline", "A passing test. Broken.");

      var loc = event.file
        ? String(event.file) + (event.line != null ? ":" + event.line : "")
        : "";
      var source = el("div", "demo-source", loc);

      var diff = el("pre", "demo-diff");
      if (event.before != null) {
        diff.appendChild(el("span", "demo-diff-line demo-diff-minus mono", "- " + event.before));
      }
      if (event.after != null) {
        diff.appendChild(el("span", "demo-diff-line demo-diff-plus mono", "+ " + event.after));
      }

      var failure = el("div", "demo-failure");
      failure.appendChild(el("strong", "demo-diff-failed", "pytest failed"));
      var testNode = event.test != null ? event.test : event.node;
      if (testNode != null) {
        failure.appendChild(el("span", "demo-test-node", String(testNode)));
      }
      if (event.assertion) {
        failure.appendChild(el("span", "demo-diff-assertion", String(event.assertion)));
      }

      hero.appendChild(tag);
      hero.appendChild(headline);
      if (loc) hero.appendChild(source);
      hero.appendChild(diff);
      hero.appendChild(failure);

      var gun = el("div", "demo-gun");
      gun.appendChild(el("small", "demo-gun-label", "Starting gun"));
      gun.appendChild(el("strong", "demo-gun-call", "Eight lanes ready to race"));
      hero.appendChild(gun);

      grid.appendChild(hero);
      sabotage = hero;
    }

    function renderLane(event) {
      var record = ensureRow(event.heat);
      var index = event.index;
      if (typeof index !== "number" || index < 0 || index >= LANE_COUNT) return;
      var entry = record.lanes[index];
      var status = event.status != null ? String(event.status) : "queued";
      var now = event.timeline_ms != null ? Number(event.timeline_ms) : performance.now();
      if (status === "running" && record.t0 == null) record.t0 = now;
      var t = record.t0 != null ? (now - record.t0) / 1000 : 0;
      entry.points.push({ t: t, status: status });
      var title = "Lane " + (index + 1) + ": " + status;
      entry.lane.setAttribute("data-status", status);
      entry.lane.setAttribute("data-state", laneState(status));
      entry.lane.setAttribute("title", title);
      entry.lane.setAttribute("aria-label", title);
      entry.status.textContent = status;
    }

    function renderLaneCode(event) {
      var record = ensureRow(event.heat);
      var raw = typeof event.text === "string" ? event.text.split("\n") : [];
      var filtered = [];
      for (var i = 0; i < raw.length; i++) {
        var text = raw[i] == null ? "" : String(raw[i]);
        if (text.trim() === "") continue;
        if (isMarkerLine(text)) continue;
        filtered.push(text);
      }
      record.codePre.textContent = filtered.slice(-4).join("\n");
      if (typeof event.index === "number") {
        record.codeLabel.textContent = "Live candidate \u00b7 L" + (event.index + 1);
      }
    }

    function renderResult(event) {
      var record = ensureRow(event.heat);
      if (event.fixed) {
        if (event.winner != null) record.winner = event.winner;
        if (event.seconds != null) record.time = event.seconds;
        record.row.dataset.verified = "true";
        drawPhotoFinish(record, event);
        updateCaption(record);
      } else {
        record.proofText.textContent = "No verified fix";
      }
    }

    function renderPatch(event) {
      var record = ensureRow(event.heat);
      record.diff = diffCounts(event.lines);
      if (event.file) {
        record.file = String(event.file);
      } else if (Array.isArray(event.lines)) {
        for (var i = 0; i < event.lines.length; i++) {
          var line = event.lines[i];
          if (line && (line.type === "file" || line.type === "text") && line.text != null) {
            record.file = String(line.text);
            break;
          }
        }
      }
      updateCaption(record);
    }

    function updateCaption(record) {
      var parts = [];
      if (record.winner != null) parts.push("L" + (record.winner + 1));
      if (typeof record.time === "number") parts.push(record.time.toFixed(3) + " s");
      if (record.diff) parts.push("+" + record.diff.added + " \u2212" + record.diff.removed);
      if (record.file) parts.push(record.file);
      record.proofText.textContent = parts.length ? parts.join(" \u00b7 ") : "No verified fix";
    }

    function drawPhotoFinish(record, event) {
      if (record.svg) return;
      var seconds = typeof event.seconds === "number"
        ? event.seconds
        : (typeof record.time === "number" ? record.time : 0);
      var figure = el("figure", "demo-finish-frame");
      var svg = document.createElementNS(SVG_NS, "svg");
      svg.setAttribute("viewBox", "0 0 400 148");
      svg.setAttribute("class", "demo-photo-finish");
      svg.setAttribute("role", "img");
      var winnerLabel = record.winner != null ? "lane " + (record.winner + 1) : "winner";
      svg.setAttribute("aria-label", "Photo finish: " + winnerLabel + " verified in " + seconds.toFixed(3) + " s");
      figure.appendChild(svg);
      record.proof.appendChild(figure);
      record.svg = svg;

      var rowsData = [];
      for (var i = 0; i < LANE_COUNT; i++) {
        rowsData.push(record.lanes[i].points);
      }
      if (typeof window.drawPhotoFinishScan === "function") {
        window.drawPhotoFinishScan(svg, {
          rows: rowsData,
          win: event,
          horizon: Math.ceil(seconds),
          current: seconds,
          autoActive: false,
          continuation: false
        });
      }
    }

    function render(event) {
      if (!event || typeof event !== "object") return;
      switch (event.type) {
        case "sabotage":
          var dialog = grid ? grid.closest("dialog") : null;
          if (dialog && dialog.dataset.mode === "breakit") {
            renderSabotage(event);
          } else {
            var record = ensureRow(event.heat);
            record.headline.textContent = "Heat " + (event.heat + 1) + " \u00b7 " + String(event.label).replaceAll("_", " ");
          }
          break;
        case "lane":
          renderLane(event);
          break;
        case "lane_code":
          renderLaneCode(event);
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
