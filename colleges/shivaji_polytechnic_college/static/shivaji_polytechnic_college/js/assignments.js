(() => {
  const form = document.getElementById('assignment-submission');
  const text = document.getElementById('assignment-text');
  const status = document.getElementById('draft-status');
  const timer = document.getElementById('assignment-countdown');
  let dirty = false, saving = false;
  if (text) text.addEventListener('input', () => { dirty = true; });
  async function save() {
    if (!form || !text || !dirty || saving) return;
    saving = true;
    const snapshot = text.value;
    const body = new FormData();
    body.set('text', snapshot);
    body.set('csrfmiddlewaretoken', form.querySelector('[name=csrfmiddlewaretoken]').value);
    try {
      const response = await fetch(form.dataset.autosave, {method:'POST',body,credentials:'same-origin'});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Draft could not be saved.');
      dirty = text.value !== snapshot;
      status.textContent = 'Draft saved at ' + new Date(result.at).toLocaleTimeString();
    } catch (error) { status.textContent = error.message; }
    finally { saving = false; }
  }
  setInterval(save, 10000);
  function countdown() {
    if (!timer) return;
    const seconds = Math.max(0, Math.floor((Date.parse(timer.dataset.deadline)-Date.now())/1000));
    timer.textContent = seconds ? Math.floor(seconds/86400)+'d '+Math.floor(seconds%86400/3600)+'h '+Math.floor(seconds%3600/60)+'m '+seconds%60+'s remaining' : 'Deadline passed';
  }
  countdown(); setInterval(countdown,1000);
  window.addEventListener('beforeunload', event => {if(dirty){event.preventDefault(); event.returnValue='';}});
  if(form) form.addEventListener('submit', () => {dirty=false;});
})();
