'use strict';
const form = document.querySelector('#source-import');
if (form) {
  const mode = () => form.querySelector('[name=mode]:checked').value;
  const choice = document.querySelector('#source-choice');
  const fields = document.querySelector('#new-fields');
  const sync = () => {
    const updating = mode() === 'update';
    fields.hidden = updating;
    fields.querySelectorAll('input,select,button').forEach(el => el.disabled = updating);
    document.querySelector('#update-fields').hidden = !updating;
    choice.disabled = !updating; choice.required = updating;
    document.querySelector('#new-source').disabled = updating;
  };
  form.querySelectorAll('[name=mode]').forEach(el => el.addEventListener('change', sync)); sync();
  const kind = form.elements.subject_type;
  const syncKind = () => {
    const artist = kind.value === 'artist';
    document.querySelector('#subject-label').textContent = artist ? uiMessages['management.artist_name'] : uiMessages['management.label_name'];
    form.elements.subject_name.placeholder = artist ? uiMessages['management.e_g_art_blakey'] : uiMessages['management.e_g_blue_note_records'];
    form.elements.name.placeholder = artist ? uiMessages['management.e_g_art_blakey_discography'] : uiMessages['management.e_g_blue_note_records_discography_1959_1960'];
    form.elements.document_key.placeholder = artist ? 'art-blakey-discography' : 'blue-note-1959-1960';
    form.elements.subject_key.placeholder = artist ? 'art-blakey' : 'blue-note-records';
  }; kind.addEventListener('change', syncKind); syncKind();
  let title = '';
  const hint = document.querySelector('#html-hint'), use = document.querySelector('#use-title');
  const input = form.elements.html, zone = document.querySelector('#html-drop-zone');
  const status = document.querySelector('#html-file-status'), clear = document.querySelector('#clear-html');
  const fileError = files => {
    if (files.length !== 1) return 'management.single_html_required';
    if (!/\.html?$/i.test(files[0].name) || /[\\/\x00-\x1f]/.test(files[0].name) || files[0].name.length > 255)
      return 'management.invalid_html_filename';
    if (files[0].size >= 32 * 1024 * 1024) return 'management.html_file_too_large';
    return null;
  };
  const refreshFile = async () => {
    const file = input.files[0]; title = ''; hint.textContent = ''; use.hidden = true;
    clear.hidden = !file;
    if (!file) { status.textContent = ''; return; }
    status.textContent = ''; // The localized file input already displays the name.
    try {
      const raw = await file.slice(0, 65536).text();
      if (input.files[0] !== file) return;
      const match = raw.match(/<title\b[^>]*>([^<]{1,300})<\/title\s*>/i);
      if (match) { title = match[1].trim(); hint.textContent = uiMessages['management.title_hint'] + title; use.hidden = !title; }
    } catch { if (input.files[0] === file) hint.textContent = uiMessages['management.could_not_read_a_title_candidate_enter_the_name_manually']; }
  };
  input.addEventListener('change', () => {
    if (input.files.length) {
      const error = fileError(input.files);
      if (error) {
        input.value = '';
        input.dispatchEvent(new Event('change', {bubbles:true}));
        status.textContent = uiMessages[error];
        return;
      }
    }
    refreshFile();
  });
  clear.addEventListener('click', () => { input.value = ''; input.dispatchEvent(new Event('change', {bubbles:true})); input.focus(); });
  if (typeof DataTransfer === 'function') {
    document.querySelector('#html-drop-hint').hidden = false;
    zone.addEventListener('dragover', event => {
      if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return;
      event.preventDefault(); event.dataTransfer.dropEffect = 'copy'; zone.classList.add('drag-over');
    });
    zone.addEventListener('dragleave', event => { if (!zone.contains(event.relatedTarget)) zone.classList.remove('drag-over'); });
    zone.addEventListener('drop', event => {
      event.preventDefault(); zone.classList.remove('drag-over');
      const files = event.dataTransfer?.files;
      if (!files) return;
      const directory = Array.from(event.dataTransfer.items || []).some(item => item.webkitGetAsEntry?.()?.isDirectory);
      const error = directory ? 'management.single_html_required' : fileError(files);
      if (error) { status.textContent = uiMessages[error]; return; }
      try {
        const transfer = new DataTransfer(); transfer.items.add(files[0]); input.files = transfer.files;
      } catch { status.textContent = uiMessages['management.html_drop_unavailable']; return; }
      input.dispatchEvent(new Event('change', {bubbles:true}));
    });
  }
  window.addEventListener('pageshow', refreshFile);
  use.addEventListener('click', () => { if (title) form.elements.name.value = title; });
  document.querySelectorAll('[data-update]').forEach(button => button.addEventListener('click', () => {
    form.querySelector('[name=mode][value=update]').checked = true; sync(); choice.value = button.dataset.update; form.scrollIntoView(); choice.focus();
  }));
  const rows = document.querySelector('#source-rows'), filter = document.querySelector('#source-filter'), kinds = document.querySelector('#kind-filter'), sort = document.querySelector('#source-sort');
  const state = document.querySelector("#state-filter");
  const original = Array.from(rows.querySelectorAll('tr[data-name]'));
  const detailFor = row => document.getElementById(row.querySelector('.source-detail-toggle').getAttribute('aria-controls'));
  original.forEach(row => {
    const button = row.querySelector('.source-detail-toggle');
    button.addEventListener('click', () => {
      const open = button.getAttribute('aria-expanded') !== 'true';
      button.setAttribute('aria-expanded', String(open));
      button.textContent = open ? uiMessages['management.label_details'] : uiMessages['management.details'];
      detailFor(row).hidden = !open || row.hidden;
    });
  });
  const refresh = () => { const q = filter.value.trim().toLowerCase(); let n = 0; const ordered = sort.value === 'desc' ? [...original].reverse() : original; ordered.forEach(row => { row.hidden = !row.dataset.name.toLowerCase().includes(q) || (!!kinds.value && row.dataset.kind !== kinds.value) || (!!state.value && row.dataset.enabled !== state.value); if (!row.hidden) n++; rows.append(row, detailFor(row)); detailFor(row).hidden = row.hidden || row.querySelector('.source-detail-toggle').getAttribute('aria-expanded') !== 'true'; }); document.querySelector('#source-count').textContent = uiMessages['management.filtered'].replace('{shown}', n.toLocaleString('en-US')).replace('{total}', original.length.toLocaleString('en-US')); const empty = document.querySelector('#source-empty'); if (empty) { empty.hidden = n !== 0; empty.textContent = uiMessages[original.length ? 'management.no_matching_sources' : 'management.no_registered_sources']; } };
  [filter,kinds,sort,state].forEach(el => el.addEventListener(el === filter ? 'input' : 'change', refresh)); refresh();
  document.querySelector('#source-reset').addEventListener('click', () => { filter.value = kinds.value = state.value = ''; sort.value = 'asc'; refresh(); filter.focus(); });
}
document.querySelectorAll('form[data-busy]').forEach(f => {
  let pending = false, timer, pollTimer, run = 0, controls = [], navigating = false;
  const busy = f.querySelector('.management-busy'), button = f.querySelector('button:not([type]),button[type=submit]');
  const list = busy.querySelector('[data-progress-stages]');
  const feedback = busy.querySelector('[data-progress-status]');
  const recovery = busy.querySelector('[data-progress-recovery]');
  const wait = busy.querySelector('[data-busy-wait]');
  const spinner = busy.querySelector('.management-spinner');
  const heading = busy.querySelector('[data-busy-text]');
  const filename = busy.querySelector('[data-busy-file]');
  const elapsed = busy.querySelector('[data-busy-elapsed]');
  const seconds = busy.querySelector('[data-busy-seconds]');
  const tr = key => uiMessages['management.progress_' + key];
  const announce = text => { feedback.hidden = !text; if (feedback.textContent !== text) feedback.textContent = text; };
  const reset = () => {
    ++run; pending = false; navigating = false; clearInterval(timer); clearTimeout(pollTimer);
    for (const [el, disabled] of controls) el.disabled = disabled;
    controls = []; button.disabled = false; busy.hidden = true; f.removeAttribute('aria-busy'); f.removeAttribute('data-operation-pending'); button.removeAttribute('aria-busy');
    list.replaceChildren(); list.hidden = true; recovery.hidden = true; wait.hidden = false; spinner.hidden = false; announce('');
    heading.textContent = ''; filename.textContent = ''; filename.hidden = false; elapsed.hidden = false; seconds.textContent = '0';
  };
  f.addEventListener('submit', event => {
    if (pending) { event.preventDefault(); return; }
    const enhanced = !!f.dataset.progress && typeof fetch === 'function' &&
      typeof FormData === 'function' && typeof AbortController === 'function' && !!globalThis.crypto?.getRandomValues;
    // Snapshot the submitted form before disabling controls. Use a fresh ID
    // only for an explicit user submission, never to retry a failed request.
    let body, key;
    if (enhanced) {
      body = new FormData(f);
      key = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2,'0')).join('');
      event.preventDefault();
      controls = [...f.querySelectorAll('input,select,textarea,button')].map(el => [el, el.disabled]);
      for (const [el] of controls) el.disabled = true;
    }
    pending = true; button.disabled = true; f.dataset.operationPending = 'true';
    if (enhanced) button.setAttribute('aria-busy','true'); else f.setAttribute('aria-busy','true');
    busy.hidden = false;
    spinner.hidden = false; wait.hidden = false; recovery.hidden = true; announce('');
    filename.hidden = false;
    heading.textContent = enhanced ? tr('submitting') : f.dataset.busy;
    filename.textContent = f.dataset.filename || f.elements.html?.files[0]?.name || '';
    elapsed.hidden = enhanced;
    const start = performance.now(), tick = () => seconds.textContent = Math.floor((performance.now()-start)/1000);
    tick(); timer = setInterval(tick, 1000);
    if (!enhanced) return;
    const generation = ++run, current = () => pending && run === generation && !navigating;
    const endpoint = '/sources/progress/' + key;
    let responseLost = false, seen = false, errors = 0, last = '', unavailableSince = null;
    const render = state => {
      const title = state.state === 'running' ? f.dataset.busy : tr('result_pending');
      if (heading.textContent !== title) heading.textContent = title;
      elapsed.hidden = false;
      const signature = JSON.stringify(state.stages);
      if (signature === last) return;
      last = signature; list.hidden = false; list.replaceChildren();
      for (const [stage, status] of Object.entries(state.stages)) {
        const label = tr(stage.toLowerCase().replace('-','_')), value = tr(status);
        if (!label || !value) continue;
        const li = document.createElement('li'), name = document.createElement('span'), badge = document.createElement('span');
        li.dataset.state = status; name.textContent = label; badge.textContent = value; li.append(name,badge); list.append(li);
      }
      const active = Object.entries(state.stages).find(([,s]) => s === 'running' || s === 'failed' || s === 'unknown');
      if (active) announce(tr(active[0].toLowerCase().replace('-','_')) + ': ' + tr(active[1]));
    };
    const stopUnknown = () => {
      clearTimeout(pollTimer); clearInterval(timer); spinner.hidden = true; wait.hidden = true;
      announce(tr('check_result')); recovery.hidden = false;
      // Keep the submitted form locked. A new explicit action may be taken
      // after checking Source Management, not by repeating this request.
    };
    const navigate = () => {
      if (!current()) return;
      navigating = true; clearTimeout(pollTimer); clearInterval(timer);
      window.location.assign(endpoint + '/result');
    };
    const poll = async () => {
      if (!current()) return;
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 4000);
      try {
        const r = await fetch(endpoint, {cache:'no-store', credentials:'same-origin', signal:controller.signal, redirect:'error'});
        if (!current()) return;
        if (!r.ok) throw new Error('progress unavailable');
        const state = await r.json();
        if (!current()) return;
        if (state.kind !== f.dataset.progress || !state.stages || !['running','completed','failed','unknown'].includes(state.state)) throw new Error('invalid progress');
        const recovering = errors > 0;
        seen = true; errors = 0; unavailableSince = null; recovery.hidden = true;
        if (recovering) last = '';
        render(state);
        if (state.state !== 'running') {
          if (responseLost && state.result_available) { navigate(); return; }
          if (responseLost) { stopUnknown(); return; }
          announce('');
        }
      } catch (_) {
        if (!current()) return;
        errors++;
        if (unavailableSince === null) unavailableSince = performance.now();
        if (seen || errors >= 2 || responseLost) {
          announce((seen ? tr('last_known') + ': ' : '') + tr('unavailable'));
          recovery.hidden = false;
        }
        // A lost POST response plus an unavailable registry may mean restart
        // or expiry. Stop querying after a bounded period, not the operation.
        if (responseLost && performance.now() - unavailableSince >= 30000) { stopUnknown(); return; }
      } finally { clearTimeout(timeout); }
      if (current()) pollTimer = setTimeout(poll, errors >= 2 ? 5000 : 1000);
    };
    pollTimer = setTimeout(poll, 1000);
    (async () => {
      try {
        const response = await fetch(f.action, {method:'POST',body,credentials:'same-origin',cache:'no-store',redirect:'error',headers:{'X-JDL-Progress-ID':key}});
        if (!current()) return;
        const result = await response.json();
        if (!current()) return;
        if (result.accepted === true && result.result_url === endpoint + '/result') { navigate(); return; }
        if (result.accepted === false && ['busy','invalid','too_large'].includes(result.reason)) {
          reset(); busy.hidden = false; spinner.hidden = true; wait.hidden = true;
          heading.textContent = tr(f.dataset.progress === 'registration' ? 'registration_not_started' : 'analysis_not_started');
          filename.hidden = true; elapsed.hidden = true;
          announce(result.reason === 'too_large' ? uiMessages['management.html_file_too_large'] : tr(result.reason)); return;
        }
        // A duplicate ID does not prove that no original operation ran.
        responseLost = true; announce(tr('unavailable')); recovery.hidden = false;
      } catch (_) {
        if (current()) { responseLost = true; announce(tr('unavailable')); recovery.hidden = false; }
      }
    })();
  });
  window.addEventListener('pageshow', () => {
    if (!pending || navigating || !f.dataset.progress) reset();
  });
});

const copyLibrary = document.querySelector('#copy-library-path');
if (copyLibrary) copyLibrary.addEventListener('click', async () => {
  const path = document.querySelector('#library-html-path');
  const status = document.querySelector('#library-copy-status');
  try { await navigator.clipboard.writeText(path.textContent); status.textContent = uiMessages['management.path_copied']; }
  catch { status.textContent = uiMessages['management.could_not_copy_the_path_copy_the_displayed_path_manually']; }
});

const copyBackup = document.querySelector('#copy-backup-path');
if (copyBackup) copyBackup.addEventListener('click', async () => {
  const status = document.querySelector('#backup-copy-status');
  try { await navigator.clipboard.writeText(document.querySelector('#backup-path').textContent); status.textContent = uiMessages['management.path_copied']; }
  catch { status.textContent = uiMessages['management.copy_the_displayed_path_manually']; }
});

// Folder actions use fixed server endpoints and a shared status per location.
const copyArchive = document.querySelector('#copy-archive-path');
if (copyArchive) copyArchive.addEventListener('click', async () => {
  const status = document.querySelector('#archive-path-status');
  try { await navigator.clipboard.writeText(document.querySelector('#archive-file-path').textContent); status.textContent = uiMessages['management.path_copied']; }
  catch { status.textContent = uiMessages['management.could_not_copy_the_path_copy_the_displayed_path_manually']; }
});
for (const button of document.querySelectorAll('#open-html-folder, #open-archive-folder')) {
  if (typeof fetch !== 'function') continue;
  button.hidden = false;
  button.addEventListener('click', async () => {
    const status = document.getElementById(button.dataset.status);
    button.disabled = true;
    status.textContent = '';
    try {
      const body = new URLSearchParams({csrf: button.dataset.csrf});
      const response = await fetch(button.dataset.url, {method:'POST', body, credentials:'same-origin'});
      const result = await response.json();
      status.textContent = typeof result.message === 'string' ? result.message : uiMessages['management.folder_open_failed'];
    } catch { status.textContent = uiMessages['management.folder_open_failed']; }
    finally { button.disabled = false; }
  });
}
