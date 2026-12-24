(function () {
  var tg = window.Telegram && Telegram.WebApp, root = document.documentElement;
  if (!tg || !tg.initData) { root.classList.remove('tg'); return; }
  tg.ready(); tg.expand();
  var path = location.pathname, go = document.getElementById('tg-go'), msg = document.getElementById('tg-msg');

  function post(url, data) {
    data.init = tg.initData;
    return fetch(url, { method: 'POST', body: new URLSearchParams(data) }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    });
  }
  function say(t) { if (msg) { msg.textContent = t || ''; msg.hidden = !t; } if (go) go.disabled = false; }
  function offline() { say("Ulanib bo'lmadi. Internetni tekshirib, qayta urinib ko'ring"); }
  function done(d) { if (d.ok) location.replace(d.url); else say(d.msg); }

  if (!AZ_TG.auth && ['/', '/kirish', '/royxat'].indexOf(path) > -1) {
    post('/tg/kirish', {}).then(function (d) {
      if (d.ok) location.replace(d.url);
      else if (path !== '/kirish') location.replace('/kirish');
      else say(d.msg);
    }).catch(offline);
  }

  if (go) {
    go.addEventListener('click', function () {
      say(''); go.disabled = true;
      post('/tg/kirish', { manual: 1 }).then(function (d) {
        if (!d.need_phone) return done(d);
        if (!tg.isVersionAtLeast('6.9')) return say('Telegram ilovangizni yangilang va qayta oching');
        tg.requestContact(function (shared, res) {
          if (!shared) return say('Davom etish uchun telefon raqamingizni ulashing');
          if (!res || !res.response) return say("Raqam kelmadi. Yana bir marta bosib ko'ring");
          post('/tg/telefon', { contact: res.response }).then(done).catch(offline);
        });
      }).catch(offline);
    });
    document.getElementById('tg-alt').addEventListener('click', function () { root.classList.remove('tg'); });
  }

  var hidden = false;
  try { hidden = sessionStorage.getItem('azTgSkip') === '1'; } catch (e) {}
  var main = document.querySelector('main.content');
  if (AZ_TG.offer && main && !hidden) {
    var bar = document.createElement('div');
    bar.className = 'tg-bar';
    bar.innerHTML = '<span>Xabar va eslatmalar shu botga kelsinmi?</span><button type="button" class="y">Ulash</button><button type="button" class="n" aria-label="Yopish">✕</button>';
    main.insertBefore(bar, main.firstChild);
    bar.querySelector('.y').addEventListener('click', function () {
      post('/tg/ulash', {}).then(function (d) {
        bar.firstChild.textContent = d.ok ? 'Telegram ulandi' : d.msg;
        if (d.ok) bar.querySelector('.y').remove();
      }).catch(function () { bar.firstChild.textContent = "Ulanib bo'lmadi, qayta urinib ko'ring"; });
    });
    bar.querySelector('.n').addEventListener('click', function () {
      bar.remove();
      try { sessionStorage.setItem('azTgSkip', '1'); } catch (e) {}
    });
  }
})();
