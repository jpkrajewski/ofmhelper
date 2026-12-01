(() => {
    const ENDPOINT = "/phones/revisions";

    function zone() {
        const found = document.cookie.match(/(?:^|;\s*)ofm_timezone=([^;]+)/);
        return found ? decodeURIComponent(found[1]) : undefined;
    }

    function localTimes(list) {
        list.querySelectorAll("time[datetime]").forEach((el) => {
            const when = new Date(el.dateTime);
            if (Number.isNaN(when.getTime())) return;
            const options = { dateStyle: "medium", timeStyle: "short" };
            try {
                el.textContent = when.toLocaleString(undefined, { ...options, timeZone: zone() });
            } catch {
                el.textContent = when.toLocaleString(undefined, options);
            }
        });
    }

    function fail(box, text) {
        box.textContent = text;
        box.hidden = !text;
    }

    function load(list, errorBox) {
        fail(errorBox, "");
        return fetch(ENDPOINT)
            .then((response) => {
                if (!response.ok) throw new Error(`history ${response.status}`);
                return response.text();
            })
            .then((html) => {
                list.innerHTML = html;
                localTimes(list);
            })
            .catch(() => fail(errorBox, "Could not load the history. Try again."));
    }

    document.addEventListener("DOMContentLoaded", () => {
        const dialog = document.getElementById("ph-history");
        const list = document.getElementById("ph-revisions");
        const errorBox = document.getElementById("ph-history-error");
        const opener = document.getElementById("ph-history-open");
        if (!dialog || !list || !opener) return;

        opener.addEventListener("click", () => {
            dialog.showModal();
            load(list, errorBox);
        });
        document.getElementById("ph-history-close").addEventListener("click", () => dialog.close());
    });
})();
