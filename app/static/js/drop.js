(function () {
  function close(d, focus) {
    d.querySelector('.dp-list').hidden = true;
    var b = d.querySelector('.dp-btn');
    b.setAttribute('aria-expanded', 'false');
    if (focus) b.focus();
  }
  document.querySelectorAll('.dp').forEach(function (d) {
    var btn = d.querySelector('.dp-btn'), list = d.querySelector('.dp-list'), input = d.querySelector('input'),
        opts = [].slice.call(list.children);
    function open() {
      document.querySelectorAll('.dp').forEach(function (o) { if (o !== d) close(o); });
      list.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      list.classList.remove('dp-end');
      if (list.getBoundingClientRect().right > document.documentElement.clientWidth - 8) list.classList.add('dp-end');
      (list.querySelector('[aria-selected=true]') || opts[0]).focus();
    }
    function pick(li) {
      var changed = input.value !== li.dataset.v;
      input.value = li.dataset.v;
      opts.forEach(function (o) { o.setAttribute('aria-selected', o === li); });
      btn.querySelector('.dp-v').textContent = li.querySelector('b').textContent;
      btn.querySelector('.dp-i').innerHTML = li.querySelector('.dp-i').innerHTML;
      btn.setAttribute('aria-label', btn.dataset.label + ': ' + li.querySelector('b').textContent);
      close(d, true);
      if (changed && d.hasAttribute('data-submit')) input.form.submit();
    }
    btn.addEventListener('click', function () { list.hidden ? open() : close(d); });
    list.addEventListener('click', function (e) { var li = e.target.closest('li'); if (li) pick(li); });
    d.addEventListener('keydown', function (e) {
      if (list.hidden) { if (e.key === 'ArrowDown') { e.preventDefault(); open(); } return; }
      var i = opts.indexOf(document.activeElement);
      if (e.key === 'Escape') close(d, true);
      else if (e.key === 'Tab') close(d);
      else if (e.key === 'ArrowDown') { e.preventDefault(); opts[(i + 1) % opts.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); opts[(i + opts.length - 1) % opts.length].focus(); }
      else if ((e.key === 'Enter' || e.key === ' ') && i > -1) { e.preventDefault(); pick(opts[i]); }
    });
  });
  document.addEventListener('click', function (e) {
    document.querySelectorAll('.dp').forEach(function (d) { if (!d.contains(e.target)) close(d); });
  });
})();
