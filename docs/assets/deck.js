/*
 * Dear 小墨正式官网 · 《夜航》共享演示引擎
 * 实现：七页以内的单屏叙事、键盘/点按/滑动换页、页码与进度；
 * 负责：导航、焦点隔离和动效状态，不负责：注册登录或任何业务请求（由同目录 portal.js 独立处理）。
 * 对外暴露：无全局 API；扫描 [data-deck] 与 .slide，生成 [data-deck-dots] 内的圆点。
 * 依赖：现代浏览器的 classList / inert / history.replaceState；无第三方库。
 * 设计取舍：所有页面本来就在 DOM 中，归隐藏页同时设 inert；禁用动效时只切换可见性。
 */
(function () {
  'use strict';

  function onReady(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn, { once: true });
    else fn();
  }

  onReady(function () {
    var deck = document.querySelector('[data-deck]');
    if (!deck) return;

    var slides = Array.prototype.slice.call(deck.querySelectorAll(':scope > .slide'));
    if (!slides.length) return;

    var total = slides.length;
    var index = 0;
    var dotsWrap = document.querySelector('[data-deck-dots]');
    var currentEls = Array.prototype.slice.call(document.querySelectorAll('[data-current]'));
    var totalEls = Array.prototype.slice.call(document.querySelectorAll('[data-total]'));
    var progress = document.querySelector('[data-progress]');
    var prevBtns = Array.prototype.slice.call(document.querySelectorAll('[data-deck-prev]'));
    var nextBtns = Array.prototype.slice.call(document.querySelectorAll('[data-deck-next]'));
    var dots = [];

    totalEls.forEach(function (node) { node.textContent = String(total).padStart(2, '0'); });

    function titleOf(slide) {
      return slide.getAttribute('data-title') || (slide.querySelector('h1, h2, h3') || {}).textContent || '';
    }

    if (dotsWrap) {
      slides.forEach(function (slide, i) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'deck-dot';
        b.setAttribute('data-go-index', String(i));
        b.setAttribute('aria-label', '第 ' + (i + 1) + ' 页：' + titleOf(slide).trim());
        var mark = document.createElement('span');
        mark.setAttribute('aria-hidden', 'true');
        b.appendChild(mark);
        dotsWrap.appendChild(b);
        dots.push(b);
      });
    }

    var live = document.querySelector('[data-deck-live]');
    if (!live) {
      live = document.createElement('p');
      live.className = 'sr-only';
      live.setAttribute('aria-live', 'polite');
      live.setAttribute('data-deck-live', '');
      document.body.appendChild(live);
    }

    function slideIndex(value) {
      if (typeof value === 'number') return value;
      if (/^\d+$/.test(String(value))) return Number(value);
      var id = String(value).replace(/^#/, '');
      for (var i = 0; i < total; i += 1) if (slides[i].id === id) return i;
      return -1;
    }

    function apply(initial) {
      slides.forEach(function (slide, i) {
        var active = i === index;
        slide.classList.toggle('is-active', active);
        slide.setAttribute('aria-hidden', active ? 'false' : 'true');
        if (active) slide.removeAttribute('inert'); else slide.setAttribute('inert', '');
      });
      dots.forEach(function (dot, i) {
        dot.classList.toggle('is-active', i === index);
        if (i === index) dot.setAttribute('aria-current', 'step'); else dot.removeAttribute('aria-current');
      });
      currentEls.forEach(function (node) { node.textContent = String(index + 1).padStart(2, '0'); });
      if (progress) progress.style.transform = 'scaleX(' + ((index + 1) / total) + ')';
      prevBtns.forEach(function (b) { b.disabled = index === 0; });
      nextBtns.forEach(function (b) { b.disabled = index === total - 1; });
      deck.setAttribute('data-index', String(index));
      deck.setAttribute('data-active', slides[index].id || '');
      var hash = '#' + (slides[index].id || String(index + 1));
      if (window.location.hash !== hash) {
        try { history.replaceState(null, '', hash); } catch (ignore) { /* file:// 也可正常演示 */ }
      }
      if (!initial) {
        slides[index].scrollTop = 0;
        live.textContent = '第 ' + (index + 1) + ' 页，共 ' + total + ' 页：' + titleOf(slides[index]).trim();
      }
    }

    function goTo(value, step) {
      var next = slideIndex(value);
      if (next < 0 || next >= total) return false;
      if (next === index) return true;
      index = next;
      deck.setAttribute('data-step', step < 0 ? 'prev' : 'next');
      apply(false);
      return true;
    }

    function initialIndex() {
      var fromHash = slideIndex(window.location.hash);
      return fromHash >= 0 ? fromHash : 0;
    }

    index = initialIndex();
    apply(true);

    document.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      var stepBtn = target.closest('[data-deck-prev], [data-deck-next]');
      if (stepBtn) {
        if (stepBtn.hasAttribute('data-deck-prev')) goTo(index - 1, -1);
        else goTo(index + 1, 1);
        return;
      }
      var dotBtn = target.closest('[data-go-index]');
      if (dotBtn) { goTo(Number(dotBtn.getAttribute('data-go-index')), 1); return; }
      var link = target.closest('a[data-go], a[href^="#"]');
      if (!link) return;
      var value = link.getAttribute('data-go') || link.getAttribute('href');
      if (slideIndex(value) < 0) return;
      event.preventDefault();
      goTo(value, 1);
      var headerLink = link.closest('.topbar, .masthead, .site-header');
      if (headerLink) {
        deck.focus({ preventScroll: true });
      }
    });

    document.addEventListener('keydown', function (event) {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      var target = event.target instanceof Element ? event.target : null;
      // 文本录入保持原生按键；按钮/链接仅保留空格的原生激活，方向键等仍可翻页。
      // 这样用户刚点过“下一页”或圆点后，不必先点空白处就能接着用键盘。
      if (target && target.closest('input, textarea, select, [contenteditable="true"], [role="tab"]')) return;
      var key = event.key;
      if (key === ' ' && target && target.closest('button, a')) return;
      var active = slides[index];
      if (key === 'ArrowRight' || key === 'PageDown') { event.preventDefault(); goTo(index + 1, 1); }
      else if (key === 'ArrowLeft' || key === 'PageUp') { event.preventDefault(); goTo(index - 1, -1); }
      else if (key === ' ' && !(target && target.closest('[data-scrollable]'))) { event.preventDefault(); goTo(index + 1, 1); }
      else if (key === 'Home') { event.preventDefault(); goTo(0, -1); }
      else if (key === 'End') { event.preventDefault(); goTo(total - 1, 1); }
      else if ((key === 'ArrowDown' || key === 'ArrowUp') && !active.hasAttribute('data-scrollable')) {
        event.preventDefault(); goTo(index + (key === 'ArrowDown' ? 1 : -1), key === 'ArrowDown' ? 1 : -1);
      }
    });

    window.addEventListener('hashchange', function () {
      var fromHash = slideIndex(window.location.hash);
      if (fromHash >= 0 && fromHash !== index) { var forward = fromHash > index; index = fromHash; deck.setAttribute('data-step', forward ? 'next' : 'prev'); apply(false); }
    });

    // 鼠标滚轮仅在非账户页用于翻页；滚轮阈值防触控板惯性连翻。
    var wheelLock = 0;
    deck.addEventListener('wheel', function (event) {
      if (Math.abs(event.deltaY) < Math.abs(event.deltaX)) return;
      // 内容比视口长时（如手机上的「开始」和账户页）把滚轮还给页面本身。
      var current = slides[index];
      var overflowY = window.getComputedStyle(current).overflowY;
      // 只有真的可纵向滚动才让出滚轮；剪纸插画/光晕的视觉溢出不能吞掉翻页手势。
      if ((overflowY === 'auto' || overflowY === 'scroll') && current.scrollHeight > current.clientHeight + 2) return;
      event.preventDefault();
      var now = Date.now();
      if (now < wheelLock) return;
      if (Math.abs(event.deltaY) < 18) return;
      wheelLock = now + 720;
      if (event.deltaY > 0) goTo(index + 1, 1); else goTo(index - 1, -1);
    }, { passive: false });

    // 横向轻扫只处理触摸；不以指针捕获妨碍账户表单。
    var touchStart = null;
    deck.addEventListener('touchstart', function (event) {
      var t = event.target instanceof Element ? event.target : null;
      if (!t || t.closest('input, textarea, select, button, a')) { touchStart = null; return; }
      if (event.touches.length !== 1) { touchStart = null; return; }
      touchStart = { x: event.touches[0].clientX, y: event.touches[0].clientY };
    }, { passive: true });
    deck.addEventListener('touchend', function (event) {
      if (!touchStart || !event.changedTouches.length) return;
      var dx = event.changedTouches[0].clientX - touchStart.x;
      var dy = event.changedTouches[0].clientY - touchStart.y;
      touchStart = null;
      if (Math.abs(dx) < 56 || Math.abs(dx) < Math.abs(dy) * 1.35) return;
      if (dx < 0) goTo(index + 1, 1); else goTo(index - 1, -1);
    }, { passive: true });
  });
})();
