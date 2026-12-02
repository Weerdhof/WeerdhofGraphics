// KNLTB NK Tennis 2026: programma graphics (1920x1080, transparent overlay or with the blue screen background).
// Geometry, colours and the fixed artwork come from NKTennis-Graphics.psd (assets/knltb/*). The text is drawn here, so every
// name, time and category can be filled in. The PSD uses Proxima Nova Extra Condensed; Barlow Condensed (open licence) is
// squeezed to the same widths (the SCALE_* factors were measured against the PSD).
(() => {
  'use strict';

  // ---------- Geometry (canvas px, from the PSD) ----------
  const W = 1920, H = 1080;
  const CARD_TOPS = [45, 304, 562, 821];        // top edge of the four programme cards
  const CARD_X = 971, CARD_CX = 1286;           // card artwork starts at x=971; its centre line is x=1286
  const NAME_L = 1007, NAME_R = 1565, NAME_MAX = 244;
  const ART = {                                   // fixed artwork: file, x, y (top-left on the canvas)
    deco: ['prog_deco', 860, 667], card: ['prog_card', CARD_X, 0], vs: ['prog_vs', 1261, 0], title: ['prog_title', 215, 425],
    logo: ['logo_tv', 1639, 73], bg: ['bg_screen.jpg', 0, 0],
  };
  const COURTS = {
    centrecourt: ['court_centrecourt', 578, 539, 'Centrecourt'],
    court1: ['court_court1', 691, 539, 'Court 1'],
    rolstoelarena: ['court_rolstoelarena', 537, 539, 'Rolstoel Arena'],
  };
  const SCALE = { bold: 0.945, light: 0.897, title: 0.885 };   // horizontal squeeze of Barlow Condensed to match Proxima Nova ExCn

  // ---------- Fonts ----------
  const FONT_FILES = [
    ['NKCond', 'assets/knltb/fonts/BarlowCondensed-Light.ttf', '300'],
    ['NKCond', 'assets/knltb/fonts/BarlowCondensed-Bold.ttf', '700'],
    ['NKCond', 'assets/knltb/fonts/BarlowCondensed-ExtraBold.ttf', '800'],
  ];
  const fontsReady = Promise.all(FONT_FILES.map(([fam, url, w]) => new FontFace(fam, `url(${url})`, { weight: w }).load().then(f => document.fonts.add(f)).catch(() => {})));

  // ---------- Images ----------
  const imgCache = new Map();
  function loadImg(file) {
    const src = 'assets/knltb/' + (/\.\w+$/.test(file) ? file : file + '.png');
    if (imgCache.has(src)) return imgCache.get(src);
    const p = new Promise(res => { const im = new Image(); im.onload = () => res(im); im.onerror = () => res(null); im.src = src; });
    imgCache.set(src, p);
    return p;
  }

  // ---------- Options ----------
  const TOPS = [['aanvang', 'Aanvang om …'], ['gevolgd', 'Gevolgd door'], ['nietvoor', 'Niet voor … uur'], ['gevolgdniet', 'Gevolgd door (niet voor …)'], ['eigen', 'Eigen tekst'], ['geen', 'Geen tekst']];
  const CATS = ['HE', 'DE', 'HD', 'DD', 'GD', 'G-TENNIS', 'ROLSTOEL HE', 'ROLSTOEL DE', 'ROLSTOEL DD', 'QUAD'];
  const ROUNDS = ['POULE', '1/8 FINALE', 'KWARTFINALE', 'HALVE FINALE', 'TROOSTFINALE', 'FINALE'];
  const topText = (c) => {
    const t = (c.time || '').trim();
    switch (c.top) {
      case 'aanvang': return `Aanvang om ${t}`;
      case 'gevolgd': return 'Gevolgd door';
      case 'nietvoor': return `Niet voor ${t} uur`;
      case 'gevolgdniet': return `Gevolgd door (Niet voor ${t})`;
      case 'eigen': return c.topText || '';
      default: return '';
    }
  };
  const catLine = (d, c) => [d.event, [c.cat, c.round].filter(Boolean).join(' ')].filter(s => s && s.trim()).join(' - ').toUpperCase();

  function newCard(i) {
    const base = { on: true, mode: 'spelers', top: i === 0 ? 'aanvang' : 'gevolgd', time: i === 0 ? '10:00' : '16:00', topText: '', a1: '', a2: '', b1: '', b2: '', title: '', cat: 'HE', round: 'KWARTFINALE' };
    return base;
  }
  function defaults(slot) {
    const cards = [0, 1, 2, 3].map(newCard);
    Object.assign(cards[0], { cat: 'HD', a1: 'Tallon Griekspoor', a2: 'Botic v/d Zandschulp', b1: 'Tom Enthoven', b2: 'Tom v/d Weerdhof', title: 'Halve finale #1' });
    Object.assign(cards[1], { a1: 'Botic v/d Zandschulp', b1: 'Tom v/d Weerdhof', title: 'Halve finale #2' });
    Object.assign(cards[2], { top: 'nietvoor', a1: 'Tallon Griekspoor', b1: 'Tom Enthoven', title: 'Halve finale #2' });
    Object.assign(cards[3], { cat: 'G-TENNIS', round: 'FINALE', a1: 'Johan Braber', b1: 'Herman v/d Brink', title: 'Halve finale #2' });
    return { v: 1, title: 'PROGRAMMA', court: (SLOT_DEFS[(slot || 1) - 1] || SLOT_DEFS[0])[0], courtText: '', event: 'NK TENNIS 2026', bg: 'transparent', deco: true, tvLogo: true, cards };
  }

  // the matches that are switched on, in order: they fill the card positions from the top
  const active = (d) => d.cards.filter(c => c.on !== false).slice(0, 4);

  // ---------- Drawing ----------
  // text squeezed horizontally by `sx` (and further to fit maxW), anchored left / centre / right at x
  function drawText(ctx, str, x, y, o) {
    if (!str) return;
    ctx.save();
    ctx.font = `${o.weight || 700} ${o.size}px NKCond, "Barlow Condensed", "Arial Narrow", sans-serif`;
    ctx.fillStyle = o.color || '#fff'; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    const w = ctx.measureText(str).width * o.sx;
    let sx = o.sx; if (o.maxW && w > o.maxW) sx *= o.maxW / w;
    const wd = ctx.measureText(str).width * sx;
    const left = o.align === 'center' ? x - wd / 2 : o.align === 'right' ? x - wd : x;
    ctx.translate(left, y); ctx.scale(sx, 1);
    if (o.shadow) { ctx.shadowColor = o.shadow.c; ctx.shadowBlur = o.shadow.b; ctx.shadowOffsetX = o.shadow.x; ctx.shadowOffsetY = o.shadow.y; }
    ctx.fillText(str, 0, 0);
    ctx.restore();
  }

  async function drawCard(ctx, d, c, i) {
    const top = CARD_TOPS[i], card = await loadImg(ART.card[0]), vs = await loadImg(ART.vs[0]);
    if (card) ctx.drawImage(card, CARD_X, top);
    const tt = topText(c);
    drawText(ctx, tt, CARD_CX, top + 41.5, { size: 29.1, weight: 700, sx: SCALE.bold, align: 'center', maxW: 590 });
    drawText(ctx, catLine(d, c), CARD_CX, top + 193, { size: 29.1, weight: 300, sx: SCALE.light, align: 'center', maxW: 590 });
    if (c.mode === 'titel') {
      drawText(ctx, (c.title || '').toUpperCase(), CARD_CX + 4, top + 136, { size: 76, weight: 700, sx: SCALE.title, align: 'center', maxW: 590 });
      return;
    }
    if (vs) ctx.drawImage(vs, ART.vs[1], top + 83);
    const lines = (p1, p2) => { const a = (p1 || '').trim().toUpperCase(), b = (p2 || '').trim().toUpperCase(); return a && b ? [a, '&', b] : [a || b]; };
    const put = (ls, x, align) => {
      const base = ls.length === 3 ? [90.7, 120.7, 150.7] : [120.7];
      ls.forEach((s, k) => s && drawText(ctx, s, x, top + base[k], { size: 30.1, weight: 700, sx: SCALE.bold, align, maxW: NAME_MAX }));
    };
    put(lines(c.a1, c.a2), NAME_L, 'left');
    put(lines(c.b1, c.b2), NAME_R, 'right');
  }

  // "PROGRAMMA" (own title) and an own court name in the style of the PSD: white letters with the blue edge
  function drawTitleText(ctx, str, right, baseline, size, weight, sx, maxW) {
    drawText(ctx, str, right + 6, baseline + 6, { size, weight, sx, align: 'right', maxW, color: '#1b3290' });
    drawText(ctx, str, right, baseline, { size, weight, sx, align: 'right', maxW, color: '#ffffff', shadow: { c: 'rgba(255,255,255,.35)', b: 14, x: 0, y: 0 } });
  }

  async function renderTo(ctx, d) {
    await fontsReady;
    ctx.clearRect(0, 0, W, H);
    if (d.bg === 'scherm') { const bg = await loadImg(ART.bg[0]); if (bg) ctx.drawImage(bg, 0, 0, W, H); }
    if (d.deco) { const im = await loadImg(ART.deco[0]); if (im) ctx.drawImage(im, ART.deco[1], ART.deco[2]); }
    // title and court
    if ((d.title || '').trim().toUpperCase() === 'PROGRAMMA') { const im = await loadImg(ART.title[0]); if (im) ctx.drawImage(im, ART.title[1], ART.title[2]); }
    else drawTitleText(ctx, (d.title || '').toUpperCase(), 846, 517, 131, 800, 0.9, 631);
    if (d.court === 'eigen') { if ((d.courtText || '').trim()) drawTitleText(ctx, d.courtText.trim().toUpperCase(), 844, 579, 57, 700, 0.9, 520); }
    else if (COURTS[d.court]) { const [f, x, y] = COURTS[d.court], im = await loadImg(f); if (im) ctx.drawImage(im, x, y); }
    const act = active(d);
    for (let i = 0; i < act.length; i++) await drawCard(ctx, d, act[i], i);
    if (d.tvLogo) { const im = await loadImg(ART.logo[0]); if (im) ctx.drawImage(im, ART.logo[1], ART.logo[2]); }
  }

  // ---------- State ----------
  // two storage places per court (e.g. the first and the second programme of a court); a new one starts on its own court
  const SLOT_DEFS = [['centrecourt', 1], ['centrecourt', 2], ['court1', 1], ['court1', 2], ['rolstoelarena', 1], ['rolstoelarena', 2]];
  const SLOTS = SLOT_DEFS.length;
  const cur = { slot: 1, data: null, loaded: false };
  let renderTimer = 0, saveTimer = 0, lastSaved = '';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const enc = encodeURIComponent;
  const keyOf = () => `nk:programma:s${cur.slot}`;
  const snapshot = () => JSON.stringify({ kind: 'nk-programma', v: 1, data: cur.data });
  const canvas = () => $('nkCanvas');
  const slug = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

  let rendering = false, again = false;
  async function render() {
    if (!cur.data) return;
    if (rendering) { again = true; return; }
    rendering = true;
    try { await renderTo(canvas().getContext('2d'), cur.data); mirror(); } finally { rendering = false; }
    if (again) { again = false; render(); }
  }
  const scheduleRender = () => { clearTimeout(renderTimer); renderTimer = setTimeout(render, 30); };

  function setSave(state) {
    const el = $('nkSave'); if (!el) return;
    const ds = $('nkDSave'); if (ds) ds.textContent = { saving: 'Opslaan…', saved: '✓ Opgeslagen', error: '✗ Opslaan mislukt', pending: 'Wijzigingen…' }[state] || '';
    el.dataset.state = state;
    el.textContent = { saving: 'Opslaan…', saved: '✓ Opgeslagen op de server', error: '✗ Opslaan mislukt', loading: 'Laden…', pending: 'Wijzigingen…', idle: '' }[state] || '';
  }
  function scheduleSave() { if (!cur.loaded) return; setSave('pending'); clearTimeout(saveTimer); saveTimer = setTimeout(flushSave, 800); }
  function flushSave() {
    clearTimeout(saveTimer); saveTimer = 0;
    if (!cur.loaded) return Promise.resolve();
    const json = snapshot(); if (json === lastSaved) return Promise.resolve();
    const k = keyOf(); lastSaved = json; setSave('saving');
    return fetch('/api/item?key=' + enc(k), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: json })
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); if (k === keyOf()) setSave('saved'); })
      .catch(() => { lastSaved = ''; setSave('error'); });
  }
  window.addEventListener('pagehide', () => { if (cur.loaded && snapshot() !== lastSaved) fetch('/api/item?key=' + enc(keyOf()), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: snapshot(), keepalive: true }).catch(() => {}); });

  async function loadItem() {
    cur.loaded = false; cur.data = null; lastSaved = ''; setSave('loading');
    const k = keyOf(); let data = null;
    try { const r = await fetch('/api/item?key=' + enc(k), { cache: 'no-store' }); if (r.ok) { const j = await r.json(); if (j && j.data) data = j.data; } } catch (e) { /* offline: start fresh */ }
    if (k !== keyOf()) return;
    const base = defaults(cur.slot);
    cur.data = Object.assign(base, data || {});
    cur.data.cards = base.cards.map((b, i) => Object.assign(b, ((data && data.cards) || [])[i] || {}));   // a saved item may have fewer fields
    if (data && data.count != null) { cur.data.cards.forEach((c, i) => { if (!(data.cards && data.cards[i] && data.cards[i].on != null)) c.on = i < data.count; }); delete cur.data.count; }
    cur.loaded = true; lastSaved = data ? snapshot() : ''; setSave(data ? 'saved' : 'idle');
    buildControls(); scheduleRender(); if (modalOpen) buildModal();
  }

  // ---------- Controls ----------
  // The side panel holds the settings of the page. The matches themselves are filled in in a large pop-up (one card per match, all
  // visible at once, with a live preview next to it), so there is no scrolling through a long form.
  const sel = (opts, v, attrs) => `<select ${attrs}>${opts.map(([k, l]) => `<option value="${esc(k)}"${k === v ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  function slotLabel(n) {
    const [court, k] = SLOT_DEFS[n - 1] || SLOT_DEFS[0];
    let l = ''; try { l = (JSON.parse(localStorage.getItem('nk-slot-labels') || '{}'))[n] || ''; } catch (e) { /* ignore */ }
    return `${COURTS[court][3]} · ${k}${l ? ' — ' + l : ''}`;
  }
  function saveSlotLabel() {
    const d = cur.data; if (!d) return;
    const court = d.court === 'eigen' ? d.courtText : (COURTS[d.court] ? COURTS[d.court][3] : '');
    try { const m = JSON.parse(localStorage.getItem('nk-slot-labels') || '{}'); m[cur.slot] = [(active(d)[0] || {}).cat, SLOT_DEFS[cur.slot - 1] && d.court !== SLOT_DEFS[cur.slot - 1][0] ? court : ''].filter(Boolean).join(' · '); localStorage.setItem('nk-slot-labels', JSON.stringify(m)); } catch (e) { /* ignore */ }
    const opt = document.querySelector(`#nkSlot option[value="${cur.slot}"]`); if (opt) opt.textContent = slotLabel(cur.slot);
  }
  const COURT_OPTS = () => [...Object.entries(COURTS).map(([k, v]) => [k, v[3]]), ['eigen', 'Andere baan…'], ['geen', 'Geen baan']];
  const names = (a, b) => [a, b].filter(x => x && x.trim()).join(' & ');
  const cardSummary = (c) => (c.mode === 'titel' ? (c.title || '').toUpperCase() || '—' : (names(c.a1, c.a2) || '—') + '  vs  ' + (names(c.b1, c.b2) || '—'));
  const cardMeta = (d, c) => [topText(c), catLine(d, c).replace(/^.* - /, '')].filter(Boolean).join(' · ');
  function summaryHtml(d) {
    return d.cards.map((c, i) => `<div class="nk-sumrow${c.on === false ? ' off' : ''}"><b>${i + 1}</b><span><em>${esc(cardSummary(c))}</em><small>${c.on === false ? 'Uit: staat niet op de afbeelding' : esc(cardMeta(d, c))}</small></span></div>`).join('');
  }
  function buildControls() {
    const box = $('nkControls'); if (!box || !cur.data) return;
    const d = cur.data;
    const courtOpts = COURT_OPTS();
    box.innerHTML = `<div class="panel-step"><div class="panel-step-title"><span class="step-num">1</span> Programma</div>
      <div class="field"><label for="nkSlot">Opslagplek (twee per baan)</label>${sel(Array.from({ length: SLOTS }, (_, i) => [String(i + 1), slotLabel(i + 1)]), String(cur.slot), 'id="nkSlot"')}</div>
      <div class="field"><label for="nkCourt">Baan</label>${sel(courtOpts, d.court, 'id="nkCourt"')}
        ${d.court === 'eigen' ? `<input type="text" id="nkCourtText" value="${esc(d.courtText)}" placeholder="bv. Court 2" style="margin-top:6px">` : ''}</div>
      <div class="field"><label for="nkTitle">Titel links</label><input type="text" id="nkTitle" value="${esc(d.title)}"></div>
</div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">2</span> Wedstrijden</div>
      <button class="btn btn-primary nk-open" id="nkOpenForm" type="button">✎ Wedstrijden invullen</button>
      <div class="nk-sumlist" id="nkSumList">${summaryHtml(d)}</div></div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">3</span> Opmaak</div>
      <div class="field"><label>Achtergrond</label><div class="mode-tabs mode-tabs-compact" id="nkBg"><button type="button" class="mode-tab${d.bg === 'transparent' ? ' active' : ''}" data-b="transparent">Transparant (overlay)</button><button type="button" class="mode-tab${d.bg === 'scherm' ? ' active' : ''}" data-b="scherm">Blauw scherm</button></div></div>
      <label class="hnl-check"><input type="checkbox" id="nkDeco"${d.deco ? ' checked' : ''}> Cirkels (decoratie) tonen</label>
      <label class="hnl-check"><input type="checkbox" id="nkLogo"${d.tvLogo ? ' checked' : ''}> KNLTB TV-logo rechtsboven</label></div>
      <div class="panel-step panel-step-last"><div class="panel-step-title"><span class="step-num">4</span> Exporteren</div>
      <div class="field"><label>Formaat</label><div class="mode-tabs mode-tabs-compact" id="nkFmt"><button type="button" class="mode-tab${exportFmt === 'png' ? ' active' : ''}" data-f="png">PNG</button><button type="button" class="mode-tab${exportFmt === 'jpeg' ? ' active' : ''}" data-f="jpeg">JPG</button></div>
      <p class="hint">PNG houdt de transparantie vast, voor over de livestream. JPG kan alleen met de blauwe achtergrond.</p></div>
      <button class="btn btn-primary" id="nkExport" type="button">Exporteer deze afbeelding</button>
      <p class="save-status" id="nkStatus" hidden></p></div>`;
    bind();
  }
  function refreshSummary() { const el = $('nkSumList'); if (el && cur.data) el.innerHTML = summaryHtml(cur.data); }
  function bind() {
    const d = cur.data;
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    const set = (patch, rebuild) => { Object.assign(d, patch); scheduleRender(); scheduleSave(); saveSlotLabel(); if (rebuild) buildControls(); };
    on('nkSlot', 'change', (e) => { flushSave().then(() => { cur.slot = parseInt(e.target.value, 10); loadItem(); }); });
    on('nkCourt', 'change', (e) => set({ court: e.target.value }, true));
    on('nkCourtText', 'input', (e) => set({ courtText: e.target.value }));
    on('nkTitle', 'input', (e) => set({ title: e.target.value }));
    on('nkOpenForm', 'click', openModal);
    document.querySelectorAll('#nkBg [data-b]').forEach(b => b.addEventListener('click', () => set({ bg: b.dataset.b }, true)));
    on('nkDeco', 'change', (e) => set({ deco: e.target.checked }));
    on('nkLogo', 'change', (e) => set({ tvLogo: e.target.checked }));
    document.querySelectorAll('#nkFmt [data-f]').forEach(b => b.addEventListener('click', () => { exportFmt = b.dataset.f; if (exportFmt === 'jpeg' && d.bg !== 'scherm') set({ bg: 'scherm' }, true); else buildControls(); }));
    on('nkExport', 'click', exportImage);
  }

  // ---------- The pop-up form ----------
  let modalOpen = false;
  function cardHtml(d, c, i) {
    const spel = c.mode !== 'titel', timeNeeded = ['aanvang', 'nietvoor', 'gevolgdniet'].includes(c.top);
    const on = c.on !== false;
    return `<section class="nk-mcard${on ? '' : ' off'}" data-i="${i}">
      <header><label class="nk-onoff"><input type="checkbox" class="nk-on" data-i="${i}"${on ? ' checked' : ''}><b>Wedstrijd ${i + 1}</b></label><div class="mode-tabs mode-tabs-compact nk-mode" data-i="${i}"><button type="button" class="mode-tab${spel ? ' active' : ''}" data-m="spelers">Met spelers</button><button type="button" class="mode-tab${spel ? '' : ' active'}" data-m="titel">Alleen titel</button></div></header>
      <div class="nk-row"><label>Bovenste balk</label><div class="nk-two">${sel(TOPS, c.top, `class="nk-in" data-i="${i}" data-k="top"`)}<input type="text" class="nk-in" data-i="${i}" data-k="time" value="${esc(c.time)}" placeholder="16:00"${timeNeeded ? '' : ' disabled'}></div>
        ${c.top === 'eigen' ? `<input type="text" class="nk-in" data-i="${i}" data-k="topText" value="${esc(c.topText)}" placeholder="bv. Aanvang om 10:00 uur">` : ''}</div>
      ${spel ? `<div class="nk-row"><label>Links</label><div class="nk-two"><input type="text" class="nk-in" data-i="${i}" data-k="a1" value="${esc(c.a1)}" placeholder="Speler 1"><input type="text" class="nk-in" data-i="${i}" data-k="a2" value="${esc(c.a2)}" placeholder="Speler 2 (dubbel)"></div></div>
      <div class="nk-row"><label>Rechts</label><div class="nk-two"><input type="text" class="nk-in" data-i="${i}" data-k="b1" value="${esc(c.b1)}" placeholder="Speler 1"><input type="text" class="nk-in" data-i="${i}" data-k="b2" value="${esc(c.b2)}" placeholder="Speler 2 (dubbel)"></div></div>`
      : `<div class="nk-row"><label>Titel</label><input type="text" class="nk-in" data-i="${i}" data-k="title" value="${esc(c.title)}" placeholder="bv. Halve finale #1"></div>`}
      <div class="nk-row"><label>Categorie en ronde</label><div class="nk-two"><input type="text" class="nk-in" data-i="${i}" data-k="cat" list="nkCats" value="${esc(c.cat)}" placeholder="HE"><input type="text" class="nk-in" data-i="${i}" data-k="round" list="nkRounds" value="${esc(c.round)}" placeholder="KWARTFINALE"></div></div>
    </section>`;
  }
  function ensureModal() {
    let m = $('nkModal'); if (m) return m;
    m = document.createElement('div'); m.id = 'nkModal'; m.className = 'nk-modal'; m.hidden = true;
    m.innerHTML = `<div class="nk-dialog" role="dialog" aria-modal="true" aria-label="Wedstrijden invullen">
      <header class="nk-dhead"><strong>Wedstrijden invullen</strong><span class="nk-dsave" id="nkDSave"></span><button class="btn btn-primary" id="nkClose" type="button">Klaar</button></header>
      <div class="nk-dbody"><div class="nk-dform" id="nkDForm"></div>
        <aside class="nk-dside"><canvas id="nkModalPreview" width="960" height="540"></canvas>
          <div class="field"><label>Baan</label><select id="nkMCourt"></select><input type="text" id="nkMCourtText" placeholder="bv. Court 2" style="margin-top:8px"></div>
          <div class="field"><label>Alle wedstrijden</label><div class="mode-tabs mode-tabs-compact" id="nkAllMode"><button type="button" class="mode-tab" data-m="spelers">Met spelers</button><button type="button" class="mode-tab" data-m="titel">Alleen titel</button></div></div>
          <div class="field"><label>Evenement (onderste regel)</label><input type="text" id="nkEvent"></div>
          <button class="btn btn-link" id="nkCopyCat" type="button">↧ Categorie en ronde van de eerste aangevinkte wedstrijd naar alle wedstrijden</button>
          <p class="hint">Een dubbel met twee spelers komt op drie regels (speler, &amp;, speler). Lange namen worden vanzelf smaller. Esc sluit dit venster.</p></aside></div></div>
      <datalist id="nkCats">${CATS.map(c => `<option value="${esc(c)}"></option>`).join('')}</datalist><datalist id="nkRounds">${ROUNDS.map(c => `<option value="${esc(c)}"></option>`).join('')}</datalist>`;
    document.body.appendChild(m);
    m.addEventListener('mousedown', (e) => { if (e.target === m) closeModal(); });
    document.addEventListener('keydown', (e) => { if (modalOpen && e.key === 'Escape') closeModal(); });
    $('nkClose').addEventListener('click', closeModal);
    return m;
  }
  function buildModal() {
    const d = cur.data, form = $('nkDForm'); if (!d || !form) return;
    const scroll = form.scrollTop;
    form.innerHTML = d.cards.map((c, i) => cardHtml(d, c, i)).join('');
    form.scrollTop = scroll;
    $('nkEvent').value = d.event;
    const cs = $('nkMCourt'); cs.innerHTML = COURT_OPTS().map(([k, l]) => `<option value="${esc(k)}"${k === d.court ? ' selected' : ''}>${esc(l)}</option>`).join('');
    $('nkMCourtText').value = d.courtText || ''; $('nkMCourtText').hidden = d.court !== 'eigen';
    bindModal();
    mirror();
  }
  function bindModal() {
    const d = cur.data;
    document.querySelectorAll('#nkDForm .nk-in').forEach(el => {
      el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => {
        d.cards[+el.dataset.i][el.dataset.k] = el.value;
        scheduleRender(); scheduleSave(); saveSlotLabel(); refreshSummary();
        if (el.dataset.k === 'top') buildModal();      // the time / own-text fields depend on it
      });
    });
    document.querySelectorAll('#nkDForm .nk-on').forEach(el => el.addEventListener('change', () => {
      d.cards[+el.dataset.i].on = el.checked; el.closest('.nk-mcard').classList.toggle('off', !el.checked);
      scheduleRender(); scheduleSave(); saveSlotLabel(); refreshSummary();
    }));
    document.querySelectorAll('#nkDForm .nk-mode').forEach(box => box.querySelectorAll('[data-m]').forEach(b => b.addEventListener('click', () => {
      d.cards[+box.dataset.i].mode = b.dataset.m; scheduleRender(); scheduleSave(); refreshSummary(); buildModal();
    })));
    $('nkMCourt').onchange = (e) => { d.court = e.target.value; $('nkMCourtText').hidden = d.court !== 'eigen'; scheduleRender(); scheduleSave(); saveSlotLabel(); buildControls(); };
    $('nkMCourtText').oninput = (e) => { d.courtText = e.target.value; const t = $('nkCourtText'); if (t) t.value = e.target.value; scheduleRender(); scheduleSave(); saveSlotLabel(); };
    $('nkEvent').oninput = (e) => { d.event = e.target.value; scheduleRender(); scheduleSave(); refreshSummary(); };
    document.querySelectorAll('#nkAllMode [data-m]').forEach(b => { b.onclick = () => { d.cards.forEach(c => { c.mode = b.dataset.m; }); scheduleRender(); scheduleSave(); refreshSummary(); buildModal(); }; });
    $('nkCopyCat').onclick = () => { const c = active(d)[0] || d.cards[0]; d.cards.forEach(x => { x.cat = c.cat; x.round = c.round; }); scheduleRender(); scheduleSave(); refreshSummary(); buildModal(); };
  }
  function openModal() {
    if (!cur.data) return;
    const m = ensureModal(); m.hidden = false; modalOpen = true; document.body.classList.add('nk-modal-open');
    buildModal();
    const first = document.querySelector('#nkDForm .nk-in:not([disabled])'); if (first) first.focus();
  }
  function closeModal() {
    const m = $('nkModal'); if (m) m.hidden = true; modalOpen = false; document.body.classList.remove('nk-modal-open');
    flushSave(); refreshSummary();
  }
  function mirror() {   // the live preview inside the pop-up
    const pv = $('nkModalPreview'); if (!modalOpen || !pv) return;
    const c = pv.getContext('2d'); c.clearRect(0, 0, pv.width, pv.height); c.drawImage(canvas(), 0, 0, pv.width, pv.height);
  }

  // ---------- Export ----------
  let exportFmt = 'png';
  const status = (t) => { const el = $('nkStatus'); if (el) { el.textContent = t; el.hidden = !t; } };
  function fileName() {
    const d = cur.data, court = d.court === 'eigen' ? slug(d.courtText) : d.court === 'geen' ? '' : (COURTS[d.court] ? slug(COURTS[d.court][3]) : '');
    const kind = active(d).length && active(d).every(c => c.mode === 'titel') ? 'playoffs' : 'programma';
    return ['KNLTB_NK-tennis', kind, court, 'deel' + ((SLOT_DEFS[cur.slot - 1] || [0, cur.slot])[1])].filter(Boolean).join('_');
  }
  async function exportImage() {
    flushSave();
    const d = cur.data, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    await renderTo(cv.getContext('2d'), d);
    const fmt = exportFmt === 'jpeg' && d.bg === 'scherm' ? 'jpeg' : 'png';
    const blob = await new Promise(res => cv.toBlob(res, fmt === 'jpeg' ? 'image/jpeg' : 'image/png', 0.95));
    const name = `${fileName()}.${fmt === 'jpeg' ? 'jpg' : 'png'}`;
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
    try { const r = await fetch('/api/export?name=' + enc(name), { method: 'PUT', headers: { 'Content-Type': blob.type }, body: blob }); const j = r.ok ? await r.json() : null; status(j ? `✓ Gedownload en op de server: ${j.path}` : '✓ Gedownload'); }
    catch (e) { status('✓ Gedownload (opslaan op de server mislukte)'); }
  }

  // ---------- Public API (used by the home menu in script.js) ----------
  window.NK = {
    NAMES: { programma: 'NK Tennis · Programma' },
    open(kind) {
      cur.slot = 1;
      $('nkTitle2').textContent = 'NK Tennis · Programma';
      $('nkControls').innerHTML = '';
      loadItem();
    },
    close() { return flushSave(); },
  };
})();
