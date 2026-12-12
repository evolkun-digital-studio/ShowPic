(() => {
    'use strict';

    /* ------------------------------------------------------------------ *
     * Config
     * ------------------------------------------------------------------ */
    const MAX_PARALLEL = 2;
    const UPLOAD_TIMEOUT_MS = 10 * 60 * 1000;   // 10 minutes
    const POLL_INTERVAL_MS = 5000;

    const SUPPORTED = (window.SUPPORTED_EXT || ['.jpg', '.jpeg', '.png', '.webp'])
        .map(e => e.trim().toLowerCase())
        .filter(Boolean);

    const IMAGE_EXT = ['.jpg', '.jpeg', '.png', '.webp'];
    const AUDIO_EXT = ['.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg', '.opus', '.wma', '.aiff', '.aif'];

    /* ------------------------------------------------------------------ *
     * Icons (inline SVG, static markup only)
     * ------------------------------------------------------------------ */
    const ICONS = {
        image: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="3"/><circle cx="9" cy="10" r="1.6"/><path d="m4 17 4.5-4.5 3.5 3.5 2.5-2.5L20 18.5"/></svg>',
        audio: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/></svg>',
        video: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="3"/><path d="M7.5 5v14M16.5 5v14M3.5 9.5h4M3.5 14.5h4M16.5 9.5h4M16.5 14.5h4"/></svg>',
        check: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12.3 2.7 2.7L16.2 9.5"/></svg>',
        xmark: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m9 9 6 6M15 9l-6 6"/></svg>',
        clock: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/></svg>',
        download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19.5h14"/></svg>',
        retry: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4.5 4.5v4h4"/></svg>',
        info: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><circle cx="12" cy="7.75" r=".6" class="fill"/></svg>',
        close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg>',
    };

    /* ------------------------------------------------------------------ *
     * DOM
     * ------------------------------------------------------------------ */
    const $ = id => document.getElementById(id);
    const dropZone = $('drop-zone');
    const fileInput = $('file-input');
    const chooseBtn = $('choose-btn');
    const list = $('results-container');
    const resultsSection = $('results-section');
    const resultsCount = $('results-count');
    const downloadAllBtn = $('download-all-btn');
    const clearBtn = $('clear-btn');
    const topbar = $('topbar');
    const banners = $('banners');
    const liveRegion = $('live-region');

    /* ------------------------------------------------------------------ *
     * State
     * ------------------------------------------------------------------ */
    /** key -> entry. key is the server id once known, otherwise "local-N". */
    const cards = new Map();
    /** Every server id we have ever shown (including ones the user cleared). */
    const knownIds = new Set();
    /** Upload queue of entries waiting for a free slot. */
    const queue = [];
    let activeUploads = 0;
    let localCounter = 0;
    let pollInFlight = false;

    /* ------------------------------------------------------------------ *
     * Helpers
     * ------------------------------------------------------------------ */
    function esc(str) {
        return String(str ?? '').replace(/[&<>"']/g, c => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        }[c]));
    }

    function extOf(name) {
        const i = name.lastIndexOf('.');
        return i >= 0 ? name.slice(i).toLowerCase() : '';
    }

    function guessType(name) {
        const ext = extOf(name);
        if (IMAGE_EXT.includes(ext)) return 'image';
        if (AUDIO_EXT.includes(ext)) return 'audio';
        return 'video';
    }

    function isSupported(name) {
        return SUPPORTED.includes(extOf(name));
    }

    function formatDuration(sec) {
        if (sec === null || sec === undefined || isNaN(sec)) return '';
        sec = Math.round(Number(sec));
        const h = Math.floor(sec / 3600);
        const m = Math.floor((sec % 3600) / 60);
        const s = sec % 60;
        const mm = h ? String(m).padStart(2, '0') : String(m);
        return (h ? h + ':' : '') + mm + ':' + String(s).padStart(2, '0');
    }

    function formatSize(bytes) {
        if (!bytes && bytes !== 0) return '';
        const units = ['B', 'KB', 'MB', 'GB'];
        let i = 0;
        let n = bytes;
        while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
        return (i === 0 ? n : n.toFixed(n < 10 ? 1 : 0)) + ' ' + units[i];
    }

    function announce(msg) {
        // Clear then set so repeated identical messages are still announced.
        liveRegion.textContent = '';
        window.setTimeout(() => { liveRegion.textContent = msg; }, 50);
    }

    function buildMeta(r) {
        const parts = [];
        const type = r.file_type || 'image';
        if ((type === 'image' || type === 'video') && r.output_width && r.output_height) {
            parts.push(`${r.output_width}×${r.output_height}`);
        }
        if (type === 'audio' || type === 'video') {
            const d = formatDuration(r.duration);
            if (d) parts.push(d);
            const codecs = [r.video_codec, r.audio_codec].filter(Boolean).join('/');
            if (codecs) parts.push(codecs);
        }
        if (r.tags_removed !== undefined && r.tags_removed !== null) {
            const n = Number(r.tags_removed) || 0;
            parts.push(`${n} tag${n === 1 ? '' : 's'} removed`);
        } else {
            parts.push('Metadata removed');
        }
        return parts.join(' · ');
    }

    function resolutionChanged(r) {
        return r.original_width && r.output_width &&
            (r.original_width !== r.output_width || r.original_height !== r.output_height);
    }

    /* ------------------------------------------------------------------ *
     * Card creation (once) and update (in place)
     * ------------------------------------------------------------------ */
    function createCard(entry, { prepend = true, animate = true } = {}) {
        const li = document.createElement('li');
        li.className = 'card';
        // Static markup only – all dynamic text is set via textContent below.
        li.innerHTML = `
            <div class="card-icon" aria-hidden="true"></div>
            <div class="card-body">
                <div class="card-name"></div>
                <div class="card-output" hidden></div>
                <div class="card-meta"></div>
                <div class="progress" hidden><div class="progress-bar"></div></div>
            </div>
            <div class="card-side">
                <span class="status"><span class="status-icon"></span><span class="status-text"></span></span>
                <a class="btn-pill btn-pill-sm btn-download" hidden>${ICONS.download}<span>Download</span></a>
                <button type="button" class="btn-pill btn-pill-sm btn-tinted btn-retry" hidden>${ICONS.retry}<span>Retry</span></button>
            </div>`;

        entry.el = li;
        entry.refs = {
            icon: li.querySelector('.card-icon'),
            name: li.querySelector('.card-name'),
            output: li.querySelector('.card-output'),
            meta: li.querySelector('.card-meta'),
            progress: li.querySelector('.progress'),
            bar: li.querySelector('.progress-bar'),
            status: li.querySelector('.status'),
            statusIcon: li.querySelector('.status-icon'),
            statusText: li.querySelector('.status-text'),
            download: li.querySelector('.btn-download'),
            retry: li.querySelector('.btn-retry'),
        };

        const type = entry.type;
        entry.refs.icon.className = `card-icon type-${type}`;
        entry.refs.icon.innerHTML = ICONS[type] || ICONS.video;
        entry.refs.name.textContent = entry.name;
        entry.refs.name.title = entry.name;
        entry.refs.retry.addEventListener('click', () => retryUpload(entry));
        entry.refs.retry.setAttribute('aria-label', `Retry ${entry.name}`);

        if (animate) {
            li.classList.add('is-new');
            li.addEventListener('animationend', () => li.classList.remove('is-new'), { once: true });
        }

        if (prepend) list.prepend(li); else list.appendChild(li);
        return li;
    }

    function setStatus(entry, kind, text) {
        const r = entry.refs;
        r.status.className = `status status-${kind}`;
        const icon = kind === 'success' ? ICONS.check
            : kind === 'error' ? ICONS.xmark
            : kind === 'waiting' ? ICONS.clock : '';
        r.statusIcon.innerHTML = icon;
        r.statusIcon.hidden = !icon;
        r.statusText.textContent = text;
    }

    function setProgress(entry, pct /* number or null for indeterminate */) {
        const r = entry.refs;
        if (pct === undefined) {
            r.progress.hidden = true;
            return;
        }
        r.progress.hidden = false;
        if (pct === null) {
            r.progress.classList.add('indeterminate');
            r.bar.style.width = '';
            r.progress.removeAttribute('aria-valuenow');
        } else {
            r.progress.classList.remove('indeterminate');
            r.bar.style.width = `${pct}%`;
        }
    }

    function updateCard(entry) {
        const r = entry.refs;
        entry.el.dataset.state = entry.state;
        r.download.hidden = true;
        r.retry.hidden = true;
        r.output.hidden = true;
        r.meta.classList.remove('is-error', 'is-warning');

        switch (entry.state) {
            case 'queued':
                setStatus(entry, 'waiting', 'Waiting');
                r.meta.textContent = formatSize(entry.file && entry.file.size);
                setProgress(entry, 0);
                break;

            case 'uploading':
                setStatus(entry, 'progress', `Uploading ${entry.progress}%`);
                r.meta.textContent = formatSize(entry.file && entry.file.size);
                setProgress(entry, entry.progress);
                break;

            case 'processing':
                setStatus(entry, 'progress', 'Removing metadata…');
                r.meta.textContent = formatSize(entry.file && entry.file.size);
                setProgress(entry, null);
                break;

            case 'success': {
                const res = entry.result;
                setStatus(entry, 'success', 'Cleaned');
                setProgress(entry, undefined);
                r.output.hidden = false;
                r.output.textContent = `→ ${res.output_filename}`;
                r.output.title = res.output_filename;
                let meta = buildMeta(res);
                if (resolutionChanged(res)) {
                    meta += ` · resolution changed (was ${res.original_width}×${res.original_height})`;
                    r.meta.classList.add('is-warning');
                }
                r.meta.textContent = meta;
                r.meta.title = meta;
                r.download.hidden = false;
                r.download.href = `/download/${encodeURIComponent(res.output_filename)}`;
                r.download.setAttribute('download', res.output_filename);
                r.download.setAttribute('aria-label', `Download ${res.output_filename}`);
                break;
            }

            case 'error': {
                const canRetry = !!entry.file;
                setStatus(entry, 'error', canRetry ? 'Failed – tap to retry' : 'Failed');
                setProgress(entry, undefined);
                const msg = entry.error || 'Unknown error';
                r.meta.textContent = msg;
                r.meta.title = msg;
                r.meta.classList.add('is-error');
                r.retry.hidden = !canRetry;
                break;
            }
        }
    }

    function removeCard(key) {
        const entry = cards.get(key);
        if (!entry) return;
        entry.el.remove();
        cards.delete(key);
    }

    /* ------------------------------------------------------------------ *
     * Toolbar (Download All / Clear list / count)
     * ------------------------------------------------------------------ */
    function successfulFilenames() {
        const names = new Set();
        cards.forEach(e => {
            if (e.state === 'success' && e.result && e.result.output_filename) {
                names.add(e.result.output_filename);
            }
        });
        return [...names];
    }

    function hasActiveUploads() {
        return activeUploads > 0 || queue.length > 0;
    }

    function refreshToolbar() {
        const total = cards.size;
        resultsSection.hidden = total === 0;
        resultsCount.textContent = total ? String(total) : '';
        downloadAllBtn.hidden = successfulFilenames().length < 2;

        let finished = 0;
        cards.forEach(e => { if (e.state === 'success' || e.state === 'error') finished++; });
        clearBtn.hidden = finished === 0;
    }

    /* ------------------------------------------------------------------ *
     * Server results -> cards
     * ------------------------------------------------------------------ */
    function entryFromResult(result) {
        return {
            key: result.id,
            id: result.id,
            name: result.filename || result.output_filename || 'Untitled',
            type: result.file_type || guessType(result.filename || ''),
            file: null,
            state: result.status === 'SUCCESS' ? 'success' : 'error',
            result,
            error: result.error,
            progress: 0,
        };
    }

    function addServerResult(result, opts) {
        if (!result || !result.id || cards.has(result.id)) return false;
        knownIds.add(result.id);
        const entry = entryFromResult(result);
        cards.set(entry.key, entry);
        createCard(entry, opts);
        updateCard(entry);
        return true;
    }

    /* ------------------------------------------------------------------ *
     * Uploading (one file per request, max 2 in parallel)
     * ------------------------------------------------------------------ */
    function enqueueFiles(fileList) {
        const files = Array.from(fileList || []);
        if (!files.length) return;

        const accepted = [];
        const rejected = [];
        files.forEach(f => (isSupported(f.name) ? accepted : rejected).push(f));

        if (rejected.length) {
            const names = rejected.slice(0, 3).map(f => f.name).join(', ');
            const more = rejected.length > 3 ? ` and ${rejected.length - 3} more` : '';
            showBanner(`Skipped ${rejected.length} unsupported file${rejected.length === 1 ? '' : 's'}: ${names}${more}.`);
        }

        accepted.forEach(file => {
            const entry = {
                key: `local-${++localCounter}`,
                id: null,
                name: file.name,
                type: guessType(file.name),
                file,
                state: 'queued',
                result: null,
                error: null,
                progress: 0,
                xhr: null,
            };
            cards.set(entry.key, entry);
            createCard(entry, { prepend: true, animate: true });
            updateCard(entry);
            queue.push(entry);
        });

        if (accepted.length) {
            announce(`${accepted.length} file${accepted.length === 1 ? '' : 's'} added.`);
        }
        refreshToolbar();
        pump();
    }

    function pump() {
        while (activeUploads < MAX_PARALLEL && queue.length) {
            const entry = queue.shift();
            // The card may have been cleared meanwhile.
            if (!cards.has(entry.key)) continue;
            startUpload(entry);
        }
    }

    function startUpload(entry) {
        activeUploads++;
        entry.state = 'uploading';
        entry.progress = 0;
        entry.error = null;
        updateCard(entry);

        const xhr = new XMLHttpRequest();
        entry.xhr = xhr;
        const form = new FormData();
        form.append('files', entry.file, entry.file.name);

        let settled = false;
        const finish = (ok, payload) => {
            if (settled) return;
            settled = true;
            entry.xhr = null;
            activeUploads--;
            if (ok) onUploadSuccess(entry, payload);
            else onUploadError(entry, payload);
            refreshToolbar();
            pump();
        };

        xhr.open('POST', '/upload');
        xhr.timeout = UPLOAD_TIMEOUT_MS;
        xhr.setRequestHeader('Accept', 'application/json');

        xhr.upload.onprogress = e => {
            if (!e.lengthComputable || entry.state !== 'uploading') return;
            const pct = Math.min(100, Math.round((e.loaded / e.total) * 100));
            if (pct !== entry.progress) {
                entry.progress = pct;
                updateCard(entry);
            }
        };

        xhr.upload.onload = () => {
            if (settled) return;
            entry.state = 'processing';
            updateCard(entry);
        };

        xhr.onload = () => {
            let data = null;
            try { data = JSON.parse(xhr.responseText); } catch (_) { data = undefined; }

            if (xhr.status < 200 || xhr.status >= 300) {
                const serverMsg = data && !Array.isArray(data) && data.error;
                finish(false, serverMsg
                    ? `${serverMsg} (HTTP ${xhr.status})`
                    : `Server error (HTTP ${xhr.status || 'unknown'}). The server may be busy or the file too large.`);
                return;
            }
            if (data === undefined) {
                finish(false, 'Unexpected response from server (not JSON).');
                return;
            }
            if (!Array.isArray(data)) {
                finish(false, (data && data.error) || 'Unexpected response from server.');
                return;
            }
            if (!data.length) {
                finish(false, 'The server rejected this file type.');
                return;
            }
            finish(true, data[0]);
        };

        xhr.onerror = () => finish(false, 'Network error – check your connection.');
        xhr.ontimeout = () => finish(false, 'Timed out after 10 minutes.');
        xhr.onabort = () => finish(false, 'Upload cancelled.');

        xhr.send(form);
    }

    function onUploadSuccess(entry, result) {
        const id = result.id;

        if (id) {
            knownIds.add(id);
            // If polling somehow already rendered this id, drop the duplicate.
            if (cards.has(id) && id !== entry.key) {
                removeCard(id);
            }
            // Re-key the local card to the server id.
            cards.delete(entry.key);
            entry.key = id;
            entry.id = id;
            cards.set(id, entry);
        }

        entry.result = result;
        if (result.file_type) {
            entry.type = result.file_type;
            entry.refs.icon.className = `card-icon type-${entry.type}`;
            entry.refs.icon.innerHTML = ICONS[entry.type] || ICONS.video;
        }

        if (result.status === 'SUCCESS') {
            entry.state = 'success';
            entry.file = null; // free memory; no retry needed
            announce(`${entry.name} cleaned.`);
        } else {
            entry.state = 'error';
            entry.error = result.error || 'Processing failed.';
            announce(`${entry.name} failed: ${entry.error}`);
        }
        updateCard(entry);
    }

    function onUploadError(entry, message) {
        entry.state = 'error';
        entry.error = message;
        updateCard(entry);
        announce(`${entry.name} failed. ${message}`);
    }

    function retryUpload(entry) {
        if (!entry.file || entry.state !== 'error') return;
        // A failed server result may already be in history under its id; keep it known
        // so polling doesn't resurrect it, and give the retry a fresh local key.
        if (entry.id) knownIds.add(entry.id);
        cards.delete(entry.key);
        entry.key = `local-${++localCounter}`;
        entry.id = null;
        entry.result = null;
        cards.set(entry.key, entry);

        entry.state = 'queued';
        entry.progress = 0;
        updateCard(entry);
        queue.push(entry);
        refreshToolbar();
        announce(`Retrying ${entry.name}.`);
        pump();
    }

    /* ------------------------------------------------------------------ *
     * History polling (picks up files dropped into the server input folder)
     * ------------------------------------------------------------------ */
    async function fetchHistory() {
        const res = await fetch('/history', { headers: { Accept: 'application/json' }, cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        return Array.isArray(data) ? data : [];
    }

    async function initialLoad() {
        try {
            const items = await fetchHistory();
            // History is newest-first; append in order so the newest stays on top.
            // No entry animation for the initial list.
            items.forEach(item => addServerResult(item, { prepend: false, animate: false }));
            refreshToolbar();
        } catch (err) {
            console.warn('Could not load history:', err);
        }
    }

    async function poll() {
        if (pollInFlight) return;
        if (document.visibilityState !== 'visible') return;
        if (hasActiveUploads()) return;

        pollInFlight = true;
        try {
            const items = await fetchHistory();
            // Uploads may have started while we were waiting – their results are
            // matched by id on upload completion, so just bail and try later.
            if (hasActiveUploads()) return;
            const fresh = items.filter(it => it && it.id && !knownIds.has(it.id));
            if (!fresh.length) return; // nothing changed – no DOM work

            // Prepend oldest first so the newest ends up on top.
            for (let i = fresh.length - 1; i >= 0; i--) {
                addServerResult(fresh[i], { prepend: true, animate: true });
            }
            refreshToolbar();
            announce(`${fresh.length} new file${fresh.length === 1 ? '' : 's'} processed.`);
        } catch (err) {
            // Silent – polling is best-effort.
        } finally {
            pollInFlight = false;
        }
    }

    /* ------------------------------------------------------------------ *
     * Banners
     * ------------------------------------------------------------------ */
    function showBanner(message, kind = 'info') {
        const div = document.createElement('div');
        div.className = `banner banner-${kind} is-new`;
        div.setAttribute('role', kind === 'error' ? 'alert' : 'status');
        div.innerHTML = `
            <span class="banner-icon-wrap">${kind === 'error' ? ICONS.xmark : ICONS.info}</span>
            <div class="banner-text"></div>
            <button type="button" class="banner-close" aria-label="Dismiss">${ICONS.close}</button>`;
        div.querySelector('.banner-text').textContent = message;
        div.querySelector('.banner-close').addEventListener('click', () => div.remove());
        banners.appendChild(div);
        window.setTimeout(() => div.remove(), 8000);
    }

    /* ------------------------------------------------------------------ *
     * Download All / Clear
     * ------------------------------------------------------------------ */
    downloadAllBtn.addEventListener('click', async () => {
        const filenames = successfulFilenames();
        if (filenames.length < 1) return;

        const label = downloadAllBtn.querySelector('.btn-label');
        downloadAllBtn.disabled = true;
        downloadAllBtn.setAttribute('aria-busy', 'true');
        label.textContent = 'Preparing…';

        try {
            const res = await fetch('/download_zip', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filenames }),
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'cleaned_files_edited.zip';
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.setTimeout(() => URL.revokeObjectURL(url), 10000);
        } catch (err) {
            console.error('ZIP download failed:', err);
            showBanner('Could not create the ZIP archive. Please try again.', 'error');
        } finally {
            downloadAllBtn.disabled = false;
            downloadAllBtn.removeAttribute('aria-busy');
            label.textContent = 'Download All';
        }
    });

    clearBtn.addEventListener('click', () => {
        // UI only: remove finished cards, keep anything still uploading/processing.
        [...cards.values()].forEach(e => {
            if (e.state === 'success' || e.state === 'error') removeCard(e.key);
        });
        refreshToolbar();
        announce('List cleared.');
        dropZone.focus();
    });

    /* ------------------------------------------------------------------ *
     * Drop zone & file picker
     * ------------------------------------------------------------------ */
    const openPicker = () => fileInput.click();

    chooseBtn.addEventListener('click', e => {
        e.stopPropagation();
        openPicker();
    });

    dropZone.addEventListener('click', openPicker);

    dropZone.addEventListener('keydown', e => {
        if (e.target !== dropZone) return;
        if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
            e.preventDefault();
            openPicker();
        }
    });

    fileInput.addEventListener('change', () => {
        enqueueFiles(fileInput.files);
        fileInput.value = ''; // allow re-selecting the same file
    });

    // Prevent the browser from opening files dropped outside the zone.
    ['dragover', 'drop'].forEach(evt => {
        window.addEventListener(evt, e => {
            if (e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files')) {
                e.preventDefault();
            }
        });
    });

    let dragDepth = 0;
    dropZone.addEventListener('dragenter', e => {
        e.preventDefault();
        dragDepth++;
        dropZone.classList.add('dragover');
    });
    dropZone.addEventListener('dragover', e => {
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    });
    dropZone.addEventListener('dragleave', () => {
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) dropZone.classList.remove('dragover');
    });
    dropZone.addEventListener('drop', e => {
        e.preventDefault();
        e.stopPropagation();
        dragDepth = 0;
        dropZone.classList.remove('dragover');
        if (e.dataTransfer) enqueueFiles(e.dataTransfer.files);
    });

    /* ------------------------------------------------------------------ *
     * Top bar: becomes translucent with a hairline once scrolled
     * ------------------------------------------------------------------ */
    const onScroll = () => topbar.classList.toggle('scrolled', window.scrollY > 8);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();

    /* ------------------------------------------------------------------ *
     * Warn before leaving mid-upload
     * ------------------------------------------------------------------ */
    window.addEventListener('beforeunload', e => {
        if (hasActiveUploads()) {
            e.preventDefault();
            e.returnValue = '';
        }
    });

    /* ------------------------------------------------------------------ *
     * Boot
     * ------------------------------------------------------------------ */
    initialLoad();
    window.setInterval(poll, POLL_INTERVAL_MS);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') poll();
    });

    // Exposed only for debugging in the console.
    window.__metadataCleaner = { cards, knownIds, esc };
})();
