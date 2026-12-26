(() => {
  const button = document.getElementById("copy-coupon");
  if (!button || !navigator.clipboard) return;
  button.hidden = false;
  button.addEventListener("click", async () => {
    const status = document.getElementById("copy-state");
    try {
      await navigator.clipboard.writeText(document.getElementById("coupon").textContent);
      status.textContent = " Codice copiato";
    } catch {
      status.textContent = " Seleziona e copia il codice sopra";
    }
  });
})();
