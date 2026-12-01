(() => {

    const $ = (id) => document.getElementById(id);
    const statusEl = $("dr-status");

    function setStatus(text, isError) {
        statusEl.innerHTML = "";
        if (!text) return;
        const line = document.createElement("div");
        if (isError) line.className = "generation-error";
        line.textContent = text;
        statusEl.appendChild(line);
    }

    const search = $("dr-search");

    function applySearch() {
        const words = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
        for (const card of document.querySelectorAll(".dr-card")) {
            const text = card.dataset.search || "";
            card.hidden = !words.every((w) => text.includes(w));
        }
    }

    if (search) search.addEventListener("input", applySearch);

    const board = $("dr-board");
    if (board?.dataset.live) {
        const asOf = board.querySelector(".dr-asof");
        fetch(board.dataset.live)
            .then((r) => {
                if (!r.ok) throw new Error(`Drive did not answer (${r.status})`);
                return r.text();
            })
            .then((html) => {
                board.innerHTML = html;
                delete board.dataset.live;
                window.Layout?.apply();
                if (search) applySearch();
            })
            .catch((err) => {
                if (!asOf) return;
                asOf.textContent = `Showing the last read: ${err.message}`;
                asOf.hidden = false;
            });
    }

    const SYNC_POLL_MS = 3000;
    const SYNC_POLL_MAX_MS = 30000;
    const SYNC_FOLLOW_LIMIT_MS = 600000;
    const syncFollowStart = Date.now();

    function followSync(wait) {
        const notice = board?.querySelector("[data-sync-poll]");
        if (!notice) return;
        if (document.hidden) {
            document.addEventListener("visibilitychange", () => followSync(wait), { once: true });
            return;
        }
        if (Date.now() - syncFollowStart > SYNC_FOLLOW_LIMIT_MS) {
            notice.textContent = "Setting up your folders is taking long. Reload the page to check again.";
            return;
        }
        const again = () => setTimeout(() => followSync(Math.min(wait * 1.5, SYNC_POLL_MAX_MS)), wait);
        fetch(notice.dataset.syncPoll)
            .then((response) => (response.ok ? response.json().catch(() => null) : null))
            .then((job) => {
                if (!job) {
                    again();
                    return;
                }
                if (job.status === "done") {
                    window.location.reload();
                    return;
                }
                if (job.status === "failed") {
                    notice.textContent = job.error || "Setting up your folders failed";
                    return;
                }
                again();
            })
            .catch(again);
    }

    followSync(SYNC_POLL_MS);

    function summary(report) {
        if (report.busy) return "A sync is already running";
        const parts = [];
        if (report.created.length) parts.push(`${report.created.length} folders created`);
        if (report.adopted.length) parts.push(`${report.adopted.length} found`);
        if (report.renamed.length) parts.push(`${report.renamed.length} renamed`);
        if (report.posted_folders.length) parts.push(`${report.posted_folders.length} POSTED folders set up`);
        if (report.newly_posted) parts.push(`${report.newly_posted} newly posted`);
        if (report.not_connected.length) {
            parts.push(`not connected to Google Drive yet: ${report.not_connected.join(", ")}`);
        }
        return parts.length ? parts.join(", ") : "Everything was there already";
    }

    const syncBtn = $("dr-sync");
    if (syncBtn) {
        syncBtn.addEventListener("click", async () => {
            syncBtn.disabled = true;
            setStatus("Syncing with Drive…");
            try {
                const response = await fetch("/drive/sync", { method: "POST" });
                const data = await response.json().catch(() => null);
                if (!response.ok) {
                    throw new Error(data?.detail || `Sync failed (${response.status})`);
                }
                if (!data || !Array.isArray(data.failed)) throw new Error("Something went wrong. Try again.");
                if (data.failed.length) {
                    setStatus(`${summary(data)}. Failed: ${data.failed.join("; ")}`, true);
                    syncBtn.disabled = false;
                    return;
                }
                setStatus(summary(data));
                window.location.reload();
            } catch (err) {
                setStatus(err.message, true);
                syncBtn.disabled = false;
            }
        });
    }

    const pick = $("dr-pick");
    if (pick) {
        const ids = (value) => new Set((value || "").split(",").filter(Boolean));
        const already = ids(pick.dataset.already);
        const alreadyVas = ids(pick.dataset.alreadyVas);
        const confirmBox = $("dr-pick-confirm");
        const submit = $("dr-pick-submit");
        const error = $("dr-pick-error");
        let target = null;

        const isIn = (el) =>
            el.dataset.vaFolder ? alreadyVas.has(el.dataset.vaFolder) : already.has(el.dataset.login);
        const markCards = () => {
            for (const card of document.querySelectorAll(".dr-card:not([data-no-phone]), [data-va-folder]")) {
                card.classList.add("dr-pickable");
                card.classList.toggle("dr-picked", isIn(card));
            }
        };
        markCards();
        new MutationObserver(markCards).observe(board, { childList: true });

        board.addEventListener("click", (event) => {
            const card = event.target.closest(".dr-card:not([data-no-phone]), [data-va-folder]");
            if (!card) return;
            event.preventDefault();
            if (isIn(card)) return;
            target = card;
            $("dr-pick-file").textContent = pick.dataset.name;
            $("dr-pick-folder").textContent = card.dataset.folder;
            error.hidden = true;
            submit.disabled = false;
            confirmBox.showModal();
        });
        $("dr-pick-back").addEventListener("click", () => confirmBox.close());
        submit.addEventListener("click", async (event) => {
            event.preventDefault();
            if (!target) return;
            submit.disabled = true;
            try {
                const response = await fetch("/clone/drive-upload", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        job_ids: [pick.dataset.job],
                        login_ids: target.dataset.vaFolder ? [] : [Number(target.dataset.login)],
                        va_ids: target.dataset.vaFolder ? [Number(target.dataset.vaFolder)] : [],
                    }),
                });
                const data = await response.json().catch(() => null);
                if (!response.ok) throw new Error(data?.detail || `Upload refused (${response.status})`);
                window.location.href = pick.dataset.back || `/clone#job-${pick.dataset.job}`;
            } catch (err) {
                error.textContent = err.message;
                error.hidden = false;
                submit.disabled = false;
            }
        });
    }

    document.addEventListener("error", (event) => {
        const img = event.target;
        if (img instanceof HTMLImageElement && img.closest(".dr-file")) img.remove();
    }, true);
})();
