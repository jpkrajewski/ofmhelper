(() => {

    const $ = (id) => document.getElementById(id);
    const statusEl = $("ph-status");

    function setStatus(el, text, isError) {
        if (!el) return;
        el.innerHTML = "";
        if (!text) return;
        const line = document.createElement("div");
        if (isError) line.className = "generation-error";
        line.textContent = text;
        el.appendChild(line);
    }

    async function request(url, body, method = "POST") {
        const options = body === undefined ? {} : {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        };
        const response = await fetch(url, options);
        let data = null;
        try {
            data = await response.json();
        } catch {

        }
        if (!response.ok) {
            const detail = data?.detail;
            const message = typeof detail === "string" ? detail
                : Array.isArray(detail) && detail.length ? detail[0].msg.replace(/^Value error, /, "")
                : `Request failed (${response.status})`;
            const failure = new Error(message);
            failure.status = response.status;
            throw failure;
        }
        return data;
    }

    const cardOf = (el) => el.closest(".ph-card");
    const rowOf = (el) => el.closest(".ph-login");
    const secretsAt = document.querySelector("[data-secrets]")?.dataset.secrets ?? "/phones/logins";
    const secretOf = (row) => request(`${secretsAt}/${row.dataset.loginId}/secret`);

    function flash(button) {
        button.classList.add("is-done");
        window.setTimeout(() => button.classList.remove("is-done"), 1200);
    }

    function copyFallback(text) {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        area.remove();
        return ok;
    }

    async function copy(button, text) {
        let ok = false;
        try {
            if (navigator.clipboard) {
                await navigator.clipboard.writeText(text);
                ok = true;
            } else {
                ok = copyFallback(text);
            }
        } catch {
            ok = copyFallback(text);
        }
        if (ok) flash(button);
        else setStatus(statusEl, "Copy failed: the browser blocked the clipboard.", true);
    }

    const search = $("ph-search");
    if (search) {
        const noMatch = $("ph-no-match");
        search.addEventListener("input", () => {
            const needle = search.value.trim().replace(/^@/, "").toLowerCase();
            let shown = 0;
            document.querySelectorAll("#ph-grid .ph-card").forEach((card) => {
                const match = !needle || card.dataset.search.includes(needle);
                card.hidden = !match;
                if (match) shown += 1;
            });
            if (noMatch) noMatch.hidden = shown > 0;
        });
    }

    document.querySelectorAll("form[data-autosubmit]").forEach((form) => {

        form.addEventListener("submit", () => {
            form.querySelectorAll("select").forEach((field) => {
                field.disabled = field.value === "" || field.value === field.dataset.default;
            });
        });
        form.querySelectorAll("select").forEach((select) => {
            select.addEventListener("change", () => form.requestSubmit());
        });
    });

    document.querySelectorAll(".ph-copy-all").forEach((button) => {
        const row = rowOf(button);
        button.addEventListener("click", async () => {
            const username = JSON.parse(row.dataset.login).username;
            let parts = [username];
            if (row.querySelector(".ph-revealed")) {
                try {
                    const secret = await secretOf(row);
                    const codes = secret.backup_codes.split(/\s*\n\s*/).filter(Boolean).join(" ");
                    parts = [username, secret.password, codes].filter(Boolean);
                } catch (error) {
                    setStatus(statusEl, error.message, true);
                    return;
                }
            }
            await copy(button, parts.join(":"));
        });
    });

    document.querySelectorAll(".ph-reveal").forEach((button) => {
        const row = rowOf(button);
        const panel = row.querySelector(".ph-revealed");
        const password = panel.querySelector("[data-secret]");
        const codes = panel.querySelector("[data-codes]");
        button.addEventListener("click", async () => {
            const shown = button.getAttribute("aria-pressed") === "true";
            if (!shown) {
                try {
                    const secret = await secretOf(row);
                    if (password) password.textContent = secret.password;
                    if (codes) codes.textContent = secret.backup_codes;
                } catch (error) {
                    setStatus(statusEl, error.message, true);
                    return;
                }
            } else {
                if (password) password.textContent = "";
                if (codes) codes.textContent = "";
            }
            panel.hidden = shown;
            button.setAttribute("aria-pressed", String(!shown));
            button.querySelector(".ph-when-hidden").hidden = !shown;
            button.querySelector(".ph-when-shown").hidden = shown;
        });
    });

    document.querySelectorAll(".ph-more").forEach((button) => {
        const card = cardOf(button);
        const more = button.dataset.more;
        button.addEventListener("click", () => {
            const open = button.getAttribute("aria-expanded") === "true";
            card.querySelectorAll(".ph-login[data-extra]").forEach((row) => { row.hidden = open; });
            button.setAttribute("aria-expanded", String(!open));
            button.textContent = open ? `${more} more` : "Show less";
        });
    });

    const phoneDialog = $("ph-dialog");
    const loginDialog = $("ph-login-dialog");
    if (!phoneDialog) return;

    const catalog = JSON.parse($("ph-catalog").textContent);
    const models = new Map();
    catalog.families.forEach((family) => {
        family.models.forEach((model) => models.set(model.id, { family, model }));
    });

    async function act(url, question) {
        if (question && !window.confirm(question)) return;
        try {
            await request(url, {});
            window.location.reload();
        } catch (error) {
            setStatus(statusEl, error.message, true);
        }
    }

    function submitTo(form, statusBox, getTarget, getBody) {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const submit = form.querySelector("[type=submit]");
            submit.disabled = true;
            setStatus(statusBox, "Saving…");
            try {
                await request(getTarget(), getBody());
                window.location.reload();
            } catch (error) {
                setStatus(statusBox, error.message, true);
                submit.disabled = false;
            }
        });
        form.closest("dialog").querySelectorAll("[data-close]").forEach((b) => {
            b.addEventListener("click", () => form.closest("dialog").close());
        });
    }

    const form = $("ph-form");
    const family = $("ph-family");
    const model = $("ph-model");
    const colors = $("ph-colors");
    const drawing = $("ph-drawing");
    let phoneTarget = "/phones/add";

    function option(select, value, label) {
        const el = document.createElement("option");
        el.value = value;
        el.textContent = label;
        select.appendChild(el);
    }

    function pickedColor() {
        return colors.querySelector("input:checked")?.value ?? "";
    }

    function updatePreview() {
        const params = new URLSearchParams({ model: model.value, color: pickedColor() });
        drawing.src = `/phones/drawing.svg?${params}`;
    }

    function fillModel(selected) {
        model.innerHTML = "";
        const fam = catalog.families.find((f) => f.id === family.value);
        const catalogOnly = Boolean(fam);
        phoneDialog.querySelectorAll("[data-catalog-only]").forEach((el) => { el.hidden = !catalogOnly; });
        phoneDialog.querySelectorAll("[data-custom-only]").forEach((el) => { el.hidden = catalogOnly; });
        if (fam) fam.models.forEach((m) => option(model, m.id, m.label));
        if (selected) model.value = selected;
    }

    function fillVariants(color) {
        colors.innerHTML = "";
        const entry = models.get(model.value);
        if (entry) {
            catalog.palettes[entry.model.palette].forEach((c, i) => {
                const label = document.createElement("label");
                label.className = "ph-swatch";
                label.title = c.label;
                const input = document.createElement("input");
                input.type = "radio";
                input.name = "color_id";
                input.value = c.id;
                input.checked = color ? c.id === color : i === 0;
                input.addEventListener("change", updatePreview);
                const dot = document.createElement("span");
                dot.style.setProperty("--finish", c.hex);
                const name = document.createElement("span");
                name.className = "ph-swatch-name";
                name.textContent = c.label;
                label.append(input, dot, name);
                colors.appendChild(label);
            });
        }
        updatePreview();
    }

    family.addEventListener("change", () => { fillModel(); fillVariants(); });
    model.addEventListener("change", () => fillVariants());

    function openPhone(title, target, values) {
        phoneTarget = target;
        phoneDialog.querySelector("h2").textContent = title;
        form.reset();
        ["label", "owner", "phone_number", "notes", "custom_model"].forEach((name) => {
            form.elements[name].value = values[name] ?? "";
        });
        const entry = models.get(values.model_id);
        family.value = entry ? entry.family.id : (values.label ? "" : catalog.families[0].id);
        fillModel(values.model_id);
        fillVariants(values.color_id);
        setStatus($("ph-form-status"), "");
        form.querySelector("[type=submit]").disabled = false;
        phoneDialog.showModal();
    }

    submitTo(form, $("ph-form-status"), () => phoneTarget, () => {
        const inCatalog = family.value !== "";
        return {
            label: form.elements.label.value,
            model_id: inCatalog ? model.value : "",
            color_id: inCatalog ? pickedColor() : "",
            custom_model: inCatalog ? "" : form.elements.custom_model.value,
            owner: form.elements.owner.value,
            phone_number: form.elements.phone_number.value,
            notes: form.elements.notes.value,
        };
    });

    $("ph-add-open").addEventListener("click", () => openPhone("Add phone", "/phones/add", {}));
    document.querySelectorAll(".ph-edit").forEach((button) => {
        button.addEventListener("click", () => {
            const card = cardOf(button);
            const values = JSON.parse(card.dataset.phone);
            openPhone(`Edit ${values.label}`, `/phones/${card.dataset.id}`, values);
        });
    });
    document.querySelectorAll(".ph-retire").forEach((button) => {
        button.addEventListener("click", () => act(`/phones/${cardOf(button).dataset.id}/retire`));
    });
    document.querySelectorAll(".ph-restore").forEach((button) => {
        button.addEventListener("click", () => act(`/phones/${cardOf(button).dataset.id}/restore`));
    });
    document.querySelectorAll(".ph-delete").forEach((button) => {
        button.addEventListener("click", () => {
            const card = cardOf(button);
            const name = JSON.parse(card.dataset.phone).label;
            act(`/phones/${card.dataset.id}/delete`, `Delete ${name}? Logins no other phone has move to Accounts without phones with their passwords, recovery codes and Drive folders.`);
        });
    });

    const loginForm = $("ph-login-form");
    const service = $("ph-login-service");
    const providerField = loginDialog.querySelector("[data-provider]");
    const shared = $("ph-login-shared");
    let loginTarget = "";

    function syncProvider() {
        const custom = service.selectedOptions[0]?.dataset.custom === "true";
        providerField.hidden = !custom;
        loginForm.elements.provider.required = custom;
    }
    service.addEventListener("change", syncProvider);

    function openLogin(title, target, values, secrets, others) {
        loginTarget = target;
        loginDialog.querySelector("h2").textContent = title;
        loginForm.reset();
        service.value = values.service ?? service.options[0].value;
        ["provider", "username", "notes"].forEach((name) => {
            loginForm.elements[name].value = values[name] ?? "";
        });
        loginForm.elements.password.value = secrets?.password ?? "";
        loginForm.elements.backup_codes.value = secrets?.backup_codes ?? "";
        shared.hidden = !others;
        shared.textContent = others ? `Also on ${others}: changes apply there too.` : "";
        syncProvider();
        setStatus($("ph-login-status"), "");
        loginForm.querySelector("[type=submit]").disabled = false;
        loginDialog.showModal();
    }

    loginDialog.addEventListener("close", () => {

        loginForm.elements.password.value = "";
        loginForm.elements.backup_codes.value = "";
    });

    submitTo(loginForm, $("ph-login-status"), () => loginTarget, () => Object.fromEntries(
        ["service", "provider", "username", "password", "backup_codes", "notes"].map((f) => [f, loginForm.elements[f].value]),
    ));

    document.querySelectorAll(".ph-add-login").forEach((button) => {
        button.addEventListener("click", () => {
            const card = cardOf(button);
            const name = JSON.parse(card.dataset.phone).label;
            openLogin(`Add login to ${name}`, `/phones/${card.dataset.id}/logins`, {}, null, "");
        });
    });
    document.querySelectorAll(".ph-login-edit").forEach((button) => {
        button.addEventListener("click", async () => {
            const row = rowOf(button);
            try {
                const secrets = await secretOf(row);
                openLogin("Edit login", `/phones/logins/${row.dataset.loginId}`, JSON.parse(row.dataset.login), secrets, row.dataset.others);
            } catch (error) {
                setStatus(statusEl, error.message, true);
            }
        });
    });
    document.querySelectorAll(".ph-login-restore").forEach((button) => {
        button.addEventListener("click", () => {
            const id = button.closest("[data-login-id]").dataset.loginId;
            act(`/phones/logins/${id}/restore`);
        });
    });

    const pick = $("ph-pick");
    if (pick) {
        const handle = pick.dataset.handle;
        const pickName = pick.dataset.name;
        const loginId = pick.dataset.login;
        const onePerPhone = pick.dataset.onePerPhone === "true";
        const confirmBox = $("ph-pick-confirm");
        const question = $("ph-pick-question");
        const pickSubmit = $("ph-pick-submit");
        const pickError = $("ph-pick-error");
        let target = null;
        let replace = false;

        document.querySelectorAll(".ph-card[data-pickable]").forEach((card) => {
            card.classList.add("ph-pickable");
            card.addEventListener("click", (event) => {
                if (event.target.closest("a, button, input, summary")) return;
                const name = JSON.parse(card.dataset.phone).label;
                const others = (card.dataset.has || "").split(",").filter((h) => h && h !== handle);
                const old = others.map((h) => `@${h}`).join(", ");
                target = card;
                replace = onePerPhone && others.length > 0;
                question.textContent = replace
                    ? `${name} already has ${old}. Replace it with @${handle}? ${old} moves to Accounts without phones.`
                    : `Connect ${pickName} to ${name}?`;
                pickSubmit.textContent = replace ? "Replace" : "Connect";
                pickError.hidden = true;
                pickSubmit.disabled = false;
                confirmBox.showModal();
            });
        });
        $("ph-pick-back").addEventListener("click", () => confirmBox.close());
        pickSubmit.addEventListener("click", async (event) => {
            event.preventDefault();
            if (!target) return;
            pickSubmit.disabled = true;
            try {
                if (loginId) {
                    await request(`/phones/${target.dataset.id}/logins/${loginId}`, { replace }, "PUT");
                } else {
                    await request(`/phones/${target.dataset.id}/accounts`, {
                        account_id: Number(pick.dataset.account),
                        replace,
                    });
                }
                window.location.href = `/phones#phone-${target.dataset.id}`;
            } catch (error) {
                pickError.textContent = error.message;
                pickError.hidden = false;
                pickSubmit.disabled = false;
            }
        });
    }

    const removeBox = $("ph-remove-confirm");
    const removeSubmit = $("ph-remove-submit");
    const removeError = $("ph-remove-error");
    let removeUrl = "";
    document.querySelectorAll(".ph-login-remove").forEach((button) => {
        button.addEventListener("click", () => {
            const row = rowOf(button);
            const card = cardOf(button);
            const name = JSON.parse(row.dataset.login).username;
            const phone = JSON.parse(card.dataset.phone).label;
            removeUrl = `/phones/${card.dataset.id}/logins/${row.dataset.loginId}/delete`;
            $("ph-remove-question").textContent = row.dataset.others
                ? `Remove ${name} from ${phone}? It stays on ${row.dataset.others}.`
                : `Remove ${name} from ${phone}? It moves to Accounts without phones with its password, recovery codes and Drive folder.`;
            removeError.hidden = true;
            removeSubmit.disabled = false;
            removeBox.showModal();
        });
    });
    $("ph-remove-back").addEventListener("click", () => removeBox.close());
    removeSubmit.addEventListener("click", async (event) => {
        event.preventDefault();
        removeSubmit.disabled = true;
        try {
            await request(removeUrl, {});
            window.location.reload();
        } catch (error) {
            if (error.status === 404) {
                window.location.reload();
                return;
            }
            removeError.textContent = error.message;
            removeError.hidden = false;
            removeSubmit.disabled = false;
        }
    });
})();
