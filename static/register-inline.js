// Keep the original controls alive. Never serialize a draft into browser storage.
(() => {
  "use strict";
  const form = document.querySelector('form[action="/register-winery"],form[action="/register-studio"],form[action="/register-business"]');
  if (!form || !window.fetch || !window.AbortController || !window.URLSearchParams) return;

  const input = name => form.elements.namedItem(name);
  const submit = form.querySelector('button[type="submit"]');
  const alert = document.createElement("div");
  alert.tabIndex = -1;
  alert.setAttribute("role", "alert");
  alert.style.cssText = "color:#991b1b;font-weight:600;margin:8px 0;line-height:1.45;overflow-wrap:anywhere";
  let active;
  let busy = false;

  function clear() {
    if (active) {
      active.removeAttribute("aria-invalid");
      active.removeAttribute("aria-describedby");
      active = null;
    }
    alert.remove();
    alert.replaceChildren();
  }

  function link(label, href) {
    const a = document.createElement("a");
    a.href = href;
    a.textContent = label;
    a.style.textDecoration = "underline";
    alert.append(" ", a);
  }

  function feedback({message, field, existing, updated, reload}) {
    clear();
    const control = input(field);
    // Same id as the message printed by the server, which this one replaces.
    alert.id = (field || "registration") + "-error";
    document.getElementById(alert.id)?.remove();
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
    if (updated) {
      input("terms_accepted").checked = false;
      input("privacy_acknowledged").checked = false;
      link("Ricarica i documenti aggiornati", location.href);
    }
    if (reload) link("Ricarica la pagina", location.href);
    const target = active || alert;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: "center"});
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
    const timer = setTimeout(() => controller.abort(), 25000);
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
      if (response.status === 422 && typeof data.message === "string") {
        feedback(data);
      } else if (response.ok && typeof data.login === "string" && data.login.startsWith("/login?created=1")) {
        location.replace(data.login);
        leaving = true;
      } else if (response.status >= 400 && response.status < 500) {
        // Refused before reaching the registration: the account was not created.
        feedback({message: "La richiesta non è stata accettata e l’account non è stato creato. Ricarica la pagina e riprova.", reload: true});
      } else {
        throw new Error();
      }
    } catch {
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
