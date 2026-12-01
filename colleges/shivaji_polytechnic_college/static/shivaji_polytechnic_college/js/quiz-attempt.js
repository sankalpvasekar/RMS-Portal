(function () {
  const config = window.quizAttemptConfig || {};
  const forms = Array.from(document.querySelectorAll('.answer-form'));
  const status = document.getElementById('connection-status');
  const submitForm = document.getElementById('submit-quiz');
  const panels = Array.from(document.querySelectorAll('.quiz-question'));
  const navButtons = Array.from(document.querySelectorAll('[data-question-target]'));
  const pending = new Map();
  const dirty = new Set();
  const saved = new Set();
  let activeIndex = 0;
  let debounceTimer;

  function showQuestion(index) {
    if (index < 0 || index >= panels.length) return;
    if (config.navigation === 'sequential' && index > activeIndex) {
      for (let position = 1; position <= index; position += 1) {
        if (!saved.has(position)) return;
      }
    }
    panels.forEach((panel, position) => { panel.hidden = position !== index; });
    activeIndex = index;
    navButtons.forEach((button, position) => {
      button.classList.toggle('current', position === index);
    });
  }

  function save(form) {
    const sequence = form.querySelector('[name="sequence"]').value;
    const label = form.querySelector('.answer-save-status');
    if (pending.has(form)) {
      dirty.add(form);
      return pending.get(form);
    }
    if (!navigator.onLine) {
      if (status) status.textContent = 'Connection lost. Your answer remains on this page and will retry when online.';
      return Promise.resolve(false);
    }
    if (label) label.textContent = 'Saving…';
    const request = fetch(form.action, {
      method: 'POST',
      body: new FormData(form),
      credentials: 'same-origin',
      headers: { 'X-Requested-With': 'XMLHttpRequest' }
    }).then(async response => {
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || (data.expired ? 'Time expired.' : 'Save failed.'));
      saved.add(Number(sequence));
      if (label) label.textContent = 'Saved';
      if (status) status.textContent = 'All changes saved.';
      return true;
    }).catch(error => {
      if (label) label.textContent = error.message;
      if (status) status.textContent = 'Could not save your answer. Keep this page open and reconnect to retry.';
      return false;
    });
    let tracked;
    tracked = request.finally(async () => {
      if (pending.get(form) === tracked) pending.delete(form);
      if (dirty.has(form)) {
        dirty.delete(form);
        await save(form);
      }
    });
    pending.set(form, tracked);
    return tracked;
  }

  forms.forEach(form => {
    form.addEventListener('change', () => save(form));
    form.addEventListener('input', () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => save(form), 500);
    });
  });
  navButtons.forEach((button, index) => button.addEventListener('click', () => showQuestion(index)));
  document.querySelectorAll('[data-question-prev]').forEach(button => button.addEventListener('click', () => showQuestion(activeIndex - 1)));
  document.querySelectorAll('[data-question-next]').forEach(button => button.addEventListener('click', () => showQuestion(activeIndex + 1)));
  window.addEventListener('online', () => {
    if (status) status.textContent = 'Connection restored. Saving answers…';
    forms.forEach(form => save(form));
  });

  if (submitForm) {
    submitForm.addEventListener('submit', async event => {
      event.preventDefault();
      let allSaved = true;
      do {
        const writes = forms.map(form => save(form));
        const results = writes.length ? await Promise.all(writes) : [];
        if (results.some(result => !result)) allSaved = false;
        if (pending.size) await Promise.all(pending.values());
      } while (pending.size || dirty.size);
      if (!allSaved) {
        if (status) status.textContent = 'Reconnect before submitting so your latest answers can be saved.';
        return;
      }
      submitForm.submit();
    });
  }

  if (config.monitoring === 'tab_switch') {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && forms.length) {
        fetch(forms[0].action.replace(/answer\/?$/, 'monitor/'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-CSRFToken': document.querySelector('[name="csrfmiddlewaretoken"]').value }
        }).then(response => {
          if (!response.ok) throw new Error('Monitoring event could not be saved.');
          if (status) status.textContent = 'Tab visibility change recorded. Continue the quiz.';
        }).catch(() => {
          if (status) status.textContent = 'Tab visibility change could not be recorded. Stay on this page and continue.';
        });
      }
    });
  }

  const clock = document.getElementById('quiz-clock');
  if (clock) {
    let remaining = Number(config.remainingSeconds || clock.dataset.seconds || 0);
    const updateClock = () => {
      const minutes = Math.floor(remaining / 60);
      const seconds = remaining % 60;
      clock.textContent = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
      if (remaining <= 0) {
        if (submitForm) submitForm.requestSubmit();
        return;
      }
      remaining -= 1;
      window.setTimeout(updateClock, 1000);
    };
    updateClock();
  }
})();
