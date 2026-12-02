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
  }

  function menu() {
    var bar = document.querySelector('.bt-bar.sb'); if (!bar || document.getElementById('btUser')) return;
    var u = state.user, box = document.createElement('div');
    box.id = 'btUser'; box.className = 'bt-user';
    box.innerHTML = '<div class="bt-user-who"><b></b><small></small></div><div class="bt-user-acts">' + (u.role === 'admin' ? '<a href="/gebruikers">Gebruikers</a>' : '') + '<button type="button" data-a="pw">Wachtwoord</button><button type="button" data-a="out">Uitloggen</button></div>';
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
