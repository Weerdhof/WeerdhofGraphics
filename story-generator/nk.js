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
  // Head to head (line-up), measured in the PSD (HEAD2HEAD > LINE-UP enkel / dubbel). No photos: a card is one picture (frame, glow and the orange
  // name bar). The right-hand card is the same picture mirrored, so its glow also comes from the middle. Index of a player: 0 left, 1 right,
  // and in a double 2 and 3 are the partners underneath.
  const H2H = {
    card: ['h2h2_card', 584, 260], vs: 'h2h2_vs', logo: ['h2h_logo', 857, 968],
    circles: ['h2h2_circles', 930, 691],
    cardX: [335, 999],
    enkel: { tops: [451, 451], vs: [896, 537, 129, 122], titleBase: 403 },
    dubbel: { tops: [297, 297, 567, 567], vs: [874, 486, 173, 164], titleBase: 249 },
    nameCx: [627.5, 1291.5], nameBase: 49, nameSize: 43.5, nameSx: 0.915, nameMax: 540,
    labX: [642, 1288], valX: [674, 1320], statBase: [115, 161.5, 208], statSize: 34.8, labSx: 1.139, valSx: 1.118, labMax: 296, edge: 16,
    titleCx: 958, titleSize: 91, titleSx: 0.936, titleMax: 1240,
  };
  const STAT_KEYS = ['age', 'rank', 'result'];
  const SCALE = { bold: 0.945, light: 0.897, title: 0.885 };   // horizontal squeeze of Barlow Condensed to match Proxima Nova ExCn

  // ---------- Fonts ----------
  const FONT_FILES = [
    ['NKCond', 'assets/knltb/fonts/BarlowCondensed-Light.ttf', '300'],
    ['NKCond', 'assets/knltb/fonts/BarlowCondensed-Medium.ttf', '500'],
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
  const topText = (c, asTop) => {
    const t = (c.time || '').trim();
    switch (c.top) {
      case 'aanvang': return `Aanvang om ${t}`;
      case 'gevolgd': return asTop ? 'Volgende wedstrijd' : 'Gevolgd door';   // the top card of a version has nothing before it: "Volgende wedstrijd" (display only)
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
    return { v: 1, title: 'PROGRAMMA', day: '', court: (SLOT_DEFS[(slot || 1) - 1] || SLOT_DEFS[0])[0], courtText: '', event: 'NK TENNIS 2026', bg: 'transparent', deco: true, tvLogo: true, cards };
  }

  // the matches that are switched on, in order. The list is unlimited; one image shows at most 4 of them.
  // Version N starts at match N and shows up to 4 matches, so a day of 6 matches gives 6 versions (4, 4, 4, 3, 2, 1 cards).
  const active = (d) => d.cards.filter(c => c.on !== false);
  const verCount = (d) => Math.max(1, active(d).length);
  const verCards = (d, v) => active(d).slice(v - 1, v - 1 + 4);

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
    const tt = topText(c, i === 0);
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

  async function renderProg(ctx, d, ver) {
    await fontsReady;
    ctx.clearRect(0, 0, W, H);
    if (d.bg === 'scherm') { const bg = await loadImg(ART.bg[0]); if (bg) ctx.drawImage(bg, 0, 0, W, H); }
    if (d.deco) { const im = await loadImg(ART.deco[0]); if (im) ctx.drawImage(im, ART.deco[1], ART.deco[2]); }
    // title and court
    if ((d.title || '').trim().toUpperCase() === 'PROGRAMMA') { const im = await loadImg(ART.title[0]); if (im) ctx.drawImage(im, ART.title[1], ART.title[2]); }
    else drawTitleText(ctx, (d.title || '').toUpperCase(), 846, 517, 131, 800, 0.9, 631);
    if (d.court === 'eigen') { if ((d.courtText || '').trim()) drawTitleText(ctx, d.courtText.trim().toUpperCase(), 844, 579, 57, 700, 0.9, 520); }
    else if (COURTS[d.court]) { const [f, x, y] = COURTS[d.court], im = await loadImg(f); if (im) ctx.drawImage(im, x, y); }
    const act = verCards(d, ver || 1);
    for (let i = 0; i < act.length; i++) await drawCard(ctx, d, act[i], i);
    if (d.tvLogo) { const im = await loadImg(ART.logo[0]); if (im) ctx.drawImage(im, ART.logo[1], ART.logo[2]); }
  }

  // ---------- Head to head ----------
  function defaultsH2h() {
    const pl = (name, age, rank, result) => ({ name, age, rank, result, pid: '' });
    return { v: 2, kind: 'h2h', format: 'enkel', head: 'VOLGENDE WEDSTRIJD', round: 'KWARTFINALE', bg: 'transparent',
      labels: { age: 'Leeftijd:', rank: 'KNLTB-Ranglijst:', result: 'Resultaat NK 2025:' },
      players: [pl('Bert', '57 jaar', '#4', '2e'), pl('Ernie', '57 jaar', '#1', '1e')] };
  }
  const isDuo = (d) => d.format === 'dubbel';
  const blankPlayer = () => ({ name: '', age: '', rank: '', result: '', pid: '' });
  function ensurePlayers(d) { while (d.players.length < (isDuo(d) ? 4 : 2)) d.players.push(blankPlayer()); }
  // the slots in the order they are filled in: [index in d.players, label]
  const h2hSlots = (d) => (isDuo(d) ? [[0, 'Links 1'], [2, 'Links 2'], [1, 'Rechts 1'], [3, 'Rechts 2']] : [[0, 'Links'], [1, 'Rechts']]);
  const playerName = (p) => (p.name || '').trim();
  const h2hTitle = (d) => [d.head, d.round].map(s => (s || '').trim()).filter(Boolean).join(' - ').toUpperCase();
  // the title of the PSD: translucent white letters with a white edge and a blue shadow
  function drawH2hTitle(ctx, str, base) {
    if (!str) return;
    ctx.save();
    ctx.font = `800 ${H2H.titleSize}px NKCond, "Barlow Condensed", "Arial Narrow", sans-serif`;
    try { ctx.letterSpacing = '1.8px'; } catch (e) { /* older browsers: no tracking */ }
    ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    const natural = ctx.measureText(str).width * H2H.titleSx, sx = H2H.titleSx * Math.min(1, H2H.titleMax / natural), w = ctx.measureText(str).width * sx;
    ctx.translate(H2H.titleCx - w / 2, base); ctx.scale(sx, 1);
    ctx.shadowColor = 'rgba(0,31,141,.85)'; ctx.shadowBlur = 14; ctx.shadowOffsetY = 3;
    ctx.fillStyle = 'rgba(72,80,135,.62)'; ctx.fillText(str, 0, 0);   // blue and a little see-through; the PSD's near-clear white fill (.16) vanishes in vMix
    ctx.shadowColor = 'transparent'; ctx.lineWidth = 1.5 / sx; ctx.lineJoin = 'round'; ctx.strokeStyle = '#fff'; ctx.strokeText(str, 0, 0);
    ctx.restore();
  }
  function textWidth(ctx, str, size, weight, sx) {
    ctx.save(); ctx.font = `${weight} ${size}px NKCond, "Barlow Condensed", "Arial Narrow", sans-serif`; const w = ctx.measureText(str).width * sx; ctx.restore(); return w;
  }
  // a long result ("Kwalificatie kwartfinale + Hoofd Halve finale") goes on two lines at a slightly smaller size instead of being squeezed flat
  function resultLines(ctx, v, maxW) {
    const one = textWidth(ctx, v, H2H.statSize, 500, H2H.valSx);
    if (one <= maxW * 1.22) return { size: H2H.statSize, lines: [v] };
    const words = v.split(/\s+/); let best = null;
    for (let k = 1; k < words.length; k++) {
      const a = words.slice(0, k).join(' '), b = words.slice(k).join(' ');
      const w = Math.max(textWidth(ctx, a, 31, 500, H2H.valSx), textWidth(ctx, b, 31, 500, H2H.valSx));
      if (!best || w < best.w) best = { w, lines: [a, b] };
    }
    return best ? { size: 31, lines: best.lines } : { size: H2H.statSize, lines: [v] };
  }
  // one player card; i = 0 left, 1 right, 2 and 3 the partners underneath
  async function drawH2hCard(ctx, d, p, i) {
    const col = i % 2, top = (isDuo(d) ? H2H.dubbel : H2H.enkel).tops[i], x0 = H2H.cardX[col];
    const card = await loadImg(H2H.card[0]);
    if (card) {
      if (col === 1) { ctx.save(); ctx.translate(x0 + H2H.card[1], top); ctx.scale(-1, 1); ctx.drawImage(card, 0, 0); ctx.restore(); }   // mirrored: the glow comes from the middle
      else ctx.drawImage(card, x0, top);
    }
    drawText(ctx, (p.name || '').trim(), H2H.nameCx[col], top + H2H.nameBase, { size: H2H.nameSize, weight: 700, sx: H2H.nameSx, align: 'center', maxW: H2H.nameMax, shadow: { c: 'rgba(0,31,141,.9)', b: 14, x: 0, y: 3 } });
    // in a double the VS lies over the inner edge of the upper left card: keep the text clear of it
    const valMax = (isDuo(d) && i === 0 ? H2H.dubbel.vs[0] - 8 : x0 + H2H.card[1] - H2H.edge) - H2H.valX[col];
    STAT_KEYS.forEach((k, r) => {
      const v = (p[k] || '').trim(); if (!v) return;
      const y = top + H2H.statBase[r];
      drawText(ctx, (d.labels[k] || '').trim(), H2H.labX[col], y, { size: H2H.statSize, weight: 300, sx: H2H.labSx, align: 'right', maxW: H2H.labMax });
      if (k === 'result') { const t = resultLines(ctx, v, valMax); t.lines.forEach((ln, n) => drawText(ctx, ln, H2H.valX[col], y + n * 31, { size: t.size, weight: 500, sx: H2H.valSx, align: 'left', maxW: valMax })); }
      else drawText(ctx, v, H2H.valX[col], y, { size: H2H.statSize, weight: 500, sx: H2H.valSx, align: 'left', maxW: valMax });
    });
  }
  async function renderH2h(ctx, d) {
    await fontsReady;
    ctx.clearRect(0, 0, W, H);
    if (d.bg === 'scherm') { const bg = await loadImg(ART.bg[0]); if (bg) ctx.drawImage(bg, 0, 0, W, H); }
    const duo = isDuo(d) && d.players.length >= 4, cfg = duo ? H2H.dubbel : H2H.enkel;
    if (duo) { const ci = await loadImg(H2H.circles[0]); if (ci) ctx.drawImage(ci, H2H.circles[1], H2H.circles[2]); }   // the decoration of the double, under the cards
    for (let i = 0; i < (duo ? 4 : 2); i++) await drawH2hCard(ctx, Object.assign({}, d, { format: duo ? 'dubbel' : 'enkel' }), d.players[i], i);
    const vs = await loadImg(H2H.vs); if (vs) ctx.drawImage(vs, cfg.vs[0], cfg.vs[1], cfg.vs[2], cfg.vs[3]);
    const lg = await loadImg(H2H.logo[0]); if (lg) ctx.drawImage(lg, H2H.logo[1], H2H.logo[2]);
    drawH2hTitle(ctx, h2hTitle(d), cfg.titleBase);
  }
  const renderTo = (ctx, d, ver) => (d.kind === 'h2h' ? renderH2h(ctx, d) : renderProg(ctx, d, ver));

  // ---------- State ----------
  // two storage places per court (e.g. the first and the second programme of a court); a new one starts on its own court
  const SLOT_DEFS = [['centrecourt', 1], ['centrecourt', 2], ['court1', 1], ['court1', 2], ['rolstoelarena', 1], ['rolstoelarena', 2]];
  const SLOTS = SLOT_DEFS.length, H2H_SLOTS = 4;
  const cur = { kind: 'programma', slot: 1, data: null, loaded: false, ver: 1, hold: null };
  const curVer = () => (cur.data && !isH2h() ? Math.min(Math.max(1, cur.ver | 0), verCount(cur.data)) : 1);
  const isH2h = () => cur.kind === 'h2h';
  let renderTimer = 0, saveTimer = 0, lastSaved = '';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const enc = encodeURIComponent;
  const keyOf = () => `nk:${cur.kind}:s${cur.slot}`;
  const snapshot = () => JSON.stringify({ kind: 'nk-' + cur.kind, v: 1, data: cur.data });
  const canvas = () => $('nkCanvas');
  const slug = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

  let rendering = false, again = false;
  async function render() {
    if (!cur.data) return;
    if (rendering) { again = true; return; }
    rendering = true;
    try { await renderTo(canvas().getContext('2d'), cur.data, curVer()); mirror(); } finally { rendering = false; }
    if (again) { again = false; render(); }
  }
  const scheduleRender = () => { clearTimeout(renderTimer); renderTimer = setTimeout(render, 30); };

  function setSave(state) {
    const el = $('nkSave'); if (!el) return;
    const ds = $('nkDSave'); if (ds) ds.textContent = { saving: 'Opslaan…', saved: '✓ Opgeslagen', error: '✗ Opslaan mislukt', pending: 'Wijzigingen…' }[state] || '';
    el.dataset.state = state;
    el.textContent = { saving: 'Opslaan…', saved: '✓ Opgeslagen op de server', error: '✗ Opslaan mislukt', loading: 'Laden…', pending: 'Wijzigingen…', idle: '' }[state] || '';
  }
  // never write the data of one kind under the key of the other, and never overwrite an item that is on hold (see the notice)
  const saveable = () => cur.loaded && !cur.hold && cur.data && ((cur.data.kind === 'h2h') === isH2h());
  function scheduleSave() { if (!saveable()) return; setSave('pending'); clearTimeout(saveTimer); saveTimer = setTimeout(flushSave, 800); }
  function flushSave() {
    clearTimeout(saveTimer); saveTimer = 0;
    if (!saveable()) return Promise.resolve();
    const json = snapshot(); if (json === lastSaved) return Promise.resolve();
    const k = keyOf(); lastSaved = json; setSave('saving');
    return fetch('/api/item?key=' + enc(k), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: json })
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); if (k === keyOf()) setSave('saved'); })
      .catch(() => { lastSaved = ''; setSave('error'); });
  }
  window.addEventListener('pagehide', () => { if (saveable() && snapshot() !== lastSaved) fetch('/api/item?key=' + enc(keyOf()), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: snapshot(), keepalive: true }).catch(() => {}); });

  async function loadItem() {
    cur.loaded = false; cur.data = null; lastSaved = ''; cur.hold = null; cur.ver = 1; setSave('loading');
    const k = keyOf(); let data = null;
    try { const r = await fetch('/api/item?key=' + enc(k), { cache: 'no-store' }); if (r.ok) { const j = await r.json(); if (j && j.data) data = j.data; } } catch (e) { /* offline: start fresh */ }
    if (k !== keyOf()) return;
    // an item that holds the data of the other kind (an older bug): keep it untouched until the user decides (see holdHtml)
    const alien = data && (isH2h() ? !Array.isArray(data.players) : (data.kind === 'h2h' || Array.isArray(data.players)));
    if (alien) { cur.hold = { key: k, data }; data = null; }
    if (isH2h()) {
      const base = defaultsH2h();
      cur.data = Object.assign(base, data || {});
      cur.data.labels = Object.assign(base.labels, (data && data.labels) || {});
      const saved = (data && data.players) || [];
      cur.data.players = Array.from({ length: Math.max(base.players.length, Math.min(saved.length, 4)) }, (_, i) => Object.assign(base.players[i] || blankPlayer(), saved[i] || {}));
      if (cur.data.format !== 'dubbel') cur.data.format = 'enkel';
      ensurePlayers(cur.data);
      cur.data.kind = 'h2h';
      if (!PLAYERS.loaded) await loadPlayers();
      if (k !== keyOf()) return;
      if (isDuo(cur.data)) cur.data.players.forEach(p => { const x = p.pid && PLAYERS.list.find(y => y.id === p.pid); if (x && p.rank === x.rank && p.result === x.result) Object.assign(p, statsFor(x, true)); });   // untouched single numbers -> double numbers
      cur.loaded = true; lastSaved = data ? snapshot() : ''; setSave(data ? 'saved' : 'idle');
      buildControls(); scheduleRender(); if (modalOpen) buildModal();
      return;
    }
    const base = defaults(cur.slot);
    cur.data = Object.assign(base, data || {});
    const saved = data && Array.isArray(data.cards) && data.cards.length ? data.cards : null;   // any number of matches; an older item has 4
    cur.data.cards = saved ? saved.map((c, i) => Object.assign(base.cards[i] || newCard(i), c)) : base.cards;   // a saved item may have fewer fields
    if (typeof cur.data.day !== 'string') cur.data.day = '';
    if (data && data.count != null) { cur.data.cards.forEach((c, i) => { if (!(data.cards && data.cards[i] && data.cards[i].on != null)) c.on = i < data.count; }); delete cur.data.count; }
    cur.loaded = true; lastSaved = data ? snapshot() : ''; setSave(data ? 'saved' : 'idle');
    buildControls(); scheduleRender(); if (modalOpen) buildModal();
  }

  // ---------- Players (head to head) ----------
  // The list of all NK players with age, ranking and last result (assets/knltb/spelers.json). Picking one fills in the four fields; they stay editable.
  const PLAYERS = { list: [], loaded: false };
  async function loadPlayers() {
    try { const r = await fetch('assets/knltb/spelers.json'); if (r.ok) PLAYERS.list = await r.json(); } catch (e) { /* offline: type the players in by hand */ }
    PLAYERS.loaded = true;
  }
  const playerSelect = (i, p) => `<select class="nk-libsel" data-i="${i}"><option value="">Zelf invullen</option>${PLAYERS.list.map(x => `<option value="${esc(x.id)}"${p.pid === x.id ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select>`;
  // a double shows the double ranking and double result of the player, a single the single ones
  const statsFor = (x, duo) => (duo ? { rank: x.drank || '–', result: x.dresult || '–' } : { rank: x.rank, result: x.result });
  // after switching between single and double: refill the players that were picked from the list
  function syncPlayers(d) { d.players.forEach(p => { const x = p.pid && PLAYERS.list.find(y => y.id === p.pid); if (x) Object.assign(p, { age: x.age }, statsFor(x, isDuo(d))); }); }
  function pickPlayer(i, id) {
    const d = cur.data; if (!d) return;
    const x = id && PLAYERS.list.find(y => y.id === id), p = d.players[i];
    if (x) Object.assign(p, { pid: x.id, name: x.name, age: x.age }, statsFor(x, isDuo(d))); else p.pid = '';
    scheduleRender(); scheduleSave(); refreshSummary(); if (modalOpen) buildModalH2h();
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
    const shown = verCards(d, curVer());
    return d.cards.map((c, i) => `<div class="nk-sumrow${c.on === false ? ' off' : ''}${shown.includes(c) ? ' shown' : ''}"><b>${i + 1}</b><span><em>${esc(cardSummary(c))}</em><small>${c.on === false ? 'Uit: staat niet op de afbeelding' : esc(cardMeta(d, c))}${shown.includes(c) ? ' · in beeld' : ''}</small></span></div>`).join('');
  }
  const DAYS = ['Maandag', 'Dinsdag', 'Woensdag', 'Donderdag', 'Vrijdag', 'Zaterdag', 'Zondag'];
  const verOptions = (d) => { const n = verCount(d); return Array.from({ length: n }, (_, i) => `<option value="${i + 1}"${i + 1 === curVer() ? ' selected' : ''}>Versie ${i + 1} van ${n} · ${verCards(d, i + 1).length} ${verCards(d, i + 1).length === 1 ? 'kaart' : 'kaarten'}</option>`).join(''); };
  function fillVer() { ['nkVer', 'nkMVer'].forEach(id => { const el = $(id); if (el && cur.data && !isH2h()) { cur.ver = curVer(); el.innerHTML = verOptions(cur.data); } }); const b = $('nkExportAll'); if (b && cur.data && !isH2h()) b.textContent = `Exporteer alle versies (${verCount(cur.data)}, in één zip)`; }
  // an item that holds the data of the other kind is left untouched until the user chooses (see loadItem)
  function holdHtml() {
    if (!cur.hold) return '';
    return `<div class="nk-hold"><b>Let op: deze opslagplek bevat gegevens van het andere onderdeel</b><p>Op de server staat onder ${esc(cur.hold.key)} een ${isH2h() ? 'programma' : 'head to head'}. Er wordt niets overschreven en niets opgeslagen zolang je niet kiest. Je ziet nu een lege opzet.</p><button class="btn" id="nkHoldFix" type="button">Bewaar een kopie en begin leeg</button><button class="btn btn-link" id="nkHoldOther" type="button">Kies een andere opslagplek</button></div>`;
  }
  async function holdFix() {
    const h = cur.hold; if (!h) return;
    const bk = `nk:backup:${h.key.replace(/^nk:/, '')}:${Date.now()}`;
    const r = await fetch('/api/item?key=' + enc(bk), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'nk-backup', v: 1, from: h.key, data: h.data }) });
    if (!r.ok) { setSave('error'); return; }
    cur.hold = null; lastSaved = ''; buildControls(); scheduleSave();
  }
  const h2hSummary = (d) => h2hSlots(d).map(([i, label]) => { const p = d.players[i]; return `<div class="nk-sumrow"><b>${esc(label.replace(/^(\w)\w* ?/, '$1'))}</b><span><em>${esc(playerName(p) || '—')}</em><small>${esc([p.age, p.rank, p.result].filter(x => x && x.trim()).join(' · ') || '—')}</small></span></div>`; }).join('');
  // the round in the title ("KWARTFINALE"): quick-pick buttons next to the free text field, and a click on the title in the picture
  const roundChips = (d) => `<div class="nk-chips" data-rounds>${ROUNDS.concat(['']).map(r => `<button type="button" class="nk-chip${(d.round || '').trim().toUpperCase() === r ? ' active' : ''}" data-r="${esc(r)}">${r ? esc(r.charAt(0) + r.slice(1).toLowerCase()) : 'Geen'}</button>`).join('')}</div>`;
  function setRound(v) {
    const d = cur.data; if (!d) return;
    d.round = v;
    ['nkRoundP', 'nkHRound'].forEach(id => { const el = $(id); if (el && el.value !== v) el.value = v; });
    document.querySelectorAll('[data-rounds]').forEach(box => box.querySelectorAll('.nk-chip').forEach(c => c.classList.toggle('active', (v || '').trim().toUpperCase() === c.dataset.r)));
    scheduleRender(); scheduleSave();
  }
  function bindRoundChips() { document.querySelectorAll('[data-rounds] .nk-chip').forEach(b => { b.onclick = () => setRound(b.dataset.r); }); }
  function buildControlsH2h() {
    const box = $('nkControls'); if (!box || !cur.data) return;
    const d = cur.data;
    box.innerHTML = holdHtml() + `<div class="panel-step"><div class="panel-step-title"><span class="step-num">1</span> Wedstrijd</div>
      <div class="field"><label for="nkSlot">Opslagplek</label>${sel(Array.from({ length: H2H_SLOTS }, (_, i) => [String(i + 1), 'Head to head ' + (i + 1)]), String(cur.slot), 'id="nkSlot"')}</div>
      <div class="field"><label for="nkHeadP">Kop</label><input type="text" id="nkHeadP" value="${esc(d.head)}"></div>
      <div class="field"><label for="nkRoundP">Ronde</label><input type="text" id="nkRoundP" list="nkRounds" value="${esc(d.round)}" placeholder="KWARTFINALE">${roundChips(d)}</div>
      <datalist id="nkRounds">${ROUNDS.map(c => `<option value="${esc(c)}"></option>`).join('')}</datalist>
      <div class="field"><label>Soort</label><div class="mode-tabs mode-tabs-compact" id="nkFormat"><button type="button" class="mode-tab${isDuo(d) ? '' : ' active'}" data-f="enkel">Enkel (1 tegen 1)</button><button type="button" class="mode-tab${isDuo(d) ? ' active' : ''}" data-f="dubbel">Dubbel (2 tegen 2)</button></div></div></div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">2</span> Spelers</div>
      ${h2hSlots(d).map(([i, label]) => `<div class="field"><label>${esc(label)}</label>${playerSelect(i, d.players[i])}</div>`).join('')}
      <button class="btn nk-open" id="nkOpenForm" type="button">✎ Gegevens aanpassen</button>
      <div class="nk-sumlist" id="nkSumList">${h2hSummary(d)}</div></div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">3</span> Opmaak</div>
      <div class="field"><label>Achtergrond</label><div class="mode-tabs mode-tabs-compact" id="nkBg"><button type="button" class="mode-tab${d.bg === 'transparent' ? ' active' : ''}" data-b="transparent">Transparant (overlay)</button><button type="button" class="mode-tab${d.bg === 'scherm' ? ' active' : ''}" data-b="scherm">Blauw scherm</button></div></div></div>
      <div class="panel-step panel-step-last"><div class="panel-step-title"><span class="step-num">4</span> Exporteren</div>
      <div class="field"><label>Formaat</label><div class="mode-tabs mode-tabs-compact" id="nkFmt"><button type="button" class="mode-tab${exportFmt === 'png' ? ' active' : ''}" data-f="png">PNG</button><button type="button" class="mode-tab${exportFmt === 'jpeg' ? ' active' : ''}" data-f="jpeg">JPG</button></div>
      <p class="hint">PNG houdt de transparantie vast, voor over de livestream. JPG kan alleen met de blauwe achtergrond.</p></div>
      <button class="btn btn-primary" id="nkExport" type="button">Exporteer deze afbeelding</button>
      <p class="save-status" id="nkStatus" hidden></p></div>`;
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    const set = (patch, rebuild) => { Object.assign(d, patch); scheduleRender(); scheduleSave(); if (rebuild) buildControlsH2h(); };
    on('nkSlot', 'change', (e) => { flushSave().then(() => { cur.slot = parseInt(e.target.value, 10); loadItem(); }); });
    on('nkHeadP', 'input', (e) => { d.head = e.target.value; const t = $('nkHHead'); if (t) t.value = e.target.value; scheduleRender(); scheduleSave(); });
    on('nkRoundP', 'input', (e) => setRound(e.target.value));
    bindRoundChips();
    on('nkOpenForm', 'click', openModal);
    on('nkHoldFix', 'click', holdFix); on('nkHoldOther', 'click', () => { const s = $('nkSlot'); if (s) s.focus(); });
    document.querySelectorAll('#nkFormat [data-f]').forEach(b => b.addEventListener('click', () => { d.format = b.dataset.f; ensurePlayers(d); syncPlayers(d); scheduleRender(); scheduleSave(); buildControlsH2h(); if (modalOpen) buildModal(); }));
    document.querySelectorAll('#nkControls .nk-libsel').forEach(el => el.addEventListener('change', () => pickPlayer(+el.dataset.i, el.value)));
    document.querySelectorAll('#nkBg [data-b]').forEach(b => b.addEventListener('click', () => set({ bg: b.dataset.b }, true)));
    document.querySelectorAll('#nkFmt [data-f]').forEach(b => b.addEventListener('click', () => { exportFmt = b.dataset.f; if (exportFmt === 'jpeg' && d.bg !== 'scherm') set({ bg: 'scherm' }, true); else buildControlsH2h(); }));
    on('nkExport', 'click', exportImage);
  }
  function buildControls() {
    if (isH2h()) return buildControlsH2h();
    const box = $('nkControls'); if (!box || !cur.data) return;
    const d = cur.data;
    const courtOpts = COURT_OPTS();
    box.innerHTML = holdHtml() + `<div class="panel-step"><div class="panel-step-title"><span class="step-num">1</span> Programma</div>
      <div class="field"><label for="nkSlot">Opslagplek (twee per baan)</label>${sel(Array.from({ length: SLOTS }, (_, i) => [String(i + 1), slotLabel(i + 1)]), String(cur.slot), 'id="nkSlot"')}</div>
      <div class="field"><label for="nkCourt">Baan</label>${sel(courtOpts, d.court, 'id="nkCourt"')}
        ${d.court === 'eigen' ? `<input type="text" id="nkCourtText" value="${esc(d.courtText)}" placeholder="bv. Court 2" style="margin-top:6px">` : ''}</div>
      <div class="field"><label for="nkDay">Dag (voor de bestandsnamen)</label><input type="text" id="nkDay" list="nkDays" value="${esc(d.day)}" placeholder="bv. Donderdag"><datalist id="nkDays">${DAYS.map(x => `<option value="${x}"></option>`).join('')}</datalist></div>
      <div class="field"><label for="nkTitle">Titel links</label><input type="text" id="nkTitle" value="${esc(d.title)}"></div>
</div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">2</span> Wedstrijden</div>
      <button class="btn btn-primary nk-open" id="nkOpenForm" type="button">✎ Wedstrijden invullen</button>
      <div class="field" style="margin-top:12px"><label for="nkVer">Voorbeeld: versie</label><select id="nkVer">${verOptions(d)}</select>
      <p class="hint">Eén afbeelding toont maximaal 4 wedstrijden. Versie 2 begint bij wedstrijd 2, enzovoort, tot alleen de laatste over is.</p></div>
      <div class="nk-sumlist" id="nkSumList">${summaryHtml(d)}</div></div>
      <div class="panel-step"><div class="panel-step-title"><span class="step-num">3</span> Opmaak</div>
      <div class="field"><label>Achtergrond</label><div class="mode-tabs mode-tabs-compact" id="nkBg"><button type="button" class="mode-tab${d.bg === 'transparent' ? ' active' : ''}" data-b="transparent">Transparant (overlay)</button><button type="button" class="mode-tab${d.bg === 'scherm' ? ' active' : ''}" data-b="scherm">Blauw scherm</button></div></div>
      <label class="hnl-check"><input type="checkbox" id="nkDeco"${d.deco ? ' checked' : ''}> Cirkels (decoratie) tonen</label>
      <label class="hnl-check"><input type="checkbox" id="nkLogo"${d.tvLogo ? ' checked' : ''}> KNLTB TV-logo rechtsboven</label></div>
      <div class="panel-step panel-step-last"><div class="panel-step-title"><span class="step-num">4</span> Exporteren</div>
      <div class="field"><label>Formaat</label><div class="mode-tabs mode-tabs-compact" id="nkFmt"><button type="button" class="mode-tab${exportFmt === 'png' ? ' active' : ''}" data-f="png">PNG</button><button type="button" class="mode-tab${exportFmt === 'jpeg' ? ' active' : ''}" data-f="jpeg">JPG</button></div>
      <p class="hint">PNG houdt de transparantie vast, voor over de livestream. JPG kan alleen met de blauwe achtergrond.</p></div>
      <button class="btn btn-primary" id="nkExport" type="button">Exporteer deze afbeelding</button>
      <button class="btn nk-open" id="nkExportAll" type="button" style="margin-top:8px">Exporteer alle versies (${verCount(d)}, in één zip)</button>
      <p class="save-status" id="nkStatus" hidden></p></div>`;
    bind();
  }
  function refreshSummary() { const el = $('nkSumList'); if (el && cur.data) { el.innerHTML = isH2h() ? h2hSummary(cur.data) : summaryHtml(cur.data); fillVer(); } }
  function bind() {
    const d = cur.data;
    const on = (id, ev, fn) => { const el = $(id); if (el) el.addEventListener(ev, fn); };
    const set = (patch, rebuild) => { Object.assign(d, patch); scheduleRender(); scheduleSave(); saveSlotLabel(); if (rebuild) buildControls(); };
    on('nkSlot', 'change', (e) => { flushSave().then(() => { cur.slot = parseInt(e.target.value, 10); loadItem(); }); });
    on('nkCourt', 'change', (e) => set({ court: e.target.value }, true));
    on('nkCourtText', 'input', (e) => set({ courtText: e.target.value }));
    on('nkTitle', 'input', (e) => set({ title: e.target.value }));
    on('nkDay', 'input', (e) => set({ day: e.target.value }));
    on('nkVer', 'change', (e) => { cur.ver = parseInt(e.target.value, 10) || 1; fillVer(); refreshSummary(); scheduleRender(); });
    on('nkHoldFix', 'click', holdFix); on('nkHoldOther', 'click', () => { const s = $('nkSlot'); if (s) s.focus(); });
    on('nkExportAll', 'click', exportAll);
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
      <header><label class="nk-onoff"><input type="checkbox" class="nk-on" data-i="${i}"${on ? ' checked' : ''}><b>Wedstrijd ${i + 1}</b></label><span class="nk-ord"><button type="button" class="nk-mv" data-i="${i}" data-d="-1" title="Omhoog"${i === 0 ? ' disabled' : ''}>↑</button><button type="button" class="nk-mv" data-i="${i}" data-d="1" title="Omlaag"${i === d.cards.length - 1 ? ' disabled' : ''}>↓</button><button type="button" class="nk-del" data-i="${i}" title="Verwijder deze wedstrijd"${d.cards.length === 1 ? ' disabled' : ''}>✕</button></span><div class="mode-tabs mode-tabs-compact nk-mode" data-i="${i}"><button type="button" class="mode-tab${spel ? ' active' : ''}" data-m="spelers">Met spelers</button><button type="button" class="mode-tab${spel ? '' : ' active'}" data-m="titel">Alleen titel</button></div></header>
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
      <header class="nk-dhead"><strong id="nkDTitle">Wedstrijden invullen</strong><span class="nk-dsave" id="nkDSave"></span><button class="btn btn-primary" id="nkClose" type="button">Klaar</button></header>
      <div class="nk-dbody"><div class="nk-dform" id="nkDForm"></div>
        <aside class="nk-dside"><canvas id="nkModalPreview" width="960" height="540"></canvas><div id="nkSideBody"></div></aside></div></div>
      <datalist id="nkCats">${CATS.map(c => `<option value="${esc(c)}"></option>`).join('')}</datalist><datalist id="nkRounds">${ROUNDS.map(c => `<option value="${esc(c)}"></option>`).join('')}</datalist>`;
    document.body.appendChild(m);
    m.addEventListener('mousedown', (e) => { if (e.target === m) closeModal(); });
    document.addEventListener('keydown', (e) => { if (modalOpen && e.key === 'Escape') closeModal(); });
    $('nkClose').addEventListener('click', closeModal);
    return m;
  }
  const sideProgHtml = () => `<div class="field"><label for="nkMVer">Voorbeeld: versie</label><select id="nkMVer"></select><p class="hint">Eén afbeelding toont maximaal 4 wedstrijden; versie 2 begint bij wedstrijd 2.</p></div>
          <div class="field"><label>Baan</label><select id="nkMCourt"></select><input type="text" id="nkMCourtText" placeholder="bv. Court 2" style="margin-top:8px"></div>
          <div class="field"><label>Alle wedstrijden</label><div class="mode-tabs mode-tabs-compact" id="nkAllMode"><button type="button" class="mode-tab" data-m="spelers">Met spelers</button><button type="button" class="mode-tab" data-m="titel">Alleen titel</button></div></div>
          <div class="field"><label>Evenement (onderste regel)</label><input type="text" id="nkEvent"></div>
          <button class="btn btn-link" id="nkCopyCat" type="button">↧ Categorie en ronde van de eerste aangevinkte wedstrijd naar alle wedstrijden</button>
          <p class="hint">Een dubbel met twee spelers komt op drie regels (speler, &amp;, speler). Lange namen worden vanzelf smaller. Esc sluit dit venster.</p>`;
  function playerHtml(d, p, i, label) {
    return `<section class="nk-mcard" data-i="${i}">
      <header><b>${esc(label)}</b></header>
      <div class="nk-row"><label>Speler</label>${playerSelect(i, p)}</div>
      <div class="nk-row"><label>Naam</label><input type="text" class="nk-pi" data-i="${i}" data-k="name" value="${esc(p.name)}" placeholder="Voor- en achternaam"></div>
      ${STAT_KEYS.map(k => `<div class="nk-row"><label>${esc((d.labels[k] || '').replace(/:$/, ''))}</label><input type="text" class="nk-pi" data-i="${i}" data-k="${k}" value="${esc(p[k])}" placeholder="${{ age: '57 jaar', rank: '#4', result: 'Finale' }[k]}"></div>`).join('')}
    </section>`;
  }
  const sideH2hHtml = (d) => `<div class="field"><label>Kop (bovenaan)</label><input type="text" id="nkHHead" value="${esc(d.head)}"></div>
          <div class="field"><label>Ronde</label><input type="text" id="nkHRound" list="nkRounds" value="${esc(d.round)}" placeholder="KWARTFINALE">${roundChips(d)}</div>
          <div class="field"><label>Teksten voor de cijfers</label>${STAT_KEYS.map(k => `<input type="text" class="nk-lab" data-k="${k}" value="${esc(d.labels[k])}" style="margin-bottom:6px">`).join('')}</div>
          <button class="btn btn-link" id="nkHSwap" type="button">⇄ Spelers wisselen</button>
          <p class="hint">Kies een speler in de lijst: leeftijd, ranglijst en resultaat worden meteen ingevuld en blijven aan te passen. Een lang resultaat komt vanzelf op twee regels. Esc sluit dit venster.</p>`;
  function buildModal() {
    if (isH2h()) return buildModalH2h();
    const d = cur.data, form = $('nkDForm'); if (!d || !form) return;
    const scroll = form.scrollTop;
    $('nkDTitle').textContent = 'Wedstrijden invullen'; form.dataset.n = '';
    $('nkSideBody').innerHTML = sideProgHtml();
    form.innerHTML = d.cards.map((c, i) => cardHtml(d, c, i)).join('') + `<button class="btn nk-add" id="nkAdd" type="button">+ Wedstrijd toevoegen (nu ${d.cards.length})</button>`;
    form.scrollTop = scroll; fillVer();
    $('nkEvent').value = d.event;
    const cs = $('nkMCourt'); cs.innerHTML = COURT_OPTS().map(([k, l]) => `<option value="${esc(k)}"${k === d.court ? ' selected' : ''}>${esc(l)}</option>`).join('');
    $('nkMCourtText').value = d.courtText || ''; $('nkMCourtText').hidden = d.court !== 'eigen';
    bindModal();
    mirror();
  }
  function buildModalH2h() {
    const d = cur.data, form = $('nkDForm'); if (!d || !form) return;
    const scroll = form.scrollTop;
    $('nkDTitle').textContent = 'Spelers invullen'; form.dataset.n = '2';
    $('nkSideBody').innerHTML = sideH2hHtml(d);
    form.innerHTML = h2hSlots(d).map(([i, label]) => playerHtml(d, d.players[i], i, label)).join('');
    form.scrollTop = scroll;
    const upd = () => { scheduleRender(); scheduleSave(); refreshSummary(); };
    form.querySelectorAll('.nk-libsel').forEach(el => el.addEventListener('change', () => pickPlayer(+el.dataset.i, el.value)));
    form.querySelectorAll('.nk-pi').forEach(el => el.addEventListener('input', () => { d.players[+el.dataset.i][el.dataset.k] = el.value; upd(); }));
    $('nkHHead').oninput = (e) => { d.head = e.target.value; const t = $('nkHeadP'); if (t) t.value = e.target.value; upd(); };
    $('nkHRound').oninput = (e) => { setRound(e.target.value); refreshSummary(); };
    bindRoundChips();
    document.querySelectorAll('#nkSideBody .nk-lab').forEach(el => el.oninput = () => { d.labels[el.dataset.k] = el.value; upd(); });
    document.querySelectorAll('#nkSideBody .nk-lab').forEach(el => el.onchange = () => buildModal());
    $('nkHSwap').onclick = () => {   // left and right change sides (in a double both partners go along)
      const perm = isDuo(d) ? [1, 0, 3, 2] : [1, 0], np = d.players.slice();
      perm.forEach((from, to) => { np[to] = d.players[from]; });
      d.players.splice(0, np.length, ...np); upd(); buildControlsH2h(); buildModal();
    };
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
    $('nkMVer').onchange = (e) => { cur.ver = parseInt(e.target.value, 10) || 1; fillVer(); refreshSummary(); scheduleRender(); };
    const changed = (rebuild) => { scheduleRender(); scheduleSave(); saveSlotLabel(); refreshSummary(); if (rebuild) buildModal(); };
    document.querySelectorAll('#nkDForm .nk-mv').forEach(b => b.addEventListener('click', () => {
      const i = +b.dataset.i, j = i + +b.dataset.d; if (j < 0 || j >= d.cards.length) return;
      [d.cards[i], d.cards[j]] = [d.cards[j], d.cards[i]]; changed(true);
    }));
    document.querySelectorAll('#nkDForm .nk-del').forEach(b => b.addEventListener('click', () => {
      const i = +b.dataset.i, c = d.cards[i]; if (d.cards.length <= 1) return;
      if ([c.a1, c.a2, c.b1, c.b2, c.title].some(x => (x || '').trim()) && !confirm(`Wedstrijd ${i + 1} (${cardSummary(c)}) verwijderen?`)) return;
      d.cards.splice(i, 1); changed(true);
    }));
    $('nkAdd').onclick = () => {
      const last = d.cards[d.cards.length - 1] || {}, c = newCard(d.cards.length);
      Object.assign(c, { cat: last.cat || c.cat, round: last.round || c.round, mode: last.mode || c.mode });
      d.cards.push(c); changed(true);
      const f = $('nkDForm'); f.scrollTop = f.scrollHeight;
    };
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
  function closeModal(save = true) {
    const m = $('nkModal'); if (m) m.hidden = true; modalOpen = false; document.body.classList.remove('nk-modal-open');
    if (save) flushSave();
    refreshSummary();
  }
  function mirror() {   // the live preview inside the pop-up
    const pv = $('nkModalPreview'); if (!modalOpen || !pv) return;
    const c = pv.getContext('2d'); c.clearRect(0, 0, pv.width, pv.height); c.drawImage(canvas(), 0, 0, pv.width, pv.height);
  }

  // ---------- Export ----------
  let exportFmt = 'png';
  const status = (t) => { const el = $('nkStatus'); if (el) { el.textContent = t; el.hidden = !t; } };
  function fileName() {
    const d = cur.data;
    if (isH2h()) return ['KNLTB_NK-tennis_head-to-head', isDuo(d) ? 'dubbel' : '', ...h2hSlots(d).map(([i]) => i).sort((a, b) => a - b).map(i => slug(playerName(d.players[i])))].filter(Boolean).join('_').slice(0, 140);
    const court = d.court === 'eigen' ? slug(d.courtText) : d.court === 'geen' ? '' : (COURTS[d.court] ? slug(COURTS[d.court][3]) : '');
    const kind = active(d).length && active(d).every(c => c.mode === 'titel') ? 'playoffs' : 'programma';
    return ['KNLTB_NK-tennis', kind, court, 'deel' + ((SLOT_DEFS[cur.slot - 1] || [0, cur.slot])[1]), curVer() > 1 ? 'versie' + curVer() : ''].filter(Boolean).join('_');
  }
  // programma_<Dag>_<Baan>_<N>.png, e.g. programma_Donderdag_Court1_2.png (no day or no court: that part is left out)
  const pascal = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').split(/[^A-Za-z0-9]+/).filter(Boolean).map(w => w[0].toUpperCase() + w.slice(1)).join('');
  function batchBase(d) {
    const court = d.court === 'geen' ? '' : d.court === 'eigen' ? pascal(d.courtText) : (COURTS[d.court] ? pascal(COURTS[d.court][3]) : '');
    return ['programma', pascal(d.day), court].filter(Boolean).join('_');
  }
  // minimal store-only zip writer (PNG/JPG are compressed already)
  const crcTable = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (u8) => { let c = 0xFFFFFFFF; for (let i = 0; i < u8.length; i++) c = crcTable[(c ^ u8[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; };
  function makeZip(files) {
    const enc8 = new TextEncoder(); const parts = []; const central = []; let offset = 0;
    files.forEach(f => {
      const name = enc8.encode(f.name), crc = crc32(f.data), size = f.data.length;
      const lh = new DataView(new ArrayBuffer(30)); lh.setUint32(0, 0x04034b50, true); lh.setUint16(4, 20, true); lh.setUint16(6, 0x0800, true); lh.setUint16(8, 0, true);
      lh.setUint16(10, 0, true); lh.setUint16(12, 0x21, true); lh.setUint32(14, crc, true); lh.setUint32(18, size, true); lh.setUint32(22, size, true); lh.setUint16(26, name.length, true); lh.setUint16(28, 0, true);
      parts.push(new Uint8Array(lh.buffer), name, f.data);
      const ch = new DataView(new ArrayBuffer(46)); ch.setUint32(0, 0x02014b50, true); ch.setUint16(4, 20, true); ch.setUint16(6, 20, true); ch.setUint16(8, 0x0800, true); ch.setUint16(10, 0, true);
      ch.setUint16(12, 0, true); ch.setUint16(14, 0x21, true); ch.setUint32(16, crc, true); ch.setUint32(20, size, true); ch.setUint32(24, size, true); ch.setUint16(28, name.length, true); ch.setUint32(42, offset, true);
      central.push(new Uint8Array(ch.buffer), name);
      offset += 30 + name.length + size;
    });
    const csize = central.reduce((s, p) => s + p.length, 0);
    const end = new DataView(new ArrayBuffer(22)); end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true); end.setUint32(12, csize, true); end.setUint32(16, offset, true);
    return new Blob([...parts, ...central, new Uint8Array(end.buffer)], { type: 'application/zip' });
  }
  async function exportAll() {
    flushSave();
    const d = cur.data; if (!d || isH2h()) return;
    const n = verCount(d), base = batchBase(d), fmt = exportFmt === 'jpeg' && d.bg === 'scherm' ? 'jpeg' : 'png', files = [];
    for (let v = 1; v <= n; v++) {
      status(`Versie ${v} van ${n} maken…`);
      const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      await renderTo(cv.getContext('2d'), d, v);
      const blob = await new Promise(res => cv.toBlob(res, fmt === 'jpeg' ? 'image/jpeg' : 'image/png', 0.95));
      files.push({ name: `${base}_${v}.${fmt === 'jpeg' ? 'jpg' : 'png'}`, data: new Uint8Array(await blob.arrayBuffer()) });
    }
    const zip = makeZip(files), zname = `${base}.zip`;
    const a = document.createElement('a'); a.href = URL.createObjectURL(zip); a.download = zname; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
    try { const r = await fetch('/api/export?name=' + enc(zname), { method: 'PUT', headers: { 'Content-Type': 'application/zip' }, body: zip }); const j = r.ok ? await r.json() : null; status(j ? `✓ ${n} versies gedownload en op de server: ${j.path}` : `✓ ${n} versies gedownload`); }
    catch (e) { status(`✓ ${n} versies gedownload (opslaan op de server mislukte)`); }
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

  // click on the title in the picture: jump to the field where the round is typed
  (function bindTitleClick() {
    const target = (e) => { const t = e.target; return t && t.id && (t.id === 'nkCanvas' || t.id === 'nkModalPreview') ? t : null; };
    const inTitle = (cv, e) => { const r = cv.getBoundingClientRect(), x = (e.clientX - r.left) * W / r.width, y = (e.clientY - r.top) * H / r.height; const base = (cur.data && isDuo(cur.data) ? H2H.dubbel : H2H.enkel).titleBase; return isH2h() && y > base - 85 && y < base + 25 && Math.abs(x - H2H.titleCx) < H2H.titleMax / 2; };
    document.addEventListener('mousemove', (e) => { const cv = target(e); if (cv) cv.style.cursor = inTitle(cv, e) ? 'text' : ''; });
    document.addEventListener('click', (e) => {
      const cv = target(e); if (!cv || !inTitle(cv, e)) return;
      const el = $(cv.id === 'nkModalPreview' ? 'nkHRound' : 'nkRoundP'); if (!el) return;
      el.scrollIntoView({ block: 'center', behavior: 'smooth' }); el.focus(); el.select();
    });
  })();

  // ---------- Public API (used by the home menu in script.js) ----------
  window.NK = {
    NAMES: { programma: 'NK Tennis · Programma', h2h: 'NK Tennis · Head to head' },
    open(kind) {
      flushSave();                      // first write the current item under ITS OWN key; only then switch kind and slot
      cur.loaded = false; cur.data = null;
      cur.kind = kind === 'h2h' ? 'h2h' : 'programma'; cur.slot = 1;
      closeModal(false);
      $('nkTitle2').textContent = window.NK.NAMES[cur.kind];
      $('nkControls').innerHTML = '';
      loadItem();
    },
    close() { return flushSave(); },
  };
})();
