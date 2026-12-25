// Yangi xabarlar sahifani yangilamasdan chiqadi; Enter yuboradi, Shift+Enter yangi qator.
(function () {
  var es, busy = false, again = false, bell = document.getElementById('bell');
  var parts = function () { return document.querySelectorAll('[data-live]'); };
  function down(f) { f.scrollTop = f.scrollHeight; }
  document.querySelectorAll('[data-feed]').forEach(down);

  function count(n) {
    if (!bell) return;
    var d = bell.querySelector('.dot');
    if (!n) { if (d) d.remove(); return; }
    if (!d) { d = document.createElement('span'); d.className = 'dot'; bell.appendChild(d); }
    d.textContent = n;
  }
  function swap(html) {
    var doc = new DOMParser().parseFromString(html, 'text/html');
    parts().forEach(function (el) {
      var n = doc.getElementById(el.id);
      if (!n || n.innerHTML === el.innerHTML) return;
      var low = el.scrollHeight - el.scrollTop - el.clientHeight < 80, top = el.scrollTop;
      el.innerHTML = n.innerHTML;
      if (el.hasAttribute('data-feed')) el.scrollTop = low ? el.scrollHeight : top;
    });
    var b = doc.querySelector('#bell .dot');
    count(b ? b.textContent : 0);
  }
  function refresh() {
    if (document.hidden) return Promise.resolve();
    if (busy) { again = true; return Promise.resolve(); }
    busy = true;
    var job = parts().length
      ? fetch(location.href, {headers: {'X-Live': location.pathname}}).then(function (r) {
          if (r.ok && !r.redirected) return r.text().then(swap);
        })
      : fetch('/jonli/soni').then(function (r) { return r.json(); }).then(function (d) { count(d.n); });
    return job.catch(function () {}).then(function () {
      busy = false;
      if (again) { again = false; return refresh(); }
    });
  }
  function open() {
    if (!window.EventSource || es) return;
    es = new EventSource('/jonli');
    es.onopen = function () { if (parts().length) refresh(); };
    es.onmessage = refresh;
    es.onerror = function () { if (es && es.readyState === 2) { es.close(); es = null; } };
  }
  function close() { if (es) { es.close(); es = null; } }
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) return close();
    open(); refresh();
  });
  window.addEventListener('pagehide', close);
  window.addEventListener('pageshow', function (e) { if (e.persisted) { open(); refresh(); } });
  if (!document.hidden) open();
  setInterval(function () {  // ulanish uzilib qolsa ham xabar yo'qolmasin
    if (document.hidden || (es && es.readyState === 1)) return;
    open(); refresh();
  }, 15000);

  function toast(list) {
    var old = document.querySelector('.flash');
    if (old) old.remove();
    if (!list || !list.length) return;
    var box = document.createElement('div');
    box.className = 'flash';
    list.forEach(function (x) { var d = document.createElement('div'); d.className = 'fl-' + x[0]; d.textContent = x[1]; box.appendChild(d); });
    document.body.prepend(box);
    setTimeout(function () { box.remove(); }, 6000);
  }
  document.querySelectorAll('form[data-chat]').forEach(function (form) {
    var sending = false, field = form.querySelector('[name=text]');
    field.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
      if (field.tagName === 'TEXTAREA' && /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent)) return;  // telefonda Enter — yangi qator
      e.preventDefault();
      if (!e.repeat) form.requestSubmit();
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var pic = form.querySelector('[type=file]');
      if (sending || (!field.value.trim() && !(pic && pic.files.length) && !+(form.product_id || {}).value)) return;
      sending = true;
      form.classList.add('busy');
      var sent = field.value;
      fetch(form.action, {method: 'POST', body: new FormData(form), headers: {'X-Live': location.pathname}}).then(function (r) {
        if (!r.ok || r.redirected) throw 0;
        return r.json();
      }).then(function (d) {
        if (!d.same) { location.href = d.url; return; }
        toast(d.flash);
        if (!d.flash.length) {
          var rest = field.value === sent ? '' : field.value;
          form.reset();
          field.value = rest;
          form.querySelectorAll('label.on').forEach(function (l) { l.classList.remove('on'); });
        }
        return refresh().then(function () { document.querySelectorAll('[data-feed]').forEach(down); });
      }).catch(function () {
        toast([['err', "Xabar yuborilmadi. Internetni tekshirib, qayta urinib ko'ring."]]);
      }).then(function () { sending = false; form.classList.remove('busy'); });
    });
  });
})();
