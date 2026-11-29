(() => {
    const PREFIX = "/clone-long";
    const TASK = "clone_long";
    const NO_ANSWER = "Could not reach the server. Try again.";
    const WENT_WRONG = "Something went wrong. Try again.";
    const REDRAW_WAITS_MS = [1000, 2000, 4000, 8000];
    const WATCH_FIRST_MS = 3000;
    const WATCH_MAX_MS = 15000;
    const MAX_CARD_FETCHES = 3;
    const CARD_FETCH_TIMEOUT_MS = 20000;
    const cardFetches = { running: 0, waiting: [] };
    const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
    const credits = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

    function readLength(item) {
        return new Promise((resolve) => {
            const video = document.createElement("video");
            video.preload = "metadata";
            const src = item.file
                ? URL.createObjectURL(item.file)
                : `/refs/file?path=${encodeURIComponent(item.path)}`;
            const done = (seconds) => {
                if (item.file) URL.revokeObjectURL(src);
                video.removeAttribute("src");
                resolve(seconds);
            };
            video.addEventListener("loadedmetadata", () => done(video.duration));
            video.addEventListener("error", () => done(Number.NaN));
            video.src = src;
        });
    }

    function init(form) {
        const picker = form.querySelector('.file-picker[data-field="video"]');
        const provider = form.querySelector('[name="provider"]');
        const resolution = form.querySelector('[name="resolution"]');
        const quote = document.getElementById("clone-long-quote");
        const rates = JSON.parse(form.dataset.rates || "{}");
        const maxVideo = Number(form.dataset.maxVideo);
        let seconds = null;

        let pick = 0;

        function render() {
            const rate = rates[provider.value];
            quote.hidden = seconds === null || !rate;
            if (quote.hidden) return;
            if (!Number.isFinite(seconds)) {
                quote.textContent = "Could not read the video's length";
                return;
            }
            if (seconds > maxVideo) {
                quote.textContent = `${seconds.toFixed(0)} s · the longest is ${maxVideo} s`;
                return;
            }
            const maxPiece = Number(rate.max_piece_s);
            const pieces = seconds > maxPiece ? Math.ceil(seconds / maxPiece) : 1;
            const perSecond = rate.billable ? rate.credits_per_s[resolution.value] || 0 : 0;
            const total = seconds * perSecond;
            const noun = pieces === 1 ? "piece" : "pieces";
            quote.textContent =
                `${seconds.toFixed(0)} s · ${pieces} ${noun} · ` +
                `${usd.format(total * rate.usd_per_credit)} · ${credits.format(total)} credits`;
        }

        function update() {
            const [item] = window.FilePicker.items(picker);
            const current = ++pick;
            if (!item) {
                seconds = null;
                render();
                return;
            }
            readLength(item).then((length) => {
                if (current !== pick) return;
                seconds = length;
                render();
            });
        }

        form.addEventListener("submit", () => {
            const empty = document.getElementById("clone-long-empty");
            if (empty) empty.hidden = true;
        });
        picker.addEventListener("filepicker:change", update);
        provider.addEventListener("change", render);
        resolution.addEventListener("change", render);

        const prefill = JSON.parse(form.dataset.prefillVideo || "[]");
        if (prefill.length) window.FilePicker.setExisting("video", prefill);
        update();
    }

    function fill(form, params) {
        const image = params.source_image || params.image;
        const video = params.source_video || params.video;
        window.FilePicker.setExisting("image", image ? [image] : []);
        window.FilePicker.setExisting("video", video ? [video] : []);
        const prompt = form.querySelector('[name="prompt"]');
        if (params.prompt) prompt.value = params.prompt;
        const resolution = form.querySelector('[name="resolution"]');
        if (params.resolution) resolution.value = params.resolution;
        const provider = form.querySelector('[name="provider"]');
        if (
            params.provider &&
            provider.value !== params.provider &&
            provider.querySelector(`option[value="${params.provider}"]`)
        ) {
            provider.value = params.provider;
            provider.dispatchEvent(new Event("change"));
        }
        resolution.dispatchEvent(new Event("change"));
        form.scrollIntoView({ behavior: "smooth" });
    }

    function initRecreate(form) {
        document.getElementById("results-panel").addEventListener("click", (e) => {
            if (!e.target.closest(".recreate-btn")) return;
            const card = e.target.closest(".result-item[data-params]");
            if (card) fill(form, JSON.parse(card.dataset.params));
        });
    }

    function parseJson(text) {
        try {
            return JSON.parse(text);
        } catch {
            return null;
        }
    }

    function takeFetchTurn() {
        if (cardFetches.running < MAX_CARD_FETCHES) {
            cardFetches.running++;
            return Promise.resolve();
        }
        return new Promise((resolve) => cardFetches.waiting.push(resolve));
    }

    function giveFetchTurn() {
        const next = cardFetches.waiting.shift();
        if (next) next();
        else cardFetches.running--;
    }

    async function freshCard(card, wanted = () => true) {
        await takeFetchTurn();
        try {
            if (!card.isConnected || !wanted()) return null;
            const jobId = card.dataset.jobId;
            const r = await fetch(`${PREFIX}/cards/${encodeURIComponent(jobId)}`, {
                signal: AbortSignal.timeout(CARD_FETCH_TIMEOUT_MS),
            });
            if (!r.ok) throw new Error(`card refresh refused (${r.status})`);
            const holder = document.createElement("template");
            holder.innerHTML = await r.text();
            const fresh = holder.content.querySelector(".result-item[data-job-id]");
            if (fresh?.dataset.jobId !== jobId) throw new Error("card refresh answered no card");
            return fresh;
        } finally {
            giveFetchTurn();
        }
    }

    function pause(ms) {
        return new Promise((resolve) => setTimeout(resolve, ms));
    }

    function inProgress(card) {
        return card.querySelector(":scope > .result-file .spinner") !== null;
    }

    function signature(card) {
        let text = card.querySelector(":scope > .result-file")?.textContent || "";
        for (const button of card.querySelectorAll(":scope > .piece-btn")) {
            text += `|${button.dataset.index}|${button.textContent}`;
        }
        return text.replace(/\s+/g, " ").trim();
    }

    function patch(card, fresh) {
        const line = card.querySelector(":scope > .result-file");
        const freshLine = fresh.querySelector(":scope > .result-file");
        if (line && freshLine) line.replaceWith(freshLine);
        for (const old of card.querySelectorAll(":scope > .piece-refusal, :scope > .piece-btn")) {
            old.remove();
        }
        card.append(...fresh.querySelectorAll(":scope > .piece-refusal, :scope > .piece-btn"));
    }

    function place(card, fresh) {
        if (inProgress(card) && "pending" in fresh.dataset) {
            if (signature(card) !== signature(fresh)) patch(card, fresh);
            return;
        }
        card.replaceWith(fresh);
        window.Generation.resumePendingCards();
    }

    async function redraw(card) {
        for (let attempt = 0; ; attempt++) {
            try {
                const fresh = await freshCard(card);
                if (!fresh || !card.isConnected) return;
                place(card, fresh);
                return;
            } catch (err) {
                if (attempt >= REDRAW_WAITS_MS.length) throw err;
                console.warn("a long clone card could not be fetched, trying again", err);
                await pause(REDRAW_WAITS_MS[attempt]);
                if (!card.isConnected) return;
            }
        }
    }

    function pollAgain(card) {
        card.dataset.pending = "";
        card.dataset.pollPrefix = PREFIX;
        card.dataset.pollKind = "video";
        card.removeAttribute("data-resumed");
        window.Generation.resumePendingCards();
    }

    function say(card, text) {
        const box = card.querySelector(".piece-refusal");
        if (!box) return;
        box.textContent = text;
        box.hidden = !text;
    }

    function refusalOf(xhr) {
        const data = parseJson(xhr.responseText);
        const json = (xhr.getResponseHeader("content-type") || "").includes("json");
        if (!json || data === null) return WENT_WRONG;
        if (xhr.status >= 200 && xhr.status < 300) return null;
        return typeof data.detail === "string" ? data.detail : WENT_WRONG;
    }

    function setBusy(card, busy) {
        for (const button of card.querySelectorAll(".piece-btn")) button.disabled = busy;
    }

    async function proceed(button) {
        const card = button.closest(".result-item[data-job-id]");
        if (!card || button.disabled) return;
        const formData = new FormData();
        formData.append("index", button.dataset.index || "");
        if (button.dataset.regenerate) formData.append("regenerate", button.dataset.regenerate);
        const typed = document.querySelector('#clone-long-form [name="api_key"]')?.value;
        if (typed) formData.append("api_key", typed);
        const key = window.Idempotency.keyFor(button, formData);
        const headers = { [window.Idempotency.HEADER]: key };
        setBusy(card, true);
        say(card, "");
        let xhr;
        try {
            xhr = await window.Idempotency.send(() =>
                window.UploadGuard.post(button.dataset.url, formData, () => {}, headers)
            );
        } catch (err) {
            console.error("the next long clone piece did not reach the server", err);
            setBusy(card, false);
            say(card, NO_ANSWER);
            return;
        }
        const loginUrl = xhr.status === 401 ? parseJson(xhr.responseText)?.login_url : null;
        if (loginUrl) {
            window.UploadGuard.sessionGone();
            window.SessionExpiry.expire(loginUrl);
            return;
        }
        const refusal = refusalOf(xhr);
        if (refusal !== null) {
            window.Idempotency.refused(button, key, xhr.status);
            setBusy(card, false);
            say(card, refusal);
            return;
        }
        window.Idempotency.holdUntilSettled(button, key, [card.dataset.jobId]);
        redraw(card).catch((err) => {
            console.error("could not redraw a continued long clone", err);
            pollAgain(card);
        });
    }

    async function refreshWaiting(gallery) {
        const checks = [];
        for (const card of gallery.querySelectorAll(":scope > .result-item[data-job-id]")) {
            if (!inProgress(card)) continue;
            const wanted = () => !document.hidden && inProgress(card);
            const check = freshCard(card, wanted).then((fresh) => {
                if (fresh && card.isConnected && inProgress(card) && "pending" in fresh.dataset) {
                    place(card, fresh);
                }
            });
            checks.push(check);
        }
        for (const result of await Promise.allSettled(checks)) {
            if (result.status === "rejected") {
                console.warn("a running long clone card could not be refreshed", result.reason);
            }
        }
        return checks.length;
    }

    function watchWaiting(gallery, waitMs) {
        setTimeout(async () => {
            if (document.hidden) {
                document.addEventListener(
                    "visibilitychange",
                    () => watchWaiting(gallery, WATCH_FIRST_MS),
                    { once: true }
                );
                return;
            }
            const watched = await refreshWaiting(gallery);
            watchWaiting(gallery, watched ? Math.min(waitMs * 1.5, WATCH_MAX_MS) : WATCH_MAX_MS);
        }, waitMs);
    }

    function initCards() {
        const panel = document.getElementById("results-panel");
        const gallery = panel?.querySelector(".results");
        if (!gallery) return;
        watchWaiting(gallery, WATCH_FIRST_MS);
        panel.addEventListener("click", (e) => {
            const button = e.target.closest(".piece-btn");
            if (!button) return;
            proceed(button).catch((err) => console.error("the next long clone piece failed", err));
        });
        const settled = (e) => {
            const card = e.target;
            if (card.dataset?.task !== TASK || !card.dataset.jobId) return;
            redraw(card).catch((err) => {
                console.error("could not redraw a long clone card", err);
                if (card.isConnected) pollAgain(card);
            });
        };
        gallery.addEventListener("gallery:card-ready", settled);
        gallery.addEventListener("gallery:card-failed", settled);
    }

    document.addEventListener("DOMContentLoaded", () => {
        initCards();
        const form = document.getElementById("clone-long-form");
        if (!form) return;
        init(form);
        initRecreate(form);
    });
})();
