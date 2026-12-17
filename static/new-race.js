(function () {
    "use strict";

    const STORAGE_KEY = "photoFinish.recentRepos";
    const MAX_RECENT = 5;

    const toggle = document.getElementById("new-race-toggle");
    const dialog = document.getElementById("new-race-dialog");
    const form = document.getElementById("new-race-form");
    const rootInput = document.getElementById("new-race-root");
    const commandInput = document.getElementById("new-race-command");
    const sourceInput = document.getElementById("new-race-source");
    const fixtureInput = document.getElementById("new-race-fixture");
    const statusEl = document.getElementById("new-race-status");
    const submitBtn = document.getElementById("new-race-submit");
    const closeBtn = document.getElementById("new-race-close");
    const cancelBtn = document.getElementById("new-race-cancel");
    const recentWrap = document.getElementById("new-race-recent");
    const recentList = document.getElementById("new-race-recent-list");

    if (!toggle || !dialog || !form) {
        return;
    }

    let busy = false;

    function setStatus(message, kind) {
        statusEl.textContent = message || "";
        statusEl.dataset.kind = kind || "";
    }

    function readRecent() {
        try {
            const raw = window.localStorage.getItem(STORAGE_KEY);
            if (!raw) {
                return [];
            }
            const parsed = JSON.parse(raw);
            if (!Array.isArray(parsed)) {
                return [];
            }
            return parsed
                .filter((path) => typeof path === "string" && path.trim())
                .slice(0, MAX_RECENT);
        } catch (err) {
            return [];
        }
    }

    function writeRecent(paths) {
        try {
            window.localStorage.setItem(STORAGE_KEY, JSON.stringify(paths.slice(0, MAX_RECENT)));
        } catch (err) {
            /* Storage is a convenience only; ignore quota or privacy errors. */
        }
    }

    function rememberPath(path) {
        const trimmed = path.trim();
        if (!trimmed) {
            return;
        }
        const next = [trimmed, ...readRecent().filter((entry) => entry !== trimmed)];
        writeRecent(next);
        renderRecent();
    }

    function renderRecent() {
        const paths = readRecent();
        recentList.textContent = "";
        if (!paths.length) {
            recentWrap.hidden = true;
            return;
        }
        paths.forEach((path) => {
            const item = document.createElement("li");
            const button = document.createElement("button");
            button.type = "button";
            button.className = "new-race-recent-item";
            button.textContent = path;
            button.title = path;
            button.addEventListener("click", () => {
                rootInput.value = path;
                rootInput.focus();
            });
            item.appendChild(button);
            recentList.appendChild(item);
        });
        recentWrap.hidden = false;
    }

    function setBusy(next) {
        busy = next;
        submitBtn.disabled = next;
        submitBtn.setAttribute("aria-busy", next ? "true" : "false");
        rootInput.disabled = next;
        commandInput.disabled = next;
        sourceInput.disabled = next;
        fixtureInput.disabled = next;
    }

    function openDialog() {
        setStatus("", "");
        setBusy(false);
        renderRecent();
        if (typeof dialog.showModal === "function") {
            dialog.showModal();
        } else {
            dialog.setAttribute("open", "");
        }
        rootInput.focus();
    }

    function closeDialog() {
        if (busy) {
            return;
        }
        if (typeof dialog.close === "function") {
            dialog.close();
        } else {
            dialog.removeAttribute("open");
        }
    }

    function parseSource(value) {
        return value
            .split(",")
            .map((part) => part.trim())
            .filter(Boolean);
    }

    async function handleSubmit(event) {
        event.preventDefault();
        if (busy) {
            return;
        }

        const root = rootInput.value.trim();
        const command = commandInput.value.trim();
        const source = parseSource(sourceInput.value);

        if (!root) {
            setStatus("Enter the absolute path to a repository.", "error");
            rootInput.focus();
            return;
        }
        if (!command) {
            setStatus("Enter a pytest command.", "error");
            commandInput.focus();
            return;
        }
        if (!source.length) {
            setStatus("List at least one repo-relative Python source file.", "error");
            sourceInput.focus();
            return;
        }
        if (!fixtureInput.checked) {
            setStatus("Confirm this is a vetted public fixture.", "error");
            fixtureInput.focus();
            return;
        }
        if (typeof window.startRun !== "function") {
            setStatus("Race runner unavailable. Reload and try again.", "error");
            return;
        }

        setStatus("Checking repository and test…", "pending");
        setBusy(true);

        try {
            await window.startRun(
                { root, command, source, public_fixture: true },
                {
                    onAccepted() {
                        rememberPath(root);
                        setBusy(false);
                        setStatus("", "");
                        closeDialog();
                    },
                    onRejected(message) {
                        setBusy(false);
                        setStatus(message || "The race could not start.", "error");
                    },
                }
            );
        } catch (err) {
            setBusy(false);
            setStatus("The race could not start.", "error");
        }
    }

    toggle.addEventListener("click", openDialog);
    closeBtn.addEventListener("click", closeDialog);
    cancelBtn.addEventListener("click", closeDialog);
    form.addEventListener("submit", handleSubmit);
    dialog.addEventListener("cancel", (event) => {
        if (busy) {
            event.preventDefault();
        }
    });

    async function init() {
        try {
            const response = await fetch("/race-info", { headers: { Accept: "application/json" } });
            if (!response.ok) {
                return;
            }
            const info = await response.json();
            if (info && info.workspace_enabled === true) {
                toggle.hidden = false;
            }
        } catch (err) {
            /* Leave the toggle hidden when the capability is unknown. */
        }
    }

    init();
})();
