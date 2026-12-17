(function () {
  "use strict";

  var mq = window.matchMedia("(max-width: 480px)");
  var moreBtn = document.getElementById("header-more-btn");
  var tools = document.getElementById("header-tools");
  var newRace = document.getElementById("new-race-toggle");

  if (!moreBtn || !tools) return;

  var newRaceHome = newRace ? newRace.parentNode : null;
  var newRaceNext = newRace ? newRace.nextElementSibling : null;

  function isMobile() {
    return mq.matches;
  }

  function isOpen() {
    return tools.getAttribute("data-open") === "true";
  }

  function setOpen(open) {
    if (!isMobile()) open = false;
    tools.setAttribute("data-open", open ? "true" : "false");
    moreBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function placeNewRace() {
    if (!newRace) return;
    if (isMobile()) {
      if (newRace.parentNode !== tools) tools.appendChild(newRace);
    } else if (newRaceHome && newRace.parentNode !== newRaceHome) {
      if (newRaceNext && newRaceNext.parentNode === newRaceHome) {
        newRaceHome.insertBefore(newRace, newRaceNext);
      } else {
        newRaceHome.appendChild(newRace);
      }
    }
  }

  function sync() {
    placeNewRace();
    if (!isMobile()) setOpen(false);
  }

  moreBtn.addEventListener("click", function (event) {
    event.stopPropagation();
    setOpen(!isOpen());
  });

  var closeOnClick = "#replay-btn, #theme-btn, #sound-btn";

  tools.addEventListener("click", function (event) {
    if (!isOpen()) return;
    var target = event.target;
    if (!(target instanceof Element)) return;
    if (!target.closest(closeOnClick)) return;
    setOpen(false);
    moreBtn.focus();
  });

  document.addEventListener("click", function (event) {
    if (!isOpen()) return;
    var target = event.target;
    if (!(target instanceof Element)) return;
    if (tools.contains(target) || moreBtn.contains(target)) return;
    setOpen(false);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || !isOpen()) return;
    var active = document.activeElement;
    if (!active) return;
    if (!tools.contains(active) && !moreBtn.contains(active)) return;
    event.preventDefault();
    setOpen(false);
    moreBtn.focus();
  });

  if (mq.addEventListener) {
    mq.addEventListener("change", sync);
  } else if (mq.addListener) {
    mq.addListener(sync);
  }

  sync();
})();
