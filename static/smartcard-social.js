(() => {
  const byId = id => document.getElementById(id);
  const buttons = document.querySelectorAll('button[data-kind]');
  const url = byId('contact').href;
  const text = byId('copy').textContent;
  const status = msg => { byId('feedback').textContent = msg; };
  async function copy(value) {
    try {
      await navigator.clipboard.writeText(value);
      status("Copiato.");
    } catch {
      const selection = window.getSelection();
      selection.selectAllChildren(byId('copy'));
      status("Copia manualmente il testo selezionato.");
    }
  }
  for (const button of buttons) button.onclick = () => {
    for (const b of buttons) b.setAttribute('aria-pressed', String(b === button));
    const hero = byId('hero');
    hero.src = button.querySelector('img').src;
    hero.alt = button.textContent;
    hero.style.borderRadius = button.dataset.kind === 'profilo' ? '50%' : '0';
    byId('single').href = hero.src + '&save=1';
  };
  byId('copyLink').onclick = () => copy(url);
  byId('copyText').onclick = () => copy(text);
  byId('share').onclick = async () => {
    if (!navigator.share) return copy(text);
    try {
      await navigator.share({text: text.slice(0, text.lastIndexOf('\n')), url});
    } catch (error) {
      if (error.name !== 'AbortError') await copy(text);
    }
  };
})();