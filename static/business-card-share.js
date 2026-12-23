const button = document.getElementById("share-contact");
button?.addEventListener("click", async () => {
  const url = window.location.origin + window.location.pathname;
  try {
    if (navigator.share) {
      await navigator.share({ title: document.title, url });
      return;
    }
  } catch (error) {
    if (error.name === "AbortError") return;
  }
  const field = document.getElementById("share-link");
  field.value = url;
  field.hidden = false;
  field.focus();
  field.select();
});
