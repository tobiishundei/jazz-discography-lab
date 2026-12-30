"use strict";
const uiMessages = JSON.parse(document.body.dataset.uiMessages || "{}");
const root = document.documentElement;
try {
    const saved = localStorage.getItem("jdl.theme");
    if (saved === "light" || saved === "dark") root.dataset.theme = saved;
} catch (_) { /* Storage may be disabled. */ }
document.getElementById("theme").addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("jdl.theme", root.dataset.theme); } catch (_) { /* Session-only preference. */ }
});

// The further menu entries stay as the user left them; a page among them always shows them.
(() => {
    const more = document.getElementById("nav-more");
    try { if (localStorage.getItem("jdl.menu.more") === "open") more.open = true; } catch (_) { /* Storage may be disabled. */ }
    more.querySelector("summary").addEventListener("click", () => {
        try { localStorage.setItem("jdl.menu.more", more.open ? "closed" : "open"); } catch (_) { /* This page only. */ }
    });
})();

(() => {
    const tools = document.querySelector(".display-tools");
    if (!tools) return;
    const prefix = "jdl.display.v1.";
    const memory = new Map();
    const warning = tools.querySelector("[data-storage-warning]");
    const key = (kind, id) => prefix + kind + "." + id;
    function read(kind, id) {
        const k = key(kind, id);
        let value = memory.get(k);
        if (value === undefined) {
            try { value = localStorage.getItem(k); } catch (_) { warning.hidden = false; }
        }
        return ["normal", "subdued", "hidden"].includes(value) ? value : "normal";
    }
    const controls = [...document.querySelectorAll("[data-pref-kind]")];
    const records = [...document.querySelectorAll("[data-record][data-source]")];
    const show = tools.querySelector("[data-show-hidden]");
    function refresh() {
        controls.forEach(c => { c.value = read(c.dataset.prefKind, c.dataset.prefId); });
        let hidden = 0;
        records.forEach(r => {
            const states = [read("source", r.dataset.source), read("record", r.dataset.record)];
            const hide = states.includes("hidden");
            if (hide) hidden++;
            r.hidden = hide && !show.checked;
            r.classList.toggle("subdued", hide || states.includes("subdued"));
        });
        tools.querySelector("[data-display-count]").textContent = uiMessages['management.display_count'].replace('{total}', records.length).replace('{hidden}', hidden).replace('{shown}', show.checked ? records.length : records.length-hidden);
    }
    controls.forEach(c => c.addEventListener("change", () => {
        const k = key(c.dataset.prefKind, c.dataset.prefId);
        memory.set(k, c.value);
        try { localStorage.setItem(k, c.value); } catch (_) { warning.hidden = false; }
        refresh();
    }));
    show.addEventListener("change", refresh);
    tools.querySelector("[data-reset-display]").addEventListener("click", () => {
        if (!window.confirm(uiMessages['management.reset_display_preferences_for_all_sources_and_records'])) return;
        memory.clear();
        try {
            for (const k of Object.keys(localStorage)) if (k.startsWith(prefix)) localStorage.removeItem(k);
        } catch (_) { warning.hidden = false; }
        controls.forEach(c => memory.set(key(c.dataset.prefKind, c.dataset.prefId), "normal"));
        show.checked = false;
        refresh();
    });
    window.addEventListener("storage", e => { if (e.key === null || e.key.startsWith(prefix)) { memory.clear(); refresh(); } });
    refresh();
})();

// Order and page size of a list take effect as soon as they are chosen.
for (const select of document.querySelectorAll('.list-order select[form]')) {
    select.addEventListener('change', () => select.form.requestSubmit());
}

for (const picker of document.querySelectorAll('.source-picker')) {
    const boxes = [...picker.querySelectorAll('input[name="source"]')];
    const summary = picker.closest('form').querySelector('[data-selected-sources]');
    function updateSources() {
        const selected = boxes.filter(b => b.checked);
        summary.textContent = selected.length === 0 ? summary.dataset.all : selected.length === 1 ? summary.dataset.one.replace('__NAME__', () => selected[0].parentElement.querySelector('[data-source-name]').textContent.trim()) : summary.dataset.many.replace('__COUNT__', selected.length.toLocaleString('en-US'));
    }
    boxes.forEach(b => b.addEventListener('change', updateSources));
    picker.querySelector('[data-clear-sources]').addEventListener('click', () => { boxes.forEach(b => { b.checked = false; }); updateSources(); });
    updateSources();
}

// Switch only on safe GET pages; preserve URL and unsent form data.
(() => {
    const button = document.getElementById("language");
    if (!button || button.disabled) return;
    const forms = [...document.querySelectorAll("main form")];
    let dirty = false;
    for (const form of forms) {
        form.addEventListener("input", () => { dirty = true; });
        form.addEventListener("change", () => { dirty = true; });
    }
    button.addEventListener("click", () => {
        if (dirty || document.querySelector("form[aria-busy=true], form[data-operation-pending=true]") || [...document.querySelectorAll('input[type=file]')].some(el => el.files.length)) {
            window.alert(button.dataset.dirty);
            return;
        }
        const lang = button.dataset.language;
        if (lang !== "ja" && lang !== "en") return;
        document.cookie = `jdl_language=${lang}; Path=/; Max-Age=31536000; SameSite=Strict`;
        window.location.reload();
    });
})();


// Text a person wrote is not lost by leaving the page without a question.
for (const form of document.querySelectorAll('form[data-keep-text]')) {
    let unsaved = form.dataset.keepText === 'unsaved';
    form.addEventListener('input', () => { unsaved = true; });
    form.addEventListener('submit', event => { if (!event.defaultPrevented) unsaved = false; });
    window.addEventListener('beforeunload', event => { if (unsaved) event.preventDefault(); });
}

// Every candidate is taken only when asked for; each choice can still be changed.
for (const form of document.querySelectorAll('[data-note-compare]')) {
    const button = form.querySelector('[data-choose-candidates]');
    const candidates = [...form.querySelectorAll('select[data-candidate]')];
    button.hidden = !candidates.length;
    button.addEventListener('click', () => candidates.forEach(select => { select.value = select.dataset.candidate; }));
}

// Localized presentation of native file controls; the real input remains operable.
for (const wrapper of document.querySelectorAll('.localized-file')) {
    const input = wrapper.querySelector('input[type=file]');
    const display = wrapper.querySelector('.localized-file-display');
    const name = display.querySelector('[data-file-name]');
    const refresh = () => { name.textContent = Array.from(input.files, file => file.name).join(' / ') || uiMessages['management.no_file']; };
    input.addEventListener('change', refresh);
    window.addEventListener('pageshow', refresh);
    refresh(); display.hidden = false; wrapper.classList.add('enhanced');
}

// Keep native constraint validation and server checks; replace only its presentation.
(() => {
    const messages = uiMessages;
    const text = key => messages['management.validation_' + key];
    const errors = new WeakMap();
    let serial = 0, firstInvalid = null;
    function exact(input) {
        if (input.hasAttribute('data-exact-name')) {
            input.setCustomValidity(input.value && input.value !== input.dataset.exactName ? text('mismatch') : '');
        }
    }
    function message(el) {
        const v = el.validity;
        if (v.customError && el.hasAttribute('data-exact-name')) return text('mismatch');
        if (v.typeMismatch && el.type === 'url') return text('url');
        if (v.patternMismatch) return text('key');
        if (v.valueMissing) {
            if (el.type === 'file') return text('file');
            if (el.type === 'checkbox') return text('confirm');
            if (['display_name','session_name','album_name'].includes(el.name)) return text('name');
            if (el.name === 'subject' || el.name === 'display_subject_name') {
                const kind = el.form.elements.subject_type || el.form.elements.display_subject_type;
                return text(kind?.value === 'label' ? 'label' : kind?.value === 'artist' ? 'artist' : 'subject');
            }
            if (el.type === 'url') return text('url');
            if (el.name === 'typed_name') return text('typed');
            return text('required');
        }
        return text('invalid');
    }
    function clear(el) {
        const error = errors.get(el);
        if (!error) return;
        error.hidden = true; el.removeAttribute('aria-invalid');
    }
    function show(el) {
        let error = errors.get(el);
        if (!error) {
            error = document.createElement('span');
            error.className = 'field-validation'; error.id = 'jdl-validation-' + (++serial);
            error.setAttribute('aria-live','polite');
            (el.closest('.localized-file') || el).insertAdjacentElement('afterend',error);
            el.setAttribute('aria-describedby', [el.getAttribute('aria-describedby'),error.id].filter(Boolean).join(' '));
            errors.set(el,error);
        }
        error.textContent = message(el); error.hidden = false; el.setAttribute('aria-invalid','true');
    }
    document.addEventListener('invalid', event => {
        const el = event.target;
        if (!el.form || !el.validity) return;
        event.preventDefault(); show(el);
        if (!firstInvalid) {
            firstInvalid = el;
            queueMicrotask(() => {
                const target = firstInvalid; firstInvalid = null;
                for (let parent = target.parentElement; parent; parent = parent.parentElement) {
                    if (parent.tagName === 'DETAILS') parent.open = true;
                }
                target.focus();
            });
        }
    }, true);
    function changed(event) {
        const el = event.target;
        if (!el.validity) return;
        exact(el);
        if (errors.has(el)) { if (el.validity.valid) clear(el); else show(el); }
        if (el.form) queueMicrotask(() => {
            for (const field of el.form.elements) if (errors.has(field) && (!field.willValidate || field.validity.valid)) clear(field);
        });
    }
    document.addEventListener('input', changed);
    document.addEventListener('change', changed);
    window.addEventListener('pageshow', () => {
        for (const el of document.querySelectorAll('[data-exact-name]')) exact(el);
    });
})();

// A link to a folded section opens it.
(() => {
    const openTarget = () => {
        const target = location.hash && document.getElementById(location.hash.slice(1));
        if (target && target.tagName === 'DETAILS') { target.open = true; target.scrollIntoView(); }
    };
    window.addEventListener('hashchange', openTarget);
    document.addEventListener('click', event => {
        const link = event.target.closest('a[href="#register-source"], a[href="#add-source"]');
        if (link && location.hash === link.getAttribute('href')) openTarget();
    });
    openTarget();
})();

// The example in the locator field follows the selected media type.
for (const kind of document.querySelectorAll('main select[name=kind]')) {
    const locator = kind.form?.elements.namedItem('locator');
    if (!locator) continue;
    const refresh = () => { locator.placeholder = kind.selectedOptions[0]?.dataset.example || ''; };
    kind.addEventListener('change', refresh);
    window.addEventListener('pageshow', refresh);
}

// Fill in the track that Spotify plays now. Nothing is registered until the form is sent.
for (const box of document.querySelectorAll('.media-playing')) {
    const form = box.closest('form'), button = box.querySelector('button'), status = box.querySelector('[role=status]');
    const kind = form?.elements.namedItem('kind'), locator = form?.elements.namedItem('locator');
    if (!kind || !locator || typeof fetch !== 'function') continue;
    const show = (...lines) => status.replaceChildren(...lines.filter(Boolean).map(([text, name]) => {
        const line = document.createElement('p');
        line.textContent = text;
        line.className = name;
        return line;
    }));
    box.hidden = false;
    button.addEventListener('click', async () => {
        button.disabled = true;
        show();
        try {
            const body = new URLSearchParams({csrf: box.dataset.csrf, title: box.dataset.title});
            const response = await fetch(box.dataset.url, {method: 'POST', body, credentials: 'same-origin', cache: 'no-store'});
            if (!response.ok) throw new Error('refused');
            const track = await response.json();
            if (!track.uri) return show([track.message, 'warning']);
            const current = locator.value.trim();
            if (current && current !== track.uri && !window.confirm(track.replace)) return show([track.kept, 'muted']);
            kind.value = 'spotify_uri';
            kind.dispatchEvent(new Event('change', {bubbles: true}));
            locator.value = track.uri;
            locator.dispatchEvent(new Event('input', {bubbles: true}));
            show([track.message, 'media-playing-track'], track.differs && [track.differs, 'warning'], [track.note, 'muted']);
        } catch { show([box.dataset.failed, 'warning']); }
        finally { button.disabled = false; }
    });
}

// Choosing every album on the page needs scripting; single choices do not.
for (const form of document.querySelectorAll('[data-album-export]')) {
    const all = form.querySelector('[data-choose-all]');
    const boxes = [...form.querySelectorAll('input[name="album"]')];
    const refresh = () => {
        const count = boxes.filter(b => b.checked).length;
        all.checked = count === boxes.length;
        all.indeterminate = count > 0 && count < boxes.length;
    };
    all.hidden = false;
    all.addEventListener('change', () => { boxes.forEach(b => { b.checked = all.checked; }); refresh(); });
    boxes.forEach(b => b.addEventListener('change', refresh));
    refresh();
}

// Drag table rows by their handle; move(row, target, after) changes the order.
function dragRows(body, move) {
    let dragged = null;
    const unmark = () => [...body.rows].forEach(row => row.classList.remove('arrange-before', 'arrange-after'));
    const below = (event, row) => {
        const box = row.getBoundingClientRect();
        return event.clientY > box.top + box.height / 2;
    };
    body.addEventListener('dragstart', event => {
        if (!event.target.matches?.('.arrange-handle')) return;
        dragged = event.target.closest('tr');
        dragged.classList.add('arrange-dragged');
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', '');
        event.dataTransfer.setDragImage(dragged, 0, 0);
    });
    body.addEventListener('dragover', event => {
        const row = event.target.closest('tr');
        if (!dragged || !row) return;
        event.preventDefault();
        unmark();
        if (row !== dragged) row.classList.add(below(event, row) ? 'arrange-after' : 'arrange-before');
    });
    body.addEventListener('drop', event => {
        const row = event.target.closest('tr');
        if (!dragged || !row) return;
        event.preventDefault();
        if (row !== dragged) move(dragged, row, below(event, row));
    });
    body.addEventListener('dragend', () => {
        dragged?.classList.remove('arrange-dragged');
        dragged = null;
        unmark();
    });
}

// Reorder the tracks of an edition and show the numbers they will get. The server numbers them again on saving.
for (const form of document.querySelectorAll('form[data-arrange]')) {
    const body = form.querySelector('tbody');
    const rows = () => [...body.rows];
    const start = row => row.querySelector('[data-start]');
    const label = row => start(row).value.normalize('NFKC').trim().toUpperCase();
    // A side is a run of rows; its letter always stays on whichever row comes first.
    const read = () => {
        const sides = [];
        for (const row of rows()) {
            if (!sides.length || label(row)) sides.push({start: start(row).value, rows: []});
            sides.at(-1).rows.push(row);
        }
        return sides;
    };
    const refresh = () => {
        let disc = '', last = 0;
        const all = rows();
        all.forEach((row, index) => {
            const next = label(row), number = row.querySelector('[data-number]');
            const first = Boolean(next) && next !== disc;
            if (first) { disc = next; last = 0; }
            row.classList.toggle('arrange-first', first);
            const removed = Boolean(row.querySelector('[data-delete]')?.checked);
            if (!removed) last = Number(number.value) || last + 1;
            row.querySelector('.arrange-place').textContent = removed ? '—' : `${disc || '—'}-${last}`;
            row.querySelector('[data-move=up]').disabled = index === 0;
            row.querySelector('[data-move=down]').disabled = index === all.length - 1;
        });
    };
    const write = sides => {
        for (const side of sides) side.rows.forEach((row, index) => {
            start(row).value = index ? '' : side.start;
            body.append(row);
        });
        refresh();
        form.dispatchEvent(new Event('change', {bubbles: true}));
    };
    const step = (row, up) => {
        const sides = read(), at = sides.findIndex(side => side.rows.includes(row));
        const list = sides[at].rows, index = list.indexOf(row), target = index + (up ? -1 : 1);
        if (target >= 0 && target < list.length) [list[index], list[target]] = [list[target], list[index]];
        else {
            const other = sides[at + (up ? -1 : 1)];
            if (!other) return;
            list.splice(index, 1);
            if (up) other.rows.push(row); else other.rows.unshift(row);
        }
        write(sides);
    };
    const drop = (row, target, after) => {
        const sides = read();
        for (const side of sides) if (side.rows.includes(row)) side.rows.splice(side.rows.indexOf(row), 1);
        const list = sides.find(side => side.rows.includes(target)).rows;
        list.splice(list.indexOf(target) + (after ? 1 : 0), 0, row);
        write(sides);
    };
    body.addEventListener('click', event => {
        const button = event.target.closest('[data-move]');
        if (!button) return;
        const row = button.closest('tr');
        step(row, button.dataset.move === 'up');
        (button.disabled ? row.querySelector('[data-move]:not(:disabled)') : button)?.focus();
    });
    dragRows(body, drop);
    for (const cell of form.querySelectorAll('[data-arrange-move], [data-arrange-place]')) cell.hidden = false;
    form.addEventListener('input', refresh);
    form.addEventListener('change', refresh);
    window.addEventListener('pageshow', refresh);
    refresh();
}

// Place the tracks beside the fixed Spotify positions. The number fields stay the submitted values.
for (const form of document.querySelectorAll('form[data-place-tracks]')) {
    const body = form.querySelector('tbody');
    const uris = form.elements.urls.value.split(' ');
    const make = name => form.querySelector(`template[data-${name}]`).content.firstElementChild.cloneNode(true);
    const number = row => row.querySelector('input[type=number]');
    const divider = make('divider');
    const places = [], rest = [];
    const write = () => {
        while (places.length < uris.length) places.push(make('blank'));
        body.replaceChildren(...places, divider, ...rest);
        [...places, ...rest].forEach((row, index, all) => {
            const place = row.querySelector('.arrange-place'), uri = uris[index];
            if (number(row)) number(row).value = uri ? index + 1 : '';
            place.replaceChildren(uri ? `${index + 1} ` : '—');
            if (uri) {
                const link = document.createElement('a'), id = uri.split(':').pop();
                link.href = 'https://open.spotify.com/track/' + id;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                link.textContent = `…/${id.slice(0, 6)}…`;
                place.append(link);
            }
            row.querySelector('[data-move=up]').disabled = index === 0;
            row.querySelector('[data-move=down]').disabled = index === all.length - 1 && !uri;
        });
        for (const element of form.querySelectorAll('[data-place-plain]')) element.hidden = true;
        for (const element of form.querySelectorAll('[data-place-moved]')) element.hidden = false;
    };
    const take = row => {
        const list = places.includes(row) ? places : rest;
        list.splice(list.indexOf(row), 1);
    };
    const put = (row, list, index) => {
        list.splice(index, 0, row);
        // One track too many: the last other one leaves the positions.
        if (places.length > uris.length) rest.unshift(...places.splice(places.at(-1) === row ? -2 : -1, 1));
        rest.splice(0, rest.length, ...rest.filter(number));
        write();
        form.dispatchEvent(new Event('change', {bubbles: true}));
    };
    const step = (row, up) => {
        const inPlaces = places.includes(row), list = inPlaces ? places : rest, index = list.indexOf(row);
        const last = index === list.length - 1;
        take(row);
        if (up && !inPlaces && index === 0) put(row, places, places.length);
        else if (!up && inPlaces && last) put(row, rest, 0);
        else put(row, list, index + (up ? -1 : 1));
    };
    const waiting = [];
    for (const row of [...body.rows]) {
        const at = Number(number(row).value);
        if (Number.isInteger(at) && at >= 1 && at <= uris.length && !places[at - 1]) places[at - 1] = row;
        else if ('provisional' in form.dataset && !('hasSpotify' in row.dataset)) waiting.push(row);
        else rest.push(row);
    }
    for (let index = 0; index < uris.length; index++) places[index] ||= waiting.shift() || make('blank');
    rest.unshift(...waiting);
    body.addEventListener('click', event => {
        const button = event.target.closest('[data-move]');
        if (!button) return;
        const row = button.closest('tr');
        step(row, button.dataset.move === 'up');
        (button.disabled ? row.querySelector('[data-move]:not(:disabled)') : button)?.focus();
    });
    dragRows(body, (row, target, after) => {
        take(row);
        if (target === divider) return after ? put(row, rest, 0) : put(row, places, places.length);
        const list = places.includes(target) ? places : rest;
        put(row, list, list.indexOf(target) + (after ? 1 : 0));
    });
    write();
}
