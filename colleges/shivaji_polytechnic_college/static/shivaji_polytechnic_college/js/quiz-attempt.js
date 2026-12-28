(function () {
  const config = window.quizAttemptConfig || {};
  const attemptId = config.attemptId || 'default';
  const storageKey = `quiz_attempt_${attemptId}_draft_v1`;
  const forms = Array.from(document.querySelectorAll('.answer-form'));
  const statusEl = document.getElementById('connection-status');
  const submitForm = document.getElementById('submit-quiz');
  const panels = Array.from(document.querySelectorAll('.quiz-question'));
  const navButtons = Array.from(document.querySelectorAll('[data-question-target]'));
  const pending = new Map();
  const dirty = new Set();
  const saved = new Set();
  let activeIndex = 0;
  let tabSwitches = 0;
  let debounceTimer;

  // Initialize saved set from server-rendered state
  forms.forEach(form => {
    const seq = Number(form.dataset.sequence);
    const kind = form.dataset.kind;
    if (kind === 'single' || kind === 'true_false') {
      if (form.querySelector('input[type="radio"]:checked')) saved.add(seq);
    } else if (kind === 'multiple') {
      if (form.querySelector('input[type="checkbox"]:checked')) saved.add(seq);
    } else {
      const inp = form.querySelector('[name="answer"]');
      if (inp && inp.value.trim()) saved.add(seq);
    }
  });

  function loadDraft() {
    try {
      return JSON.parse(localStorage.getItem(storageKey) || '{}');
    } catch (e) {
      return {};
    }
  }

  function writeDraft(draft) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(draft));
    } catch (e) {}
  }

  function updateNavCounts() {
    const total = navButtons.length;
    const ans = navButtons.filter(b => b.classList.contains('answered')).length;
    const flg = navButtons.filter(b => b.classList.contains('flagged')).length;
    const aEl = document.getElementById('nav-answered-count');
    const uEl = document.getElementById('nav-unanswered-count');
    const fEl = document.getElementById('nav-flagged-count');
    if (aEl) aEl.textContent = ans;
    if (uEl) uEl.textContent = total - ans;
    if (fEl) fEl.textContent = flg;
  }

  function markNavAnswered(seq, isAnswered) {
    const btn = navButtons.find(b => Number(b.dataset.questionTarget) === Number(seq));
    if (btn) btn.classList.toggle('answered', Boolean(isAnswered));
    const panel = panels.find(p => Number(p.dataset.question) === Number(seq));
    if (panel) {
      const st = panel.querySelector('.q-status-label');
      if (st) {
        st.textContent = isAnswered ? 'Answer saved' : 'Not yet answered';
        st.style.color = isAnswered ? '#15803d' : '#b45309';
      }
    }
    updateNavCounts();
  }

  function readFormValues(form) {
    const kind = form.dataset.kind;
    if (kind === 'multiple') {
      return Array.from(form.querySelectorAll('input[type="checkbox"]:checked')).map(el => el.value);
    }
    if (kind === 'single' || kind === 'true_false') {
      const checked = form.querySelector('input[type="radio"]:checked');
      return checked ? [checked.value] : [];
    }
    const inp = form.querySelector('[name="answer"]');
    return inp ? [inp.value] : [''];
  }

  function applyLocalDraftToForm(form, valList) {
    const kind = form.dataset.kind;
    if (kind === 'single' || kind === 'true_false') {
      const target = valList && valList.length ? String(valList[0]) : '';
      form.querySelectorAll('input[type="radio"]').forEach(r => { r.checked = (r.value === target); });
    } else if (kind === 'multiple') {
      const set = new Set((valList || []).map(String));
      form.querySelectorAll('input[type="checkbox"]').forEach(c => { c.checked = set.has(c.value); });
    } else {
      const inp = form.querySelector('[name="answer"]');
      if (inp) inp.value = (valList && valList.length) ? valList[0] : '';
    }
  }

  function showQuestion(index) {
    if (index < 0 || index >= panels.length) return;
    if (config.questionsPerPage === 0) {
      panels[index].scrollIntoView({ behavior: 'smooth', block: 'start' });
      navButtons.forEach((b, pos) => b.classList.toggle('current', pos === index));
      activeIndex = index;
      return;
    }
    if (config.navigation === 'sequential' && index > activeIndex) {
      for (let pos = 1; pos <= index; pos += 1) {
        if (!saved.has(pos)) return;
      }
    }
    panels.forEach((panel, position) => { panel.hidden = position !== index; });
    activeIndex = index;
    navButtons.forEach((button, position) => {
      button.classList.toggle('current', position === index);
    });
  }

  function setStatus(text, ok) {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.style.color = ok ? '#a7f3d0' : '#fde68a';
  }

  function save(form, extra = {}) {
    const sequence = Number(form.dataset.sequence);
    const label = form.querySelector('.answer-save-status');
    const draft = loadDraft();
    draft.answers = draft.answers || {};
    if (extra.clearResponse) {
      draft.answers[sequence] = { cleared: true, dirty: true };
    } else {
      draft.answers[sequence] = { values: readFormValues(form), dirty: true };
    }
    writeDraft(draft);

    if (pending.has(form)) {
      dirty.add(form);
      return pending.get(form);
    }
    if (!navigator.onLine) {
      setStatus('Offline — Saved locally (will sync when online)', false);
      if (label) label.textContent = 'Saved offline';
      return Promise.resolve(false);
    }
    if (label) label.textContent = 'Saving…';

    const fd = new FormData(form);
    if (extra.clearResponse) fd.append('clear_response', '1');

    const request = fetch(form.action, {
      method: 'POST',
      body: fd,
      credentials: 'same-origin',
      headers: { 'X-Requested-With': 'XMLHttpRequest' }
    }).then(async response => {
      const data = await response.json();
      if (data && data.expired) {
        window.location.reload();
        return false;
      }
      if (!response.ok) throw new Error(data.error || 'Save failed.');
      if (data.is_answered) {
        saved.add(sequence);
      } else {
        saved.delete(sequence);
      }
      markNavAnswered(sequence, data.is_answered);
      const curDraft = loadDraft();
      if (curDraft.answers && curDraft.answers[sequence]) {
        delete curDraft.answers[sequence];
        writeDraft(curDraft);
      }
      if (label) label.textContent = 'Saved';
      setStatus('✓ All changes saved', true);
      return true;
    }).catch(error => {
      if (label) label.textContent = 'Saved locally (retrying…)';
      setStatus('Connection interrupted — Saved locally', false);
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

  function toggleFlag(btn) {
    const seq = Number(btn.dataset.sequence);
    const nextFlag = btn.dataset.flagged !== '1';
    btn.dataset.flagged = nextFlag ? '1' : '0';
    btn.textContent = nextFlag ? '⚑ Flagged' : '⚐ Flag question';
    btn.style.borderColor = nextFlag ? '#7c3aed' : '#cbd5e1';
    btn.style.background = nextFlag ? '#f3e8ff' : '#ffffff';
    btn.style.color = nextFlag ? '#6d28d9' : '#334155';
    const navBtn = navButtons.find(b => Number(b.dataset.questionTarget) === seq);
    if (navBtn) navBtn.classList.toggle('flagged', nextFlag);
    updateNavCounts();

    const form = forms.find(f => Number(f.dataset.sequence) === seq);
    if (!form) return;
    const fd = new FormData();
    fd.append('csrfmiddlewaretoken', form.querySelector('[name="csrfmiddlewaretoken"]').value);
    fd.append('sequence', String(seq));
    fd.append('is_flagged', nextFlag ? '1' : '0');
    fetch(form.action, {
      method: 'POST', body: fd, credentials: 'same-origin',
      headers: { 'X-Requested-With': 'XMLHttpRequest' }
    }).catch(() => {});
  }

  forms.forEach(form => {
    form.addEventListener('change', () => {
      const seq = Number(form.dataset.sequence);
      const vals = readFormValues(form);
      markNavAnswered(seq, vals.some(v => String(v).trim() !== ''));
      save(form);
    });
    form.addEventListener('input', () => {
      const seq = Number(form.dataset.sequence);
      const vals = readFormValues(form);
      markNavAnswered(seq, vals.some(v => String(v).trim() !== ''));
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => save(form), 450);
    });
  });

  document.querySelectorAll('.clear-response-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const seq = Number(btn.dataset.sequence);
      const form = forms.find(f => Number(f.dataset.sequence) === seq);
      if (!form) return;
      applyLocalDraftToForm(form, []);
      saved.delete(seq);
      markNavAnswered(seq, false);
      save(form, { clearResponse: true });
    });
  });

  document.querySelectorAll('.flag-toggle-btn').forEach(btn => {
    btn.addEventListener('click', () => toggleFlag(btn));
  });

  navButtons.forEach((button, index) => button.addEventListener('click', () => showQuestion(index)));
  document.querySelectorAll('[data-question-prev]').forEach(btn => btn.addEventListener('click', () => showQuestion(activeIndex - 1)));
  document.querySelectorAll('[data-question-next]').forEach(btn => btn.addEventListener('click', () => showQuestion(activeIndex + 1)));

  // Support direct jump from Attempt Summary (#q3 -> sequence 3)
  if (window.location.hash && window.location.hash.startsWith('#q')) {
    const targetSeq = Number(window.location.hash.slice(2));
    const targetIdx = panels.findIndex(p => Number(p.dataset.question) === targetSeq);
    if (targetIdx >= 0) showQuestion(targetIdx);
  }

  // Restore any unsynced offline answers on load & flush on reconnect
  function flushOfflineDrafts() {
    const draft = loadDraft();
    if (!draft.answers) return;
    Object.keys(draft.answers).forEach(seqStr => {
      const entry = draft.answers[seqStr];
      const form = forms.find(f => Number(f.dataset.sequence) === Number(seqStr));
      if (!form || !entry) return;
      if (entry.cleared) {
        applyLocalDraftToForm(form, []);
        markNavAnswered(Number(seqStr), false);
        save(form, { clearResponse: true });
      } else {
        applyLocalDraftToForm(form, entry.values || []);
        markNavAnswered(Number(seqStr), (entry.values || []).some(v => String(v).trim() !== ''));
        save(form);
      }
    });
  }
  flushOfflineDrafts();

  window.addEventListener('online', () => {
    setStatus('Connection restored. Syncing answers…', true);
    flushOfflineDrafts();
  });
  window.addEventListener('offline', () => {
    setStatus('Offline — Answers saved locally', false);
  });

  if (submitForm) {
    submitForm.addEventListener('submit', async event => {
      event.preventDefault();
      try { localStorage.removeItem(storageKey); } catch (e) {}
      if (pending.size) await Promise.all(pending.values());
      submitForm.submit();
    });
  }

  if (config.monitoring === 'tab_switch') {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && forms.length) {
        tabSwitches += 1;
        fetch(forms[0].action.replace(/answer\/?$/, 'monitor/'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-CSRFToken': document.querySelector('[name="csrfmiddlewaretoken"]').value }
        }).catch(() => {});
        if (config.tabSwitchLimit && tabSwitches >= config.tabSwitchLimit) {
          setStatus(`⚠ Tab switch warning (${tabSwitches}/${config.tabSwitchLimit})`, false);
        }
      }
    });
  }

  // Server-authoritative deadline countdown (resilient to sleep/disconnect/refresh)
  const clock = document.getElementById('quiz-clock');
  if (clock) {
    const offsetMs = (config.serverNowMs || Date.now()) - Date.now();
    const deadlineMs = config.deadlineMs || (Date.now() + (Number(config.remainingSeconds || 0) * 1000));
    const tick = () => {
      const nowServer = Date.now() + offsetMs;
      const remaining = Math.max(0, Math.floor((deadlineMs - nowServer) / 1000));
      const hrs = Math.floor(remaining / 3600);
      const mins = Math.floor((remaining % 3600) / 60);
      const secs = remaining % 60;
      clock.textContent = hrs > 0
        ? `${hrs}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
        : `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
      if (remaining <= 0) {
        if (submitForm) submitForm.submit();
        return;
      }
      window.setTimeout(tick, 1000);
    };
    tick();
  }
})();
