// Yandex xarita sayt ichida: faqat Azima'dagi salon va do'konlar ko'rinadi. Kalit bo'lmasa oddiy Yandex vidjeti chiqadi.
(function () {
  var CENTER = [67.8981, 38.2667], loading;
  // har biri alohida: Yandex noma'lum teg uchragan bandni butunlay tashlab yuboradi
  var CLEAN = ['poi', 'transit_location', 'transit_stop', 'transit_entrance', 'transit_line', 'transit_schema'].map(function (t) {
    return {tags: {any: [t]}, stylers: [{visibility: 'off'}]};
  });

  function api(key) {
    return loading = loading || new Promise(function (ok, no) {
      if (!key) return no();
      var s = document.createElement('script'), late = setTimeout(no, 15000);
      s.src = 'https://api-maps.yandex.ru/v3/?apikey=' + encodeURIComponent(key) + '&lang=ru_RU';
      s.onerror = no;
      s.onload = function () { window.ymaps3 ? ymaps3.ready.then(function () { clearTimeout(late); ok(ymaps3); }, no) : no(); };
      document.head.appendChild(s);
    });
  }
  function widget(box, at, dots, zoom) {
    var f = document.createElement('iframe'), q = '?ll=' + at.join(',') + '&z=' + (zoom || 15);
    if (dots.length) q += '&pt=' + dots.slice(0, 50).map(function (p) { return p.join(',') + ',pm2rdm'; }).join('~');
    f.src = 'https://yandex.uz/map-widget/v1/' + q;
    f.title = 'Xarita';
    f.loading = 'lazy';
    box.replaceChildren(f);
  }
  function make(y, box, at, zoom) {
    box.replaceChildren();
    var map = new y.YMap(box, {location: {center: at, zoom: zoom}, mode: 'vector'});
    map.addChild(new y.YMapDefaultSchemeLayer({customization: CLEAN}));
    map.addChild(new y.YMapDefaultFeaturesLayer());
    return map;
  }
  function pin(kind, label) {
    var el = document.createElement(kind === 'pick' ? 'div' : 'button');
    el.className = 'mp-pin ' + kind;
    if (el.type) el.type = 'button';
    el.appendChild(document.createElement('i'));
    if (label) { var b = document.createElement('span'); b.textContent = label; el.appendChild(b); }
    return el;
  }

  // ---------- hamma joylar ----------
  document.querySelectorAll('[data-map]').forEach(function (box) {
    var pts = JSON.parse(box.dataset.map), root = box.closest('.mp'), first = pts.find(function (p) { return p.id === box.dataset.focus; });
    var map, marks = {}, kind = '', at = first ? first.at : pts.length ? pts[0].at : CENTER;
    function card(id) { return root.querySelector('[data-place="' + id + '"]'); }
    function pick(id, scroll) {
      root.querySelectorAll('[data-place]').forEach(function (c) { c.classList.toggle('on', c.dataset.place === id); });
      Object.keys(marks).forEach(function (k) { marks[k].el.classList.toggle('on', k === id); });
      if (scroll && card(id)) card(id).scrollIntoView({block: 'nearest', inline: 'center', behavior: 'smooth'});
    }
    function show(p) {
      if (map) map.setLocation({center: p.at, zoom: 16, duration: 400});
      else widget(box, p.at, [p.at], 16);
      pick(p.id);
      box.scrollIntoView({block: 'nearest', behavior: 'smooth'});
    }
    root.querySelectorAll('[data-go]').forEach(function (b) {
      b.addEventListener('click', function () { show(pts.find(function (p) { return p.id === b.dataset.go; })); });
    });
    root.querySelectorAll('[data-kind]').forEach(function (b) {
      b.addEventListener('click', function () {
        kind = b.dataset.kind;
        root.querySelectorAll('[data-kind]').forEach(function (x) { x.classList.toggle('on', x === b); });
        root.querySelectorAll('[data-place]').forEach(function (c) { c.hidden = !!kind && c.dataset.type !== kind; });
        pts.forEach(function (p) { if (marks[p.id]) marks[p.id].el.hidden = !!kind && p.kind !== kind; });
        if (!map) { var l = pts.filter(function (p) { return !kind || p.kind === kind; }); widget(box, l.length ? l[0].at : at, l.map(function (p) { return p.at; }), 13); }
      });
    });
    if (first) pick(first.id);
    api(box.dataset.key).then(function (y) {
      map = make(y, box, at, first ? 16 : 13);
      pts.forEach(function (p) {
        var el = pin(p.kind, p.name);
        el.setAttribute('aria-label', p.name);
        el.classList.toggle('on', !!first && p.id === first.id);
        el.addEventListener('click', function () { pick(p.id, true); });
        marks[p.id] = {el: el};
        map.addChild(new y.YMapMarker({coordinates: p.at}, el));
      });
      if (!first && pts.length > 1) {
        var x = pts.map(function (p) { return p.at[0]; }), z = pts.map(function (p) { return p.at[1]; });
        var w = Math.max.apply(0, x) - Math.min.apply(0, x) || .01, h = Math.max.apply(0, z) - Math.min.apply(0, z) || .01;
        map.setLocation({bounds: [[Math.min.apply(0, x) - w * .2, Math.max.apply(0, z) + h * .2], [Math.max.apply(0, x) + w * .2, Math.min.apply(0, z) - h * .2]]});
      }
    }).catch(function () { map = null; widget(box, at, first ? [first.at] : pts.map(function (p) { return p.at; }), first ? 16 : 13); });
  });

  // ---------- joy belgilash ----------
  document.querySelectorAll('[data-pick]').forEach(function (box) {
    var root = box.closest('.mp-pick'), lat = root.querySelector('[name=lat]'), lng = root.querySelector('[name=lng]');
    var note = root.querySelector('.mp-note'), clear = root.querySelector('.mp-clear'), map, mark, y;
    function has() { return lat.value !== '' && lng.value !== ''; }
    function at() { return has() ? [+lng.value, +lat.value] : CENTER; }
    function say(t) { note.textContent = t; }
    function state() {
      clear.hidden = !has();
      say(has() ? 'Joy belgilandi.' + (map ? ' Belgini surib aniqlashtirishingiz mumkin.' : ' Saqlashni unutmang.') : map ? 'Binongiz ustiga bosing.' : '«Turgan joyim» ni salonda turib bosing.');
    }
    function put(c, fly) {
      lng.value = (+c[0]).toFixed(6); lat.value = (+c[1]).toFixed(6);
      draw();
      if (map && fly) map.setLocation({center: at(), zoom: 17, duration: 400});
      if (!map) widget(box, at(), [at()], 17);
      state();
    }
    function draw() {
      if (!map) return;
      if (!has()) { if (mark) map.removeChild(mark); mark = null; return; }
      if (mark) return mark.update({coordinates: at()});
      mark = new y.YMapMarker({coordinates: at(), draggable: true, onDragEnd: function (c) { put(c); }}, pin('pick'));
      map.addChild(mark);
    }
    clear.addEventListener('click', function () {
      lat.value = lng.value = '';
      draw();
      if (!map) widget(box, CENTER, [], 13);
      state();
    });
    root.querySelector('.mp-me').addEventListener('click', function () {
      if (!navigator.geolocation) return say('Qurilma joylashuvni aniqlay olmaydi.');
      say('Joylashuv aniqlanmoqda…');
      navigator.geolocation.getCurrentPosition(function (p) {
        put([p.coords.longitude, p.coords.latitude], true);
        if (p.coords.accuracy > 80) say('Joy taxminiy (±' + Math.round(p.coords.accuracy) + ' m). ' + (map ? 'Belgini binongiz ustiga suring.' : 'Ochiq joyda qayta bosib ko\'ring.'));
      }, function (e) {
        say(e.code === 1 ? 'Joylashuvga ruxsat berilmagan. Sozlamadan ruxsat bering.' : 'Joylashuv aniqlanmadi. GPS ni yoqib, qayta urinib ko\'ring.');
      }, {enableHighAccuracy: true, timeout: 15000});
    });
    api(box.dataset.key).then(function (ym) {
      y = ym;
      map = make(y, box, at(), has() ? 16 : 13);
      map.addChild(new y.YMapListener({layer: 'any', onClick: function (o, e) { put(e.coordinates); }}));
      draw(); state();
    }).catch(function () { map = null; widget(box, at(), has() ? [at()] : [], has() ? 16 : 13); state(); });
  });
})();
