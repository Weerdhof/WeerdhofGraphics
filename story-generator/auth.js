// Login for the editors: who is logged in, what they may see, and where to go when the session ends.
// The server enforces the rights (server.py / auth.py); this script only hides what a user cannot open and adds the account menu.
(function () {
  'use strict';
  var KEY = { shl: 'men', shlw: 'women', handbalnl: 'hnl', lvl: 'lvl', socials: 'byt', knltb: 'knltb', settings: 'settings' };
  var state = { enabled: false, user: null };
  window.BT_AUTH = state;

  // a session that ended (HTTP 401 from our own API) sends the visitor to the login page
  var realFetch = window.fetch;
  window.fetch = function (input) {
    var p = realFetch.apply(this, arguments), url = typeof input === 'string' ? input : (input && input.url) || '';
    return p.then(function (r) {
      if (r.status === 401 && /^(\/|https?:\/\/[^/]*\/)api\//.test(url) && url.indexOf('/api/auth/') < 0) location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
      return r;
    });
  };

  function can(right) { return !state.enabled || (state.user && state.user.access.indexOf(right) >= 0); }
  state.can = can;
  function hide(el) { if (el) el.classList.add('bt-hide'); }

  function apply() {
    if (!state.enabled || !state.user) return;
    document.querySelectorAll('[data-home-comp]').forEach(function (el) {
      var k = el.dataset.homeComp;
      if (k !== 'dash' && !can(k)) hide(el);
    });
    if (!can('settings')) hide(document.getElementById('openSettings'));
    if (!can('narrowcasting')) document.querySelectorAll('a[href="/narrowcasting/beheer"]').forEach(hide);
    var first = (location.pathname.split('/')[1] || '').toLowerCase(), need = KEY[first];
    if (need && !can(need)) { location.replace('/'); return; }          // a link to something this account may not open
    menu();
    watchDash();
  }

  // The dashboard is built from SHL / SHLW data. Someone without those rights gets no counters, no featured cards, no panels and
  // no chips for clients they cannot open; the storage and back-up block is for admins only.
  var TH_CLIENT = { shl: 'men', shlmail: 'men', shlrank: 'men', shlh2h: 'men', potm: 'men', shlw: 'women', nextmen: 'hnl', nextwomen: 'hnl', lvlm: 'lvl', lvlw: 'lvl', lvlmail: 'lvl', lvlwatch: 'lvl' };
  function clientOfGo(go) {
    var p = String(go || '').split(':');
    if (p[0] === 'th') return TH_CLIENT[p[1]] || null;
    return p[0] === 'men' || p[0] === 'women' || p[0] === 'hnl' || p[0] === 'lvl' || p[0] === 'byt' || p[0] === 'knltb' ? p[0] : null;
  }
  function headingBefore(text) {
    var hs = document.querySelectorAll('#homeMenu .home-dash h2.home-group');
    for (var i = 0; i < hs.length; i++) if (hs[i].textContent.trim().toLowerCase().indexOf(text) === 0) return hs[i];
    return null;
  }
  function filterDash() {
    if (!state.enabled || !state.user || state.user.role === 'admin') return;
    var q = function (sel) { return document.querySelectorAll(sel); }, shl = can('men') || can('women');
    var kpi = document.getElementById('kpiGrid'); if (kpi) kpi.classList.toggle('bt-hide', !shl);
    q('#homeMenu .home-dash [data-dash-go]').forEach(function (el) { var c = clientOfGo(el.dataset.dashGo); el.classList.toggle('bt-hide', !!c && !can(c)); });
    q('#homeMenu .home-dash [data-mc]').forEach(function (el) { el.classList.toggle('bt-hide', !can(el.dataset.mc)); });
    var panels = q('#dashPanels .dash-panel'); ['men', 'women'].forEach(function (c, i) { if (panels[i]) panels[i].classList.toggle('bt-hide', !can(c)); });
    q('#dashMore .dash-more-col').forEach(function (col) { col.classList.toggle('bt-hide', !col.querySelector('[data-dash-go]:not(.bt-hide)')); });
    // headings of blocks that are now empty
    var visible = function (sel) { return !!document.querySelector(sel + ':not(.bt-hide)'); };
    var set = function (title, on, extra) { var h = headingBefore(title); if (h) h.classList.toggle('bt-hide', !on); (extra || []).forEach(function (id) { var e = document.getElementById(id); if (e) e.classList.toggle('bt-hide', !on); }); };
    set('uitgelicht', visible('#dashFeatured .feat-card'), ['dashFeatHint', 'dashFeatured']);
    set('stand van zaken', visible('#dashPanels .dash-panel'), ['dashPanels']);
    set('snel naar', visible('#dashMore .dash-more-col'), ['dashMore']);
    set('opslag', false, ['storagePanel']);
  }
  var dashQueued = false;
  function watchDash() {
    var home = document.querySelector('#homeMenu .home-dash'); if (!home || !window.MutationObserver) return;
    new MutationObserver(function () { if (dashQueued) return; dashQueued = true; requestAnimationFrame(function () { dashQueued = false; filterDash(); }); }).observe(home, { childList: true, subtree: true });
    filterDash();
  }

  function menu() {
    var bar = document.querySelector('.bt-bar.sb'); if (!bar || document.getElementById('btUser')) return;
    var u = state.user, box = document.createElement('div');
    box.id = 'btUser'; box.className = 'bt-user';
    box.innerHTML = '<div class="bt-user-who"><b></b><small></small></div><div class="bt-user-acts">' + (u.role === 'admin' ? '<a href="/designresources">Design resources</a><a href="/gebruikers">Gebruikers</a>' : '') + '<button type="button" data-a="pw">Wachtwoord</button><button type="button" data-a="out">Uitloggen</button></div>';
    box.querySelector('b').textContent = u.name; box.querySelector('small').textContent = u.role === 'admin' ? 'Admin · ' + u.email : u.email;
    (bar.querySelector('.bt-bar-in') || bar).appendChild(box);          // inside the sidebar column, at the bottom
    box.querySelector('[data-a="out"]').addEventListener('click', function () { fetch('/api/auth/logout', { method: 'POST' }).then(function () { location.href = '/login'; }); });
    box.querySelector('[data-a="pw"]').addEventListener('click', passwordDialog);
  }

  function passwordDialog() {
    var m = document.createElement('div'); m.className = 'bt-modal';
    m.innerHTML = '<form class="bt-dlg"><h3>Wachtwoord wijzigen</h3><label>Huidig wachtwoord<input type="password" id="btCur" autocomplete="current-password" required></label>' +
      '<label>Nieuw wachtwoord (minstens 10 tekens)<input type="password" id="btNew" autocomplete="new-password" minlength="10" required></label><div class="bt-err" hidden></div>' +
      '<div class="bt-row"><button type="button" data-a="cancel">Annuleren</button><button type="submit" class="p">Opslaan</button></div></form>';
    document.body.appendChild(m);
    var err = m.querySelector('.bt-err'), form = m.querySelector('form');
    m.querySelector('[data-a="cancel"]').onclick = function () { m.remove(); };
    form.onsubmit = function (e) {
      e.preventDefault(); err.hidden = true;
      fetch('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ current: m.querySelector('#btCur').value, password: m.querySelector('#btNew').value }) })
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || 'Dat lukte niet'); }); })
        .then(function () { m.remove(); })
        .catch(function (x) { err.textContent = x.message; err.hidden = false; });
    };
    m.querySelector('#btCur').focus();
  }

  state.ready = realFetch('/api/auth/me', { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (j) {
    state.enabled = !!j.enabled; state.user = j.user;
    if (state.enabled && !state.user) { location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search); return; }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply); else apply();
  }).catch(function () { /* offline: leave the page as it is */ });
})();
