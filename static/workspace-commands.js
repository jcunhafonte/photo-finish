(function () {
  "use strict";
  var root = document.documentElement, KEY = "photo-finish-theme";
  var palette = new URLSearchParams(location.search).get("palette");
  root.dataset.palette = ["darkroom", "mono", "track", "yellow"].indexOf(palette) !== -1 ? palette : "yellow";
  var mq = matchMedia("(prefers-color-scheme: dark)");
  var $ = function (id) { return document.getElementById(id); };
  function stored() {
    try {
      var v = localStorage.getItem(KEY);
      return v === "light" || v === "dark" ? v : null;
    } catch (e) { return null; }
  }
  function save(v) { try { localStorage.setItem(KEY, v); } catch (e) {} }
  function apply(t) {
    root.setAttribute("data-theme", t);
    var btn = $("theme-btn");
    if (btn) {
      var label = t === "dark" ? "Switch to light theme" : "Switch to dark theme";
      btn.setAttribute("aria-label", label);
      btn.title = label;
    }
  }
  function sys() { return mq.matches ? "dark" : "light"; }
  apply(stored() || sys());
  mq.addEventListener("change", function (e) { if (!stored()) apply(e.matches ? "dark" : "light"); });
  function toggleTheme() {
    var t = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    apply(t); save(t);
  }
  var themeBtn = $("theme-btn");
  if (themeBtn) themeBtn.addEventListener("click", toggleTheme);
  function click(id) { var el = $(id); if (el && !el.disabled) el.click(); }
  var commands = [
    ["Start race", "start-btn", function () { click("start-btn"); }],
    ["Replay recorded race", "replay-btn", function () { click("replay-btn"); }],
    ["Cancel race", "cancel-btn", function () { click("cancel-btn"); }],
    ["Switch theme", null, toggleTheme],
    ["Copy patch", "copy-patch", function () { click("copy-patch"); }],
    ["Review patch", "apply-patch", function () { click("apply-patch"); }],
    ["Show run activity", "activity-tab", function () { click("activity-tab"); }]
  ];
  var dialog = $("command-dialog"), search = $("command-search"),
      list = $("command-list"), openBtn = $("command-btn"),
      lastFocus = null, rows = [];
  function build() {
    if (!list) return;
    list.textContent = ""; rows = [];
    commands.forEach(function (c) {
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button"; b.className = "command-row"; b.textContent = c[0];
      var target = c[1] ? $(c[1]) : null;
      b.disabled = !!(target && target.disabled);
      b.addEventListener("click", function () { close(); c[2](); });
      li.appendChild(b); list.appendChild(li); rows.push(li);
    });
  }
  function visible() {
    return rows.filter(function (li) {
      var b = li.firstElementChild;
      return !li.hidden && b && !b.disabled;
    });
  }
  function filter() {
    var q = (search && search.value || "").toLowerCase();
    rows.forEach(function (li) {
      li.hidden = q !== "" && li.textContent.toLowerCase().indexOf(q) === -1;
    });
  }
  function open() {
    if (!dialog) return;
    if (dialog.open) { if (search) search.focus(); return; }
    lastFocus = document.activeElement;
    build(); if (search) search.value = ""; filter();
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
    if (search) search.focus();
  }
  function close() {
    if (!dialog) return;
    if (dialog.close) dialog.close(); else dialog.removeAttribute("open");
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  if (openBtn) openBtn.addEventListener("click", open);
  if (search) search.addEventListener("input", filter);
  if (dialog) {
    dialog.addEventListener("cancel", function (e) { e.preventDefault(); close(); });
    dialog.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); close(); return; }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        var v = visible(); if (!v.length) return;
        var i = -1;
        v.forEach(function (li, idx) { if (li.contains(document.activeElement)) i = idx; });
        var n = e.key === "ArrowDown" ? i + 1 : i - 1;
        if (n < 0) n = v.length - 1;
        if (n >= v.length) n = 0;
        v[n].firstElementChild.focus();
      } else if (e.key === "Enter") {
        if (e.repeat) return;
        var a = document.activeElement;
        if (a && a.classList && a.classList.contains("command-row")) { e.preventDefault(); a.click(); }
        else { var v2 = visible(); if (v2[0]) { e.preventDefault(); v2[0].firstElementChild.click(); } }
      }
    });
  }
  function editable(el) {
    if (!el) return false;
    var t = el.tagName;
    return t === "INPUT" || t === "TEXTAREA" || t === "SELECT" || el.isContentEditable;
  }
  document.addEventListener("keydown", function (e) {
    var mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey && !e.shiftKey && (e.key === "k" || e.key === "K")) {
      e.preventDefault(); open(); return;
    }
    if (e.repeat) return;
    if (mod || e.altKey || e.shiftKey) return;
    if (document.querySelector("dialog[open]")) return;
    if (editable(e.target)) return;
    if (e.key === "r" || e.key === "R") { e.preventDefault(); click("start-btn"); }
    else if (e.key === "t" || e.key === "T") { e.preventDefault(); toggleTheme(); }
  });
})();
