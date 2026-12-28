'use strict';
// The pages are recognized here only to show what was chosen; the server decides.
const importForm = document.querySelector('#source-import');
if (importForm) {
  const input = document.querySelector('#import-pages'), zone = document.querySelector('#html-drop-zone');
  const status = document.querySelector('#html-file-status'), summary = document.querySelector('#html-file-summary');
  const clear = document.querySelector('#clear-html'), submit = importForm.querySelector('.session-submit');
  const kinds = Array.from(importForm.querySelectorAll('tr[data-page]'), row => ({...row.dataset, cell: row.querySelector('[data-chosen]')}));
  let run = 0;
  const read = async file => {
    let text = '';
    try { text = await file.text(); } catch { return null; }
    const found = kinds.filter(kind => new RegExp('\\sid\\s*=\\s*["\']?' + kind.page + '["\'\\s>]', 'i').test(text));
    if (found.length !== 1) return null;
    const page = new DOMParser().parseFromString(text, 'text/html');
    const link = page.querySelector('link[rel="canonical"]')?.getAttribute('href') || '';
    const place = link.match(new RegExp('^https?://(?:www\\.)?(.+)/(' + found[0].section + '(?:-[^/]+)?)' + (found[0].index ? '/' + found[0].index : '') + '/?(?:index\\.html)?$', 'i'));
    if (!place) return null;
    const title = (page.title || '').replace(/\s+/g, ' ').trim();
    const name = title.replace(/\s+(?:Discography|Catalog)(?:\s*[:-].*)?$/, '');
    return {file: file.name, kind: found[0], owner: place[1], section: place[2], name,
            label: place[2].includes('-'), part: title.match(/: (.+?)(?: - (?:session|album|single) index)?$/)?.[1] || ''};
  };
  const show = async () => {
    const current = ++run, files = Array.from(input.files);
    clear.hidden = !files.length; submit.disabled = files.length > 0;
    const pages = [], unknown = [];
    for (const file of files) {
      const page = await read(file);
      if (current !== run) return;
      if (page) pages.push(page); else unknown.push(file.name);
    }
    const names = kind => pages.filter(page => page.kind === kind).map(page => page.file);
    for (const kind of kinds) kind.cell.textContent = names(kind).join(' / ') || (files.length ? kind.cell.dataset.chosen : '—');
    const owners = new Map(pages.map(page => [page.owner, page.name]));
    const label = pages.some(page => page.label), sections = new Set(pages.map(page => page.section));
    const repeated = kinds.map(names).filter(list => list.length > 1).flat();
    const problems = [];
    if (files.reduce((size, file) => size + file.size, 0) >= 32 * 1024 * 1024) problems.push(status.dataset.large);
    if (owners.size > 1) problems.push(status.dataset.mixed.replace('{names}', [...owners.values()].join(' / ')));
    else if (label && sections.size > 1) problems.push(status.dataset.pairs);
    else if (repeated.length) problems.push(status.dataset.repeated + repeated.join(' / '));
    if (unknown.length) problems.push(status.dataset.unknown + unknown.join(' / '));
    status.textContent = problems.join(' ');
    const chosen = kinds.filter(kind => names(kind).length).length;
    summary.textContent = owners.size !== 1 || label && sections.size > 1 ? '' :
      summary.dataset[label ? 'label' : 'artist'].replace('{name}', pages[0].name + (label && pages[0].part ? ' ' + pages[0].part : '')).replace('{count}', chosen);
    submit.disabled = problems.length > 0;
  };
  input.addEventListener('change', show); window.addEventListener('pageshow', show);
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
      const added = Array.from(event.dataTransfer?.files || []);
      if (!added.length) return;
      // Files dropped one after another add up; the same name replaces the earlier file.
      const transfer = new DataTransfer(), names = new Set(added.map(file => file.name));
      for (const file of [...Array.from(input.files).filter(file => !names.has(file.name)), ...added]) transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles:true}));
    });
  }
}

// Details open the same way in every source list.
const detailFor = row => document.getElementById(row.querySelector('.source-detail-toggle').getAttribute('aria-controls'));
for (const button of document.querySelectorAll('.source-detail-toggle')) {
  const row = button.closest('tr');
  button.addEventListener('click', () => {
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    button.textContent = open ? uiMessages['management.label_details'] : uiMessages['management.details'];
    detailFor(row).hidden = !open || row.hidden;
  });
}
const rows = document.querySelector('#source-rows');
if (rows) {
  const filter = document.querySelector('#source-filter'), kinds = document.querySelector('#kind-filter'), sort = document.querySelector('#source-sort');
  const state = document.querySelector("#state-filter");
  const original = Array.from(rows.querySelectorAll('tr[data-name]'));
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
    filename.textContent = Array.from(f.elements.pages?.files || [], file => file.name).join(' / ');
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
