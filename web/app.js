/* Kubro Studio — phone-first studio UI. No build step: plain JS talking to the FastAPI server. */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const media = id => { const g = S.gallery.find(x => x.id === id); return g ? `/media/${g.file}` : ''; };
const tick = (ms = 8) => { try { navigator.vibrate?.(ms); } catch {} };

const S = {
  view: localStorage.getItem('view') || 'create',
  target: localStorage.getItem('target') || 'local',
  cfg: null, status: { targets: [] }, gallery: [], chars: [], stories: [], jobs: [],
  galleryFilter: 'all', storyId: null,
  create: { mode: 'image', prompt: '', aspect: '4:5', vaspect: '9:16', count: 1, character: null, source: null, strength: 0.55, seconds: 3, image: null },
};

/* ---------------- api ---------------- */
async function api(path, opts = {}) {
  const init = { ...opts, headers: { ...(opts.headers || {}) } };
  if (opts.body && !(opts.body instanceof FormData)) {
    init.body = JSON.stringify(opts.body);
    init.headers['content-type'] = 'application/json';
  }
  let r;
  try { r = await fetch(path, init); }
  catch { throw new Error("Can't reach the studio. Is the laptop awake and on Tailscale?"); }
  if (r.status === 401) { showLock(); throw new Error('Locked'); }
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === 'object' ? (data.detail?.[0]?.msg || data.detail || 'Something went wrong.') : data);
  return data;
}
const safe = fn => async (...a) => { try { return await fn(...a); } catch (e) { if (e.message !== 'Locked') toast(e.message, true); } };

/* ---------------- toasts ---------------- */
function toast(msg, err = false, ok = false) {
  const el = document.createElement('div');
  el.className = 'toast' + (err ? ' err' : '');
  el.innerHTML = (ok ? '<svg class="check-draw" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>' : icon(err ? 'x' : 'sparkles')) + `<span>${esc(msg)}</span>`;
  $('#toasts').append(el); hydrateIcons(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 260); }, err ? 5200 : 2600);
}

/* ---------------- sheet ---------------- */
let sheetOnClose = null;
function openSheet(html, onClose) {
  $('#sheetBody').innerHTML = html; hydrateIcons($('#sheet'));
  $('#scrim').hidden = false; const sh = $('#sheet'); sh.hidden = false; sh.classList.remove('closing'); sh.scrollTop = 0;
  sheetOnClose = onClose || null;
}
function closeSheet() {
  const sh = $('#sheet'); if (sh.hidden) return;
  sh.classList.add('closing'); $('#scrim').hidden = true;
  setTimeout(() => { sh.hidden = true; sh.classList.remove('closing'); sh.style.transform = ''; $('#sheetBody').innerHTML = ''; }, 240);
  const cb = sheetOnClose; sheetOnClose = null; cb?.();
}
(function swipeToClose() {
  const sh = $('#sheet'); let y0 = null, dy = 0;
  sh.addEventListener('touchstart', e => { if (sh.scrollTop <= 0 && !e.target.closest('canvas,textarea,input[type=range]')) { y0 = e.touches[0].clientY; dy = 0; } }, { passive: true });
  sh.addEventListener('touchmove', e => { if (y0 === null) return; dy = Math.max(0, e.touches[0].clientY - y0); sh.style.transform = `translate(-50%, ${dy}px)`; }, { passive: true });
  sh.addEventListener('touchend', () => { if (y0 === null) return; if (dy > 110) closeSheet(); else sh.style.transform = ''; y0 = null; });
  $('#scrim').addEventListener('click', closeSheet);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeSheet(); });
})();

/* ---------------- data ---------------- */
const loadAll = safe(async () => {
  [S.cfg, S.gallery, S.chars, S.stories, S.jobs] = await Promise.all([
    api('/api/config'), api('/api/gallery'), api('/api/characters'), api('/api/stories'), api('/api/jobs')]);
});
const refreshStatus = safe(async () => { const was = tgt().online; S.status = await api('/api/status'); paintTarget(); if (S.view === 'create' && was !== tgt().online) softRender(); });

function connectJobs() {
  const es = new EventSource('/api/jobs/stream');
  es.onmessage = async ev => {
    const job = JSON.parse(ev.data);
    const i = S.jobs.findIndex(j => j.id === job.id);
    const was = i >= 0 ? S.jobs[i].status : null;
    if (i >= 0) S.jobs[i] = job; else S.jobs.unshift(job);
    if (job.status !== was && ['done', 'failed'].includes(job.status)) {
      if (job.status === 'done') { tick(18); toast(`${job.label} is ready`, false, true); }
      else { tick(40); toast(job.error || 'That job failed.', true); }
      S.gallery = await api('/api/gallery').catch(() => S.gallery);
      if (job.kind === 'shot' || job.kind === 'stitch') S.stories = await api('/api/stories').catch(() => S.stories);
    }
    softRender();
  };
}
let renderQueued = false;
function softRender() {  // re-render without losing typing focus
  if (renderQueued) return; renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    const a = document.activeElement;
    if (a && (a.tagName === 'TEXTAREA' || a.tagName === 'INPUT') && $('#view').contains(a)) { patchLive(); return; }
    render(false);
  });
}
function patchLive() { const box = $('#jobs'); if (box) { box.innerHTML = jobsHTML(); hydrateIcons(box); } }

/* ---------------- target ---------------- */
function tgt(name = S.target) { return S.status.targets.find(t => t.name === name) || { label: name === 'local' ? 'Laptop' : 'Rented GPU' }; }
function paintTarget() {
  const t = tgt();
  $('#targetLabel').textContent = t.label;
  $('#targetDot').className = 'dot ' + (t.online ? 'on' : t.configured === false ? '' : 'off');
}
$('#targetPill').addEventListener('click', () => { tick(); openTargetSheet(); });

function openTargetSheet() {
  const rows = S.status.targets.map(t => `
    <button class="card list-row" data-act="pick-target" data-t="${t.name}" style="margin-bottom:8px">
      ${icon(t.name === 'local' ? 'laptop' : 'cloud')}
      <div><div>${esc(t.label)}</div><div class="s mono muted" style="font-size:12px">${t.online ? esc(t.gpu || 'Online') + (t.vram_free ? ` · ${(t.vram_free / 2 ** 30).toFixed(1)} GB free` : '') : t.configured ? 'Offline' : 'Not set up yet'}</div></div>
      ${S.target === t.name ? icon('check') : '<span></span>'}
    </button>`).join('');
  openSheet(`<h3>Where to render</h3>${rows}
    ${S.status.cloud_control ? `<div id="podBox" class="card" style="margin-top:4px"><p class="hint">Checking your rented GPU…</p></div>` : `<p class="hint" style="text-align:center;margin-top:10px">Add a RunPod key in Settings to start and stop your GPU from here.</p>`}`);
  if (S.status.cloud_control) loadPod();
}
const loadPod = safe(async () => {
  const box = $('#podBox'); if (!box) return;
  const p = await api('/api/cloud');
  const running = p.state === 'RUNNING';
  box.innerHTML = `<div class="row between"><div class="stat"><span class="k">${esc(p.gpu || 'GPU')} · ${running ? 'running' : 'asleep'}</span>
      <span class="v">${p.cost_per_hr ? '$' + Number(p.cost_per_hr).toFixed(2) + '/hr' : '—'}</span></div>
      <button class="btn small ${running ? 'danger' : ''}" data-act="pod" data-a="${running ? 'stop' : 'start'}">${icon('power')}${running ? 'Stop' : 'Start'}</button></div>
      <p class="hint" style="margin-top:8px">${running ? 'You pay while it runs. Stop it when you finish.' : 'Starting takes about a minute. Then pick Rented GPU above.'}</p>`;
  hydrateIcons(box);
});

/* ---------------- navigation ---------------- */
const TITLES = { create: 'Create', characters: 'Cast', story: 'Story', gallery: 'Gallery', settings: 'Settings' };
$$('.nav button').forEach(b => b.addEventListener('click', () => { tick(); go(b.dataset.view); }));
function go(view) {
  S.view = view; localStorage.setItem('view', view);
  $$('.nav button').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  window.scrollTo({ top: 0 });
  render(true);
}
function render(animate = true) {
  $('#viewTitle').textContent = S.view === 'story' && S.storyId ? 'Story' : TITLES[S.view];
  const v = $('#view');
  v.innerHTML = VIEWS[S.view]();
  if (animate) { v.style.animation = 'none'; v.offsetHeight; v.style.animation = ''; }
  hydrateIcons(v); afterRender[S.view]?.();
}

/* ---------------- shared bits ---------------- */
const RATIOS = { '1:1': [14, 14], '4:5': [12, 15], '9:16': [9, 16], '16:9': [16, 9] };
const ratioChips = (key, list) => `<div class="chips">${list.map(r => `<button class="chip ${S.create[key] === r ? 'on' : ''}" data-act="set" data-k="${key}" data-v="${r}"><i class="ratio" style="width:${RATIOS[r][0]}px;height:${RATIOS[r][1]}px"></i>${r}</button>`).join('')}</div>`;
const initials = n => esc((n || '?').split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase());
const avatar = c => `<span class="avatar">${c.cover && media(c.cover) ? `<img src="${media(c.cover)}" alt="">` : initials(c.name)}</span>`;
const thumb = id => { const g = S.gallery.find(x => x.id === id); if (!g) return ''; return g.kind === 'video' ? `<video src="/media/${g.file}" muted playsinline loop autoplay></video>` : `<img src="/media/${g.file}" alt="" loading="lazy">`; };
const emptyArt = kind => ({
  gallery: '<svg class="art" viewBox="0 0 96 96" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><rect x="18" y="22" width="60" height="52" rx="8"/><circle cx="38" cy="40" r="6"/><path d="M18 64l18-14 14 10 10-8 18 14"/></svg>',
  cast: '<svg class="art" viewBox="0 0 96 96" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="48" cy="36" r="13"/><path d="M24 78c3-14 12-21 24-21s21 7 24 21"/></svg>',
  story: '<svg class="art" viewBox="0 0 96 96" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><rect x="16" y="30" width="64" height="44" rx="6"/><path d="M16 30l6-12 58 12M30 20l6 12M46 23l6 10M62 27l5 8"/></svg>',
}[kind]);

/* ---------------- CREATE ---------------- */
function createView() {
  const c = S.create, isVid = c.mode === 'video';
  const maxSec = S.cfg?.targets?.[S.target]?.video?.max_seconds || 5;
  if (c.seconds > maxSec) c.seconds = maxSec;
  const char = S.chars.find(x => x.id === c.character);
  const srcId = isVid ? c.image : c.source;
  return `
  <div class="hero"><h1>Imagine it.<span>Then let it move.</span></h1></div>
  <div class="stack">
    <div class="seg" id="modeSeg"><span class="pill"></span>
      <button class="${!isVid ? 'on' : ''}" data-act="mode" data-v="image">${icon('image')}Image</button>
      <button class="${isVid ? 'on' : ''}" data-act="mode" data-v="video">${icon('film')}Video</button>
    </div>
    <label class="field"><span>Prompt</span>
      <textarea class="input prompt" id="prompt" placeholder="${isVid ? 'Slow push-in, lanterns flicker, steam rises from the teapot…' : 'A quiet tea house in Khiva at dusk, warm lanterns, film grain…'}">${esc(c.prompt)}</textarea>
    </label>
    <div>
      <p class="label">Character</p>
      <div class="cast">
        <button class="pick ${!c.character ? 'on' : ''}" data-act="char" data-v=""><span class="avatar">${icon('x')}</span><span class="nm">None</span></button>
        ${S.chars.map(ch => `<button class="pick ${c.character === ch.id ? 'on' : ''}" data-act="char" data-v="${ch.id}">${avatar(ch)}<span class="nm">${esc(ch.name)}</span></button>`).join('')}
        <button class="pick" data-act="new-char"><span class="avatar sage">${icon('plus')}</span><span class="nm">New</span></button>
      </div>
    </div>
    <div>
      <p class="label">${isVid ? 'Start frame' : 'Start from an image'} <span class="muted">· optional</span></p>
      <button class="slot" data-act="pick-source">
        <span class="thumb">${srcId ? thumb(srcId) : icon('upload')}</span>
        <span>${srcId ? 'Tap to change' : isVid && char?.cover ? `Uses ${esc(char.name)}'s photo` : 'Choose from gallery or upload'}</span>
        ${srcId ? `<span style="margin-left:auto" class="icon-btn" data-act="clear-source" aria-label="Remove image">${icon('x')}</span>` : ''}
      </button>
    </div>
    ${!isVid && c.source ? `<div><div class="row between"><p class="label">How much to change</p><span class="mono sage" style="font-size:13px">${Math.round(c.strength * 100)}%</span></div>
      <input type="range" min="0.15" max="0.95" step="0.05" value="${c.strength}" data-input="strength" aria-label="How much to change"></div>` : ''}
    <div>
      <p class="label">Shape</p>
      ${isVid ? ratioChips('vaspect', ['9:16', '16:9', '1:1']) : ratioChips('aspect', ['1:1', '4:5', '9:16', '16:9'])}
    </div>
    ${isVid ? `<div><div class="row between"><p class="label">Length</p><span class="mono sage" style="font-size:13px">${c.seconds}s</span></div>
      <input type="range" min="1" max="${maxSec}" step="1" value="${c.seconds}" data-input="seconds" aria-label="Length in seconds">
      <p class="hint">${S.target === 'local' ? 'On the laptop, each second takes a few minutes. Use short drafts, then render finals on the rented GPU.' : 'Rented GPU: about 1–2 minutes per clip.'}</p></div>`
    : `<div><p class="label">How many</p><div class="chips">${[1, 2, 3, 4].map(n => `<button class="chip ${c.count === n ? 'on' : ''}" data-act="set" data-k="count" data-v="${n}">${n}</button>`).join('')}</div></div>`}
    ${S.status.targets.length && !tgt().online ? `<div class="card row" style="gap:12px;border-color:rgba(201,164,106,.35)">${icon(S.target === 'local' ? 'laptop' : 'cloud')}<p class="hint" style="color:var(--amber)">${S.target === 'local' ? "ComfyUI isn't running on the laptop. Start it with start.bat, then make something." : tgt().configured ? 'The rented GPU is asleep. Tap the pill at the top to start it.' : 'Add your rented GPU in Settings first.'}</p></div>` : ''}
    <button class="btn full" data-act="generate" style="margin-top:4px">${icon(isVid ? 'play' : 'sparkles')}${isVid ? 'Make video' : 'Make image'} <span class="mono muted" style="font-size:12px">· ${esc(tgt().label)}</span></button>
  </div>
  <div class="section"><h2>In progress</h2><span class="mono muted" style="font-size:12px">${S.jobs.filter(j => ['waiting', 'running'].includes(j.status)).length || ''}</span></div>
  <div class="stack" id="jobs">${jobsHTML()}</div>`;
}

function jobsHTML() {
  const recent = S.jobs.slice(0, 8);
  if (!recent.length) return `<p class="hint" style="text-align:center;padding:12px 0">Nothing yet. Your first piece will appear here.</p>`;
  return recent.map(j => {
    const live = ['waiting', 'running'].includes(j.status);
    const out = j.outputs?.[0];
    const status = j.status === 'waiting' ? 'Waiting for the GPU'
      : j.status === 'running' ? `${j.step || 'Working'}${j.position > 0 ? ` · #${j.position} in line` : ''}${j.elapsed ? ` · ${j.elapsed}s` : ''}`
      : j.status === 'done' ? `Done · ${j.target === 'cloud' ? 'rented GPU' : 'laptop'}`
      : j.status === 'cancelled' ? 'Cancelled' : (j.error || 'Failed');
    return `<div class="card job ${j.status === 'failed' ? 'err' : ''}">
      <div class="thumb">${out ? thumb(out) : live ? '<div class="breathe"></div>' : ''}</div>
      <div style="min-width:0"><div class="t">${esc(j.label)}</div><div class="s">${esc(status)}</div>${live ? '<div class="bar"><i></i></div>' : ''}</div>
      ${live ? `<button class="icon-btn" data-act="cancel" data-id="${j.id}" aria-label="Cancel">${icon('x')}</button>`
        : out ? `<button class="icon-btn" data-act="open-media" data-id="${out}" aria-label="Open">${icon('chevron')}</button>` : '<span></span>'}
    </div>`;
  }).join('');
}

function placeSeg() {
  const seg = $('#modeSeg'); if (!seg) return;
  const on = $('button.on', seg), pill = $('.pill', seg);
  pill.style.width = on.offsetWidth + 'px'; pill.style.transform = `translateX(${on.offsetLeft - 4}px)`; pill.style.left = '4px';
}

const generate = safe(async () => {
  const c = S.create;
  c.prompt = $('#prompt').value.trim();
  if (!c.prompt) { toast('Describe what you want first.', true); $('#prompt').focus(); return; }
  if (c.mode === 'image') {
    await api('/api/generate/image', { method: 'POST', body: { target: S.target, prompt: c.prompt, aspect: c.aspect, count: c.count, character: c.character, source: c.source, strength: c.strength } });
  } else {
    await api('/api/generate/video', { method: 'POST', body: { target: S.target, prompt: c.prompt, seconds: c.seconds, aspect: c.vaspect, image: c.image, character: c.character } });
  }
  tick(14); toast('Queued. You can close the app, it keeps going.');
  S.jobs = await api('/api/jobs'); render(false);
});

/* ---------------- GALLERY ---------------- */
function galleryView() {
  const f = S.galleryFilter;
  const items = S.gallery.filter(g => f === 'all' || (f === 'fav' ? g.favorite : g.kind === f));
  return `
  <div class="seg filters" id="modeSeg"><span class="pill"></span>
    ${[['all', 'All'], ['image', 'Images'], ['video', 'Videos'], ['fav', 'Loved']].map(([k, l]) => `<button class="${f === k ? 'on' : ''}" data-act="gfilter" data-v="${k}">${l}</button>`).join('')}
  </div>
  ${items.length ? `<div class="masonry">${items.map((g, i) => `
    <button class="tile" data-act="open-media" data-id="${g.id}" style="animation-delay:${Math.min(i, 12) * 30}ms">
      ${g.kind === 'video' ? `<video src="/media/${g.file}#t=0.1" muted playsinline preload="metadata"></video><span class="badge">${icon('play')}video</span>` : `<img src="/media/${g.file}" alt="${esc(g.prompt)}" loading="lazy">`}
    </button>`).join('')}</div>`
  : `<div class="empty">${emptyArt('gallery')}<p>Nothing here yet. Make your first image and it lands here.</p><button class="btn" data-act="goto" data-v="create">${icon('sparkles')}Start creating</button></div>`}
  <p class="hint" style="text-align:center;margin-top:16px"><button class="btn ghost small cream" data-act="upload">${icon('upload')}Upload a photo or clip</button></p>`;
}

function openMedia(id) {
  const g = S.gallery.find(x => x.id === id); if (!g) return;
  const isImg = g.kind === 'image';
  const acts = isImg ? [
    ['animate', 'play', 'Animate'], ['remix', 'shuffle', 'Remix'], ['upscale', 'expand', 'Upscale'], ['cutout', 'scissors', 'Cut out'],
    ['repaint', 'brush', 'Repaint'], ['to-cast', 'users', 'Make cast'], ['download', 'download', 'Save'], ['delete', 'trash', 'Delete'],
  ] : [['download', 'download', 'Save'], ['love', 'heart', g.favorite ? 'Loved' : 'Love'], ['delete', 'trash', 'Delete']];
  openSheet(`
    <div class="viewer">${isImg ? `<img src="/media/${g.file}" alt="">` : `<video src="/media/${g.file}" controls playsinline autoplay loop></video>`}</div>
    <div class="actions">${acts.map(([a, ic, l]) => `<button class="act ${a === 'delete' ? 'danger' : ''}" data-act="m-${a}" data-id="${g.id}">${icon(ic)}${l}</button>`).join('')}</div>
    ${isImg ? `<button class="btn ghost small full cream" data-act="m-love" data-id="${g.id}" style="margin-top:8px">${icon('heart')}${g.favorite ? 'Loved' : 'Love this one'}</button>` : ''}
    ${g.prompt ? `<p class="meta-line">${esc(g.prompt)}</p>` : ''}
    <p class="meta-line">${new Date(g.created * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })} · ${g.target === 'cloud' ? 'rented GPU' : 'laptop'}${g.seconds ? ` · ${g.seconds}s` : ''}</p>`);
}

const mediaAction = safe(async (a, id) => {
  const g = S.gallery.find(x => x.id === id);
  if (a === 'animate') { Object.assign(S.create, { mode: 'video', image: id }); closeSheet(); go('create'); }
  else if (a === 'remix') { Object.assign(S.create, { mode: 'image', source: id, prompt: g.prompt || S.create.prompt }); closeSheet(); go('create'); }
  else if (a === 'upscale') { await api('/api/edit/upscale', { method: 'POST', body: { target: S.target, image: id } }); closeSheet(); toast('Upscaling…'); }
  else if (a === 'cutout') { await api('/api/edit/remove-bg', { method: 'POST', body: { image: id } }); closeSheet(); toast('Cutting out the background…'); }
  else if (a === 'repaint') { openPainter(id); }
  else if (a === 'to-cast') { openCharSheet(null, [id]); }
  else if (a === 'download') { const l = document.createElement('a'); l.href = `/media/${g.file}`; l.download = `kubro-${g.file}`; l.click(); }
  else if (a === 'love') { const u = await api(`/api/gallery/${id}`, { method: 'PATCH', body: { favorite: !g.favorite } }); Object.assign(g, u); tick(); openMedia(id); }
  else if (a === 'delete') {
    if (!confirm('Delete this for good? It can’t be undone.')) return;
    await api(`/api/gallery/${id}`, { method: 'DELETE' }); S.gallery = S.gallery.filter(x => x.id !== id); closeSheet(); render(false);
  }
});

function openPicker(onPick, { multi = false, selected = [], kind = 'image', title = 'Choose an image' } = {}) {
  const items = S.gallery.filter(g => g.kind === kind);
  let sel = [...selected];
  const paint = () => {
    openSheet(`<h3>${title}</h3>
      <button class="btn small full cream" data-act="picker-upload" style="margin-bottom:10px">${icon('upload')}Upload from phone</button>
      ${items.length ? `<div class="pick-grid">${items.map(g => `<button class="${sel.includes(g.id) ? 'on' : ''}" data-pick="${g.id}"><img src="/media/${g.file}" alt="" loading="lazy"></button>`).join('')}</div>` : '<p class="hint" style="text-align:center">No images yet. Upload one above.</p>'}
      ${multi ? `<button class="btn full" data-act="picker-done" style="margin-top:12px">${icon('check')}Use ${sel.length || ''} selected</button>` : ''}`);
    $$('[data-pick]').forEach(b => b.addEventListener('click', () => {
      tick(); const id = b.dataset.pick;
      if (!multi) { closeSheet(); onPick([id]); return; }
      sel = sel.includes(id) ? sel.filter(x => x !== id) : [...sel, id]; b.classList.toggle('on');
      $('[data-act=picker-done]').innerHTML = `${icon('check')}Use ${sel.length || ''} selected`; hydrateIcons($('#sheet'));
    }));
    $('[data-act=picker-done]')?.addEventListener('click', () => { closeSheet(); onPick(sel); });
    $('[data-act=picker-upload]').addEventListener('click', () => uploadFile(async item => { S.gallery.unshift(item); if (multi) { sel.push(item.id); paint(); } else { closeSheet(); onPick([item.id]); } }));
  };
  paint();
}

function uploadFile(cb, accept = 'image/*,video/mp4') {
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = accept;
  inp.onchange = safe(async () => {
    const f = inp.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    const item = await api('/api/upload', { method: 'POST', body: fd });
    toast('Uploaded', false, true); cb ? cb(item) : (S.gallery.unshift(item), render(false));
  });
  inp.click();
}

/* ---------------- painter (inpaint) ---------------- */
function openPainter(id) {
  const g = S.gallery.find(x => x.id === id);
  openSheet(`<h3>Repaint an area</h3>
    <div class="painter" id="painter"><img src="/media/${g.file}" alt="" id="pImg"><canvas id="pCan"></canvas></div>
    <div class="row" style="margin:12px 0"><span class="label" style="margin:0">Brush</span><input type="range" min="10" max="90" value="40" id="pSize" aria-label="Brush size">
      <button class="icon-btn" id="pUndo" aria-label="Undo">${icon('undo')}</button></div>
    <label class="field"><span>What should go there?</span><input class="input" id="pPrompt" placeholder="a brass lantern glowing softly"></label>
    <button class="btn full" id="pGo" style="margin-top:12px">${icon('brush')}Repaint</button>
    <p class="hint" style="margin-top:8px;text-align:center">Paint over the part you want to change.</p>`);
  const img = $('#pImg'), can = $('#pCan'), ctx = can.getContext('2d');
  const strokes = []; let cur = null;
  const fit = () => { can.width = img.clientWidth * devicePixelRatio; can.height = img.clientHeight * devicePixelRatio; draw(); };
  const draw = () => {
    ctx.clearRect(0, 0, can.width, can.height); ctx.lineCap = ctx.lineJoin = 'round'; ctx.strokeStyle = 'rgba(154,170,148,.55)';
    for (const s of strokes) { ctx.lineWidth = s.w * can.width; ctx.beginPath(); s.pts.forEach(([x, y], i) => i ? ctx.lineTo(x * can.width, y * can.height) : ctx.moveTo(x * can.width, y * can.height)); if (s.pts.length === 1) ctx.lineTo(s.pts[0][0] * can.width + .1, s.pts[0][1] * can.height); ctx.stroke(); }
  };
  img.complete ? fit() : img.addEventListener('load', fit);
  const pos = e => { const r = can.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
  can.addEventListener('pointerdown', e => { can.setPointerCapture(e.pointerId); cur = { w: $('#pSize').value / 400, pts: [pos(e)] }; strokes.push(cur); draw(); });
  can.addEventListener('pointermove', e => { if (cur) { cur.pts.push(pos(e)); draw(); } });
  can.addEventListener('pointerup', () => { cur = null; });
  $('#pUndo').addEventListener('click', () => { strokes.pop(); draw(); tick(); });
  $('#pGo').addEventListener('click', safe(async () => {
    const prompt = $('#pPrompt').value.trim();
    if (!strokes.length) return toast('Paint the area to change first.', true);
    if (!prompt) return toast('Say what should appear there.', true);
    const scale = Math.min(1, 1024 / Math.max(img.naturalWidth, img.naturalHeight));
    const W = Math.round(img.naturalWidth * scale / 8) * 8, H = Math.round(img.naturalHeight * scale / 8) * 8;
    const out = document.createElement('canvas'); out.width = W; out.height = H;
    const o = out.getContext('2d'); o.drawImage(img, 0, 0, W, H);
    o.globalCompositeOperation = 'destination-out'; o.lineCap = o.lineJoin = 'round'; o.strokeStyle = '#000';
    for (const s of strokes) { o.lineWidth = s.w * W; o.beginPath(); s.pts.forEach(([x, y], i) => i ? o.lineTo(x * W, y * H) : o.moveTo(x * W, y * H)); if (s.pts.length === 1) o.lineTo(s.pts[0][0] * W + .1, s.pts[0][1] * H); o.stroke(); }
    const blob = await new Promise(r => out.toBlob(r, 'image/png'));
    const fd = new FormData(); fd.append('image', id); fd.append('prompt', prompt); fd.append('target', S.target); fd.append('file', blob, 'mask.png');
    await api('/api/edit/inpaint', { method: 'POST', body: fd });
    closeSheet(); toast('Repainting…'); tick(14);
  }));
}

/* ---------------- CHARACTERS ---------------- */
function charactersView() {
  if (!S.chars.length) return `<div class="empty">${emptyArt('cast')}
    <p>Save a face once, reuse it in every shot.<br><span class="muted">Add a few photos of the same character.</span></p>
    <button class="btn" data-act="new-char">${icon('plus')}New character</button></div>`;
  return `<div class="bento">
    ${S.chars.map((c, i) => `<button class="card ccard" data-act="edit-char" data-id="${c.id}" style="${i === 0 ? 'grid-column:span 2' : ''}">
      <div class="cover" style="${i === 0 ? 'aspect-ratio:16/10' : ''}">${c.cover && media(c.cover) ? `<img src="${media(c.cover)}" alt="">` : `<span class="avatar">${initials(c.name)}</span>`}</div>
      <div class="meta"><b>${esc(c.name)}</b><small>${(c.refs || []).length} photos${c.lora ? ' · LoRA' : ''}</small></div></button>`).join('')}
    <button class="card ccard add" data-act="new-char">${icon('plus')}New character</button>
  </div>`;
}

let loraList = null;
async function loadLoras() {
  if (loraList) return loraList;
  loraList = await api(`/api/models/${S.target}/loras`).catch(() => []);
  return loraList;
}
async function openCharSheet(id, refs = []) {
  const c = id ? S.chars.find(x => x.id === id) : { name: '', description: '', trigger: '', lora: null, refs };
  let cur = [...new Set([...(c.refs || []), ...refs])];
  const loras = await loadLoras();
  const paint = () => {
    openSheet(`<h3>${id ? esc(c.name) : 'New character'}</h3>
    <div class="stack">
      <label class="field"><span>Name</span><input class="input" id="cName" value="${esc(c.name)}" placeholder="Nodira"></label>
      <label class="field"><span>Look, in a few words</span><textarea class="input" id="cDesc" rows="2" placeholder="young woman, long black braid, green chapan, calm eyes">${esc(c.description)}</textarea></label>
      <div><p class="label">Photos · first one is the face used for videos</p>
        <div class="pick-grid">${cur.map(r => `<button data-rm="${r}" aria-label="Remove photo">${media(r) ? `<img src="${media(r)}" alt="">` : ''}</button>`).join('')}
          <button data-act="c-add-refs" style="display:grid;place-items:center;color:var(--sage)">${icon('plus')}</button></div></div>
      <details class="card"><summary class="dim" style="cursor:pointer">Trained look (LoRA) · optional</summary>
        <div class="stack" style="margin-top:12px">
          <label class="field"><span>LoRA file</span>
            ${loras.length ? `<select class="input" id="cLora"><option value="">None</option>${loras.map(l => `<option ${c.lora?.file === l ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`
              : `<input class="input" id="cLora" value="${esc(c.lora?.file || '')}" placeholder="nodira_v1.safetensors">`}</label>
          <label class="field"><span>Trigger word</span><input class="input" id="cTrig" value="${esc(c.trigger)}" placeholder="ndr woman"></label>
          <label class="field"><span>Strength <b class="mono sage" id="cStrV">${(c.lora?.strength ?? 0.85).toFixed(2)}</b></span><input type="range" id="cStr" min="0.3" max="1.2" step="0.05" value="${c.lora?.strength ?? 0.85}"></label>
          <p class="hint">A LoRA makes the face really stick. Train one from 15–25 photos on your rented GPU (see the README), then drop the file in ComfyUI/models/loras.</p>
        </div></details>
      <button class="btn full" data-act="c-save">${icon('check')}Save character</button>
      ${id ? `<div class="row"><button class="btn small cream" style="flex:1" data-act="c-use">${icon('sparkles')}Create with ${esc(c.name)}</button><button class="btn small danger" data-act="c-del">${icon('trash')}</button></div>` : ''}
    </div>`);
    $$('[data-rm]').forEach(b => b.addEventListener('click', () => { cur = cur.filter(x => x !== b.dataset.rm); keep(); paint(); }));
    $('#cStr').addEventListener('input', e => { $('#cStrV').textContent = Number(e.target.value).toFixed(2); });
    $('[data-act=c-add-refs]').addEventListener('click', () => { keep(); openPicker(ids => { cur = [...new Set([...cur, ...ids])]; paint(); }, { multi: true, selected: [], title: 'Add photos' }); });
    $('[data-act=c-save]').addEventListener('click', save);
    $('[data-act=c-use]')?.addEventListener('click', () => { S.create.character = id; closeSheet(); go('create'); });
    $('[data-act=c-del]')?.addEventListener('click', safe(async () => {
      if (!confirm(`Delete ${c.name}? Their photos stay in your gallery.`)) return;
      await api(`/api/characters/${id}`, { method: 'DELETE' }); S.chars = S.chars.filter(x => x.id !== id); closeSheet(); render(false);
    }));
  };
  const keep = () => { const n = $('#cName'); if (!n) return; c.name = n.value; c.description = $('#cDesc').value; c.trigger = $('#cTrig').value; c.lora = { file: $('#cLora').value, strength: Number($('#cStr').value) }; };
  const save = safe(async () => {
    keep();
    if (!c.name.trim()) return toast('Give your character a name.', true);
    const body = { name: c.name.trim(), description: c.description.trim(), trigger: c.trigger.trim(), lora_file: c.lora?.file || '', lora_strength: c.lora?.strength || 0.85, refs: cur, cover: cur[0] || null };
    const saved = await api(id ? `/api/characters/${id}` : '/api/characters', { method: id ? 'PUT' : 'POST', body });
    S.chars = await api('/api/characters'); tick(18); toast(`${saved.name} saved`, false, true); closeSheet();
    if (S.view === 'create') S.create.character = saved.id;
    render(false);
  });
  paint();
}

/* ---------------- STORY ---------------- */
function storyView() {
  const st = S.stories.find(s => s.id === S.storyId);
  if (st) return storyEditor(st);
  return `
  <div class="hero"><h1>Write it once.<span>Watch it play.</span></h1></div>
  ${S.stories.length ? `<div class="card lg" style="padding:0">${S.stories.map(s => {
    const done = s.shots.filter(x => x.video).length;
    return `<button class="list-row" data-act="open-story" data-id="${s.id}">${icon('clapper')}<div><div>${esc(s.title)}</div><div class="mono muted" style="font-size:12px">${s.shots.length} shots · ${s.aspect}</div></div><span class="num">${done}/${s.shots.length}</span></button>`;
  }).join('')}</div>` : `<div class="empty" style="padding-top:8px">${emptyArt('story')}<p>Paste a short script. Each paragraph becomes a shot.</p></div>`}
  <button class="btn full" data-act="new-story" style="margin-top:16px">${icon('plus')}New story</button>`;
}

function storyEditor(st) {
  const done = st.shots.filter(s => s.video).length;
  const rc = st.aspect === '16:9' ? 'r169' : st.aspect === '1:1' ? 'r11' : '';
  return `
  <div class="row between" style="margin:4px 0 16px">
    <button class="btn ghost small cream" data-act="close-story" style="padding:0 8px 0 0">${icon('back')}Stories</button>
    <button class="icon-btn" data-act="story-settings" aria-label="Story settings">${icon('settings')}</button>
  </div>
  <div class="card lg" style="margin-bottom:12px">
    <div class="row between"><div><div style="font-size:20px;font-weight:500">${esc(st.title)}</div>
      <div class="mono muted" style="font-size:12px">${st.aspect} · ${esc(st.style || 'no style')}</div></div>
      <div class="stat" style="text-align:right"><span class="k">Shots</span><span class="v">${done}/${st.shots.length}</span></div></div>
    <div class="meter" style="margin:12px 0 14px"><i style="width:${st.shots.length ? done / st.shots.length * 100 : 0}%"></i></div>
    <div class="row"><button class="btn small" style="flex:1" data-act="render-all">${icon('play')}Render ${done ? 'rest' : 'all'}</button>
      <button class="btn small cream" style="flex:1" data-act="stitch" ${done ? '' : 'disabled'}>${icon('layers')}Stitch film</button></div>
  </div>
  ${st.final && media(st.final) ? `<div class="card" style="padding:8px;margin-bottom:12px"><div class="viewer" style="margin:0"><video src="${media(st.final)}" controls playsinline></video></div>
    <div class="row between" style="padding:8px 4px 0"><span class="mono muted" style="font-size:12px">Final film</span><a class="btn ghost small" href="${media(st.final)}" download>${icon('download')}Save</a></div></div>` : ''}
  <div class="stack">${st.shots.map((sh, i) => `
    <div class="card shot" data-shot="${sh.id}">
      <div class="frames ${rc}">${sh.video ? thumb(sh.video) : sh.image ? thumb(sh.image) : `<span class="mono">${String(i + 1).padStart(2, '0')}</span>`}</div>
      <div style="min-width:0">
        <div class="row between"><span class="n">SHOT ${String(i + 1).padStart(2, '0')} · ${sh.seconds}s</span><span class="status ${sh.status}">${{ draft: 'draft', rendering: 'rendering', done: 'ready', failed: 'failed' }[sh.status] || sh.status}</span></div>
        <textarea class="input" data-shot-field="prompt" placeholder="${esc(sh.text)}" aria-label="Shot prompt">${esc(sh.prompt)}</textarea>
        <input class="input" data-shot-field="motion" value="${esc(sh.motion || '')}" placeholder="Camera move: slow dolly in" style="margin-top:6px;min-height:40px;font-size:14px;padding:8px 12px" aria-label="Camera motion">
        <div class="tools">
          ${[2, 3, 4, 5].map(n => `<button class="chip ${sh.seconds === n ? 'on' : ''}" data-act="shot-sec" data-v="${n}" style="min-height:32px">${n}s</button>`).join('')}
          <span style="flex:1"></span>
          <button class="icon-btn" data-act="shot-render" aria-label="Render shot">${icon('play')}</button>
          ${sh.image ? `<button class="icon-btn" data-act="shot-redo" aria-label="New keyframe">${icon('shuffle')}</button>` : ''}
          <button class="icon-btn" data-act="shot-del" aria-label="Delete shot">${icon('trash')}</button>
        </div>
      </div>
    </div>`).join('')}
    <button class="card ccard add" data-act="shot-add" style="min-height:72px;grid-auto-flow:column">${icon('plus')}Add shot</button>
  </div>`;
}

const saveShots = safe(async st => { const u = await api(`/api/stories/${st.id}`, { method: 'PUT', body: { shots: st.shots } }); Object.assign(st, u); });

function openStorySheet(st) {
  const s = st || { title: '', script: '', style: 'cinematic, soft film grain, warm faded colors', aspect: '9:16', character: null, seconds: 3 };
  openSheet(`<h3>${st ? 'Story settings' : 'New story'}</h3>
  <div class="stack">
    <label class="field"><span>Title</span><input class="input" id="sTitle" value="${esc(s.title)}" placeholder="The tea house at the end of the road"></label>
    ${st ? '' : `<label class="field"><span>Script · one paragraph per scene</span><textarea class="input" id="sScript" rows="7" placeholder="A caravan reaches Khiva at dusk. Lanterns flicker on.\n\nNodira pours tea for a tired traveller.">${esc(s.script)}</textarea></label>`}
    <label class="field"><span>Look for every shot</span><input class="input" id="sStyle" value="${esc(s.style)}"></label>
    <label class="field"><span>Main character</span><select class="input" id="sChar"><option value="">None</option>${S.chars.map(c => `<option value="${c.id}" ${s.character === c.id ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select></label>
    <div><p class="label">Shape</p><div class="chips" id="sAsp">${['9:16', '16:9', '1:1'].map(r => `<button class="chip ${s.aspect === r ? 'on' : ''}" data-v="${r}"><i class="ratio" style="width:${RATIOS[r][0]}px;height:${RATIOS[r][1]}px"></i>${r}</button>`).join('')}</div></div>
    <button class="btn full" id="sSave">${icon('check')}${st ? 'Save' : 'Make shots'}</button>
    ${st ? `<button class="btn small danger full" id="sDel">${icon('trash')}Delete story</button>` : ''}
  </div>`);
  let aspect = s.aspect;
  $$('#sAsp .chip').forEach(b => b.addEventListener('click', () => { aspect = b.dataset.v; $$('#sAsp .chip').forEach(x => x.classList.toggle('on', x === b)); tick(); }));
  $('#sSave').addEventListener('click', safe(async () => {
    const body = { title: $('#sTitle').value.trim() || 'Untitled story', style: $('#sStyle').value.trim(), character: $('#sChar').value || null, aspect };
    if (st) { const u = await api(`/api/stories/${st.id}`, { method: 'PUT', body }); Object.assign(st, u); }
    else {
      body.script = $('#sScript').value.trim();
      if (!body.script) return toast('Paste a script first.', true);
      const created = await api('/api/stories', { method: 'POST', body }); S.stories.unshift(created); S.storyId = created.id;
      toast(`${created.shots.length} shots ready to edit`, false, true);
    }
    closeSheet(); render(false);
  }));
  $('#sDel')?.addEventListener('click', safe(async () => {
    if (!confirm('Delete this story? Its clips stay in your gallery.')) return;
    await api(`/api/stories/${st.id}`, { method: 'DELETE' }); S.stories = S.stories.filter(x => x.id !== st.id); S.storyId = null; closeSheet(); render(false);
  }));
}

/* ---------------- SETTINGS ---------------- */
function settingsView() {
  const c = S.cfg; if (!c) return '';
  const card = t => {
    const st = tgt(t);
    const pct = st.vram_total ? (1 - st.vram_free / st.vram_total) * 100 : 0;
    return `<div class="card stat">
      <span class="k">${icon(t === 'local' ? 'laptop' : 'cloud').replace('<svg', '<svg style="width:14px;height:14px;vertical-align:-2px"')} ${esc(st.label)}</span>
      <span class="v" style="font-size:16px">${st.online ? esc(st.gpu || 'Online') : st.configured ? 'Offline' : 'Not set'}</span>
      ${st.vram_total ? `<div class="meter"><i style="width:${pct}%"></i></div><span class="mono muted" style="font-size:11px">${(st.vram_free / 2 ** 30).toFixed(1)} / ${(st.vram_total / 2 ** 30).toFixed(1)} GB free</span>` : ''}
    </div>`;
  };
  const modelFields = t => {
    const T = c.targets[t];
    const f = (path, label, val) => `<label class="field"><span>${label}</span><input class="input mono" style="font-size:13px" data-cfg="targets.${t}.${path}" value="${esc(val)}"></label>`;
    return `<details class="card"><summary class="dim" style="cursor:pointer">${esc(T.label)} models</summary><div class="stack" style="margin-top:12px">
      ${f('image.checkpoint', 'Image model', T.image.checkpoint)}
      <label class="field"><span>Image model type</span><select class="input" data-cfg="targets.${t}.image.family"><option ${T.image.family === 'sdxl' ? 'selected' : ''}>sdxl</option><option ${T.image.family === 'flux' ? 'selected' : ''}>flux</option></select></label>
      ${f('image.steps', 'Image steps', T.image.steps)}${f('image.cfg', 'Image CFG', T.image.cfg)}${f('image.sampler', 'Sampler', T.image.sampler)}${f('image.scheduler', 'Scheduler', T.image.scheduler)}
      ${f('video.unet', 'Video model (Wan 2.2)', T.video.unet)}
      <label class="field"><span>Video model format</span><select class="input" data-cfg="targets.${t}.video.loader"><option ${T.video.loader === 'gguf' ? 'selected' : ''}>gguf</option><option ${T.video.loader === 'safetensors' ? 'selected' : ''}>safetensors</option></select></label>
      ${f('video.clip', 'Video text encoder', T.video.clip)}${f('video.vae', 'Video VAE', T.video.vae)}
      ${f('video.width', 'Video short side', T.video.width)}${f('video.height', 'Video long side', T.video.height)}${f('video.steps', 'Video steps', T.video.steps)}${f('video.max_seconds', 'Max seconds', T.video.max_seconds)}
      ${f('upscale_model', 'Upscaler', T.upscale_model)}${f('inpaint_checkpoint', 'Repaint model', T.inpaint_checkpoint)}
    </div></details>`;
  };
  return `
  <div class="bento" style="margin-bottom:16px">${card('local')}${card('cloud')}</div>
  <div class="stack">
    <label class="field"><span>Laptop ComfyUI</span><input class="input mono" style="font-size:14px" data-cfg="targets.local.url" value="${esc(c.targets.local.url)}"></label>
    <label class="field"><span>Rented GPU ComfyUI</span><input class="input mono" style="font-size:14px" data-cfg="targets.cloud.url" value="${esc(c.targets.cloud.url)}" placeholder="https://abc123-8188.proxy.runpod.net"></label>
    <details class="card"><summary class="dim" style="cursor:pointer">RunPod start and stop</summary><div class="stack" style="margin-top:12px">
      <label class="field"><span>API key</span><input class="input mono" style="font-size:14px" data-cfg="runpod.api_key" value="${esc(c.runpod.api_key)}" placeholder="rpa_…" autocomplete="off"></label>
      <label class="field"><span>Pod ID</span><input class="input mono" style="font-size:14px" data-cfg="runpod.pod_id" value="${esc(c.runpod.pod_id)}" placeholder="abc123xyz"></label>
      <p class="hint">With these set, you can wake and stop the GPU from the pill at the top, so you only pay while you render.</p></div></details>
    ${modelFields('local')}${modelFields('cloud')}
    <label class="field"><span>Things to avoid in images</span><textarea class="input" rows="2" data-cfg="negative">${esc(c.negative)}</textarea></label>
    <label class="field"><span>PIN lock ${c.pin ? '<span class="sage">· on</span>' : '<span class="muted">· off</span>'}</span><input class="input mono" type="password" inputmode="numeric" data-cfg="pin" placeholder="${c.pin ? 'Type a new PIN to change' : 'Optional, e.g. 2580'}" autocomplete="new-password"></label>
    <button class="btn full" data-act="save-settings">${icon('check')}Save settings</button>
  </div>`;
}

const saveSettings = safe(async () => {
  const patch = {};
  $$('[data-cfg]').forEach(el => {
    let v = el.value; if (el.dataset.cfg === 'pin' && !v) return;
    if (/^-?\d+(\.\d+)?$/.test(v) && !/url|key|pod_id|pin/.test(el.dataset.cfg)) v = Number(v);
    const keys = el.dataset.cfg.split('.'); let o = patch;
    keys.slice(0, -1).forEach(k => o = o[k] ??= {}); o[keys.at(-1)] = v;
  });
  S.cfg = await api('/api/config', { method: 'POST', body: patch }); loraList = null;
  tick(18); toast('Settings saved', false, true); await refreshStatus(); render(false);
});

/* ---------------- lock ---------------- */
function showLock() {
  $('#view').innerHTML = `<div class="lock-screen">${icon('lock').replace('<svg', '<svg style="width:32px;height:32px;margin:0 auto;color:var(--text-2)"')}
    <div class="hero" style="padding:0"><h1>Welcome back.<span>Enter your PIN.</span></h1></div>
    <input class="input mono" id="pin" type="password" inputmode="numeric" style="text-align:center;font-size:20px;letter-spacing:.3em" autofocus>
    <button class="btn" id="pinGo">Unlock</button></div>`;
  hydrateIcons($('#view')); $('.nav').hidden = true; $('#targetPill').hidden = true;
  const go2 = safe(async () => { await api('/api/login', { method: 'POST', body: { pin: $('#pin').value } }); location.reload(); });
  $('#pinGo').onclick = go2; $('#pin').onkeydown = e => { if (e.key === 'Enter') go2(); };
}

/* ---------------- events ---------------- */
const VIEWS = { create: createView, gallery: galleryView, characters: charactersView, story: storyView, settings: settingsView };
const afterRender = { create: placeSeg, gallery: placeSeg };
window.addEventListener('resize', placeSeg);

document.addEventListener('input', e => {
  const k = e.target.dataset.input;
  if (k) { S.create[k] = Number(e.target.value); const lbl = e.target.parentElement.querySelector('.mono.sage'); if (lbl) lbl.textContent = k === 'seconds' ? `${S.create[k]}s` : `${Math.round(S.create[k] * 100)}%`; }
  if (e.target.id === 'prompt') S.create.prompt = e.target.value;
});
document.addEventListener('change', e => {
  const f = e.target.dataset.shotField; if (!f) return;
  const st = S.stories.find(s => s.id === S.storyId), sh = st?.shots.find(x => x.id === e.target.closest('[data-shot]').dataset.shot);
  if (sh) { sh[f] = e.target.value; saveShots(st); }
});

document.addEventListener('click', e => {
  const el = e.target.closest('[data-act]'); if (!el) return;
  const a = el.dataset.act, id = el.dataset.id, c = S.create;
  if (el.closest('#view, #sheet')) tick(6);
  const st = S.stories.find(s => s.id === S.storyId);
  const shotEl = el.closest('[data-shot]'), shot = shotEl && st?.shots.find(x => x.id === shotEl.dataset.shot);
  switch (a) {
    case 'mode': c.prompt = $('#prompt')?.value ?? c.prompt; c.mode = el.dataset.v; render(false); break;
    case 'set': c.prompt = $('#prompt')?.value ?? c.prompt; c[el.dataset.k] = isNaN(el.dataset.v) || el.dataset.v.includes(':') ? el.dataset.v : Number(el.dataset.v); render(false); break;
    case 'char': c.prompt = $('#prompt')?.value ?? c.prompt; c.character = el.dataset.v || null; render(false); break;
    case 'new-char': c.prompt = $('#prompt')?.value ?? c.prompt; openCharSheet(null); break;
    case 'edit-char': openCharSheet(id); break;
    case 'pick-source':
      if (e.target.closest('[data-act=clear-source]')) return;
      c.prompt = $('#prompt')?.value ?? c.prompt;
      openPicker(([pid]) => { c.mode === 'video' ? c.image = pid : c.source = pid; render(false); });
      break;
    case 'clear-source': e.stopPropagation(); c.prompt = $('#prompt')?.value ?? c.prompt; c.mode === 'video' ? c.image = null : c.source = null; render(false); break;
    case 'generate': generate(); break;
    case 'cancel': safe(() => api(`/api/jobs/${id}/cancel`, { method: 'POST' }))(); break;
    case 'open-media': openMedia(id); break;
    case 'gfilter': S.galleryFilter = el.dataset.v; render(false); break;
    case 'goto': go(el.dataset.v); break;
    case 'upload': uploadFile(); break;
    case 'pick-target':
      S.target = el.dataset.t; localStorage.setItem('target', S.target); loraList = null; paintTarget(); closeSheet(); render(false);
      if (!tgt().online) toast(`${tgt().label} looks offline right now.`, true);
      break;
    case 'pod': safe(async () => { el.disabled = true; await api(`/api/cloud/${el.dataset.a}`, { method: 'POST' }); toast(el.dataset.a === 'start' ? 'Waking the GPU, about a minute' : 'GPU stopped. No more charges.', false, true); setTimeout(loadPod, 2500); setTimeout(refreshStatus, 60000); })(); break;
    case 'save-settings': saveSettings(); break;
    case 'new-story': openStorySheet(); break;
    case 'open-story': S.storyId = id; render(true); break;
    case 'close-story': S.storyId = null; render(true); break;
    case 'story-settings': openStorySheet(st); break;
    case 'render-all': safe(async () => { const j = await api(`/api/stories/${st.id}/render`, { method: 'POST', body: { target: S.target } }); toast(j.length ? `${j.length} shots queued on ${tgt().label}` : 'Every shot is already rendered.'); S.stories = await api('/api/stories'); render(false); })(); break;
    case 'stitch': safe(async () => { await api(`/api/stories/${st.id}/stitch`, { method: 'POST' }); toast('Stitching your film…'); })(); break;
    case 'shot-sec': shot.seconds = Number(el.dataset.v); saveShots(st).then(() => render(false)); break;
    case 'shot-render': case 'shot-redo': safe(async () => { await api(`/api/stories/${st.id}/render`, { method: 'POST', body: { target: S.target, shots: [shot.id], redo_image: a === 'shot-redo' } }); shot.status = 'rendering'; toast('Shot queued'); render(false); })(); break;
    case 'shot-del': if (confirm('Delete this shot?')) { st.shots = st.shots.filter(x => x !== shot); saveShots(st).then(() => render(false)); } break;
    case 'shot-add': st.shots.push({ id: Math.random().toString(36).slice(2, 10), text: 'New shot', prompt: '', motion: '', character: st.character, seconds: 3, image: null, video: null, status: 'draft' }); saveShots(st).then(() => render(false)); break;
    default: if (a.startsWith('m-')) mediaAction(a.slice(2), id);
  }
});

/* ---------------- boot ---------------- */
(async function boot() {
  hydrateIcons();
  const ping = await fetch('/api/ping').then(r => r.json()).catch(() => null);
  await loadAll();
  if (!S.cfg) return;  // locked or offline
  $$('.nav button').forEach(b => b.classList.toggle('active', b.dataset.view === S.view));
  render(true); paintTarget(); refreshStatus(); connectJobs();
  setInterval(refreshStatus, 30000);
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
})();
