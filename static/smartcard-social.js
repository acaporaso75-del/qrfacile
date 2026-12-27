(() => {
  const byId = id => document.getElementById(id);
  const buttons = document.querySelectorAll('button[data-kind]');
  const url = byId('contact').href;
  const text = byId('copy').textContent;
  const status = msg => { byId('feedback').textContent = msg; };
  async function enableCheck() {
    const panel = byId('scan-photo');
    if (!panel || !window.BarcodeDetector || !window.createImageBitmap) return;
    if (!(await BarcodeDetector.getSupportedFormats()).includes('qr_code')) return;
    const detector = new BarcodeDetector({formats: ['qr_code']});
    const input = byId('scan-file');
    const result = byId('scan-result');
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      input.disabled = true;
      result.textContent = 'Verifica in corso…';
      let bitmap;
      try {
        if (file.size > 12 * 1024 * 1024 || !['image/png','image/jpeg','image/webp'].includes(file.type)) {
          result.textContent = 'Usa un PNG, JPEG o WebP fino a 12 MB.';
          return;
        }
        bitmap = await createImageBitmap(file);
        const codes = await detector.detect(bitmap);
        if (codes.length !== 1) {
          result.textContent = 'Ritaglia lo screenshot intorno a un solo QR e riprova.';
        } else {
          result.textContent = codes[0].rawValue === url
            ? 'QR leggibile. Il link corrisponde al tuo biglietto.'
            : 'Attenzione, il QR contiene un altro indirizzo.';
        }
      } catch {
        result.textContent = 'Verifica non riuscita. Prova dalla galleria del telefono.';
      } finally {
        if (bitmap) bitmap.close();
        input.value = '';
        input.disabled = false;
      }
    };
    panel.hidden = false;
  }
  enableCheck().catch(() => { /* Keep the gallery instructions on unsupported devices. */ });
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