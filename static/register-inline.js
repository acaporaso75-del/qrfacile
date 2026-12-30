// Keep the original controls alive. Never serialize a draft into browser storage.
(() => {
  "use strict";
  const form = document.querySelector("form[data-login-next]");
  if (!form || !window.fetch || !window.AbortController || !window.URLSearchParams) return;

  const input = name => form.elements.namedItem(name);
  const submit = form.querySelector('button[type="submit"]');
  const alert = document.createElement("div");
  alert.tabIndex = -1;
  alert.setAttribute("role", "alert");
  alert.style.cssText = "color:#991b1b;font-weight:600;margin:8px 0;line-height:1.45;overflow-wrap:anywhere";
  let active;
  let busy = false;
  let uncertain = false;

  function clear() {
    if (active) {
      active.removeAttribute("aria-invalid");
      active.removeAttribute("aria-describedby");
      active = null;
    }
    alert.remove();
    alert.replaceChildren();
    // An error printed by the server belongs to the previous attempt.
    document.querySelectorAll('.note-err[role="alert"]').forEach(note => note.remove());
    form.querySelectorAll('[id$="-error"]').forEach(note => note.remove());
    form.querySelectorAll('[aria-invalid]').forEach(field => {
      field.removeAttribute("aria-invalid");
      field.removeAttribute("aria-describedby");
    });
  }

  function link(label, href) {
    const a = document.createElement("a");
    a.href = href;
    a.textContent = label;
    a.style.textDecoration = "underline";
    alert.append(" ", a);
  }

  function feedback({message, field, existing, reload}) {
    clear();
    const control = input(field);
    // Same id as the message printed by the server, which this one replaces.
    alert.id = (field || "registration") + "-error";
    if (control instanceof HTMLInputElement && control.type !== "hidden") {
      active = control;
      const panel = active.closest("details");
      if (panel) panel.open = true;
      active.setAttribute("aria-invalid", "true");
      active.setAttribute("aria-describedby", alert.id);
      (active.closest("fieldset") || active.closest("label") || active).after(alert);
    } else {
      submit.before(alert);
    }
    alert.textContent = message;
    if (existing) {
      const next = form.dataset.loginNext;
      link("Accedi", next ? "/login?next=" + encodeURIComponent(next).replaceAll("%2F", "/") : "/login");
      link("Password dimenticata?", "/forgot-password");
    }
    // Without the fragment, which would only scroll the page.
    if (reload) link("Ricarica la pagina", location.pathname + location.search);
    const target = active || alert;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: "center"});
  }

  async function refreshDocuments(signal) {
    // Keep typed values in this tab. The fresh form supplies only its legal section.
    const response = await fetch(new URL(form.action).pathname, {
      credentials: "same-origin", mode: "same-origin", redirect: "error", cache: "no-store", signal
    });
    if (!response.ok || !response.headers.get("content-type")?.startsWith("text/html")) throw new Error();
    const fresh = new DOMParser().parseFromString(await response.text(), "text/html");
    const fieldset = fresh.querySelector('form[data-login-next] input[name="terms_accepted"]')?.closest("fieldset");
    const current = input("terms_accepted").closest("fieldset");
    if (!fieldset || !current || fieldset.querySelectorAll("input").length !== 2) throw new Error();
    for (const name of ["terms_accepted", "privacy_acknowledged"]) {
      const box = fieldset.querySelector('input[type="checkbox"][name="' + name + '"][required]');
      if (!box || !box.value) throw new Error();
      box.defaultChecked = box.checked = false;
    }
    current.replaceWith(fieldset);
  }

  form.addEventListener("input", e => {
    if (e.target === active) clear();
  });
  form.addEventListener("invalid", e => {
    const panel = e.target.closest("details");
    if (panel) panel.open = true;
  }, true);

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    clear();
    if (input("password").value !== input("password_confirm").value) {
      feedback({message: "Le password non coincidono", field: "password_confirm"});
      return;
    }
    busy = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 60000);
    const label = submit.textContent;
    let leaving = false;
    try {
      submit.disabled = true;
      submit.textContent = "Registrazione in corso…";
      const response = await fetch(form.action, {
        method: "POST", credentials: "same-origin", mode: "same-origin", redirect: "error",
        headers: {"X-QRFacile-Registration": "inline"},
        body: new URLSearchParams(new FormData(form)), signal: controller.signal
      });
      const data = await response.json().catch(() => ({}));
      if (response.status === 422 && data.updated === true) {
        input("password").value = input("password_confirm").value = "";
        input("terms_accepted").checked = input("privacy_acknowledged").checked = false;
        try {
          await refreshDocuments(controller.signal);
          feedback(data);
        } catch {
          feedback({message: "Impossibile aggiornare i documenti. Ricarica la pagina prima di riprovare.", reload: true});
        }
      } else if (response.status === 422 && typeof data.message === "string") {
        feedback(data);
      } else if (response.ok && typeof data.login === "string" && data.login.startsWith("/login?created=1")) {
        location.replace(data.login);
        leaving = true;
      } else if (response.status >= 400 && response.status < 500 && !uncertain) {
        // Refused before reaching the registration: the account was not created.
        feedback({message: "La richiesta non è stata accettata e l’account non è stato creato. Ricarica la pagina e riprova.", reload: true});
      } else {
        throw new Error();
      }
    } catch {
      // From now on an earlier attempt may have created the account.
      uncertain = true;
      feedback({message: "Non abbiamo ricevuto conferma. Prima di riprovare, controlla la tua email."});
    } finally {
      clearTimeout(timer);
      if (!leaving) {
        busy = false;
        submit.disabled = false;
        submit.textContent = label;
      }
    }
  });
})();
