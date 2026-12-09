import { createTimeline } from 'animejs';

export function mountPortfolioEffects(root) {
  const byId = (id) => root.querySelector(`#${id}`);
  const events = new AbortController();
  const observers = [];
  const frames = new Set();
  const timers = new Set();
  const disposers = [];

  function listen(target, type, handler, options) {
    target.addEventListener(type, handler, { ...options, signal: events.signal });
  }

  function observe(handler, options) {
    const observer = new IntersectionObserver(handler, options);
    observers.push(observer);
    return observer;
  }

  function nextFrame(handler) {
    const frame = window.requestAnimationFrame((time) => {
      frames.delete(frame);
      handler(time);
    });
    frames.add(frame);
  }

  function delay(handler, duration) {
    const timer = window.setTimeout(() => {
      timers.delete(timer);
      handler();
    }, duration);
    timers.add(timer);
  }

  function cleanup() {
    events.abort();
    observers.forEach((observer) => observer.disconnect());
    frames.forEach((frame) => window.cancelAnimationFrame(frame));
    timers.forEach((timer) => window.clearTimeout(timer));
    disposers.forEach((dispose) => dispose());
  }

  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* Keep the section indicator in sync with scrolling and mobile navigation. */
  (function () {
    var island = byId('island'), isl = island.querySelector('.isl'), nav = byId('isl-nav');
    var toggle = byId('isl-toggle'), slider = nav.querySelector('.slider');
    const sectionLinks = island.querySelectorAll('a[href^="#"]');
    var links = {}, active = null;
    nav.querySelectorAll('a').forEach(function (a) { links[a.getAttribute('href').slice(1)] = a; });
    function slide(a) {
      if (!a) { slider.style.opacity = 0; return; }
      slider.style.opacity = 1; slider.style.width = a.offsetWidth + 'px'; slider.style.transform = 'translateX(' + a.offsetLeft + 'px)';
    }
    function setActive(id) {
      active = links[id] || null;
      sectionLinks.forEach(function (link) {
        const isCurrent = link.getAttribute('href') === '#' + id;
        link.classList.toggle('active', isCurrent);
        if (isCurrent) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
      slide(active);
    }
    nav.querySelectorAll('a').forEach(function (a) {
      listen(a, 'pointerenter', function () { slide(a); });
    });
    function setMenu(open) {
      island.classList.toggle('open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    }
    sectionLinks.forEach((link) => listen(link, 'click', () => setMenu(false)));
    listen(nav, 'pointerleave', function () { slide(active); });
    listen(isl, 'transitionend', function (e) { if (e.target === nav) slide(active); });
    listen(toggle, 'click', () => setMenu(!island.classList.contains('open')));
    listen(document, 'pointerdown', (event) => {
      if (island.classList.contains('open') && !island.contains(event.target)) setMenu(false);
    });
    listen(island, 'keydown', (event) => {
      if (event.key === 'Escape' && island.classList.contains('open')) {
        setMenu(false);
        toggle.focus();
      }
    });
    function onScroll() {
      const y = window.scrollY;
      island.classList.toggle('compact', y > 140);
      if (y < 200) setActive('');
    }
    listen(window, 'scroll', onScroll, { passive: true }); onScroll();
    if ('IntersectionObserver' in window) {
      var spy = observe(function (entries) {
        entries.forEach(function (en) { if (en.isIntersecting && window.scrollY >= 200) setActive(en.target.id); });
      }, { rootMargin: '-45% 0px -50% 0px' });
      root.querySelectorAll('main section[id]').forEach(function (sec) { spy.observe(sec); });
    }
  })();

  if (!reduced) {
    const hero = root.querySelector('.hero');
    const entrance = createTimeline({ defaults: { ease: 'outCubic' } })
      .add(hero.querySelector('.hero-intro'), { opacity: [0, 1], duration: 240 }, 0)
      .add(hero.querySelector('.hero-name'), { y: ['125%', '0%'], duration: 520 }, 110)
      .add(hero.querySelector('.hero-role'), { y: ['125%', '0%'], duration: 500 }, 260)
      .add(hero.querySelector('.hero-availability'), { opacity: [0, 1], duration: 300 }, 590);
    disposers.push(() => entrance.revert());
  }

  const initialSection = document.getElementById(window.location.hash.slice(1));
  if (window.location.hash && initialSection) {
    nextFrame(() => initialSection.scrollIntoView({ behavior: 'instant' }));
  }

  if (reduced) return cleanup;

  const bar = byId('progress');
  const aboutPhoto = root.querySelector('.about-media');
  let scrollFramePending = false;

  function updateScrollEffects() {
    scrollFramePending = false;
    const viewportHeight = window.innerHeight;
    const scrollRange = document.documentElement.scrollHeight - viewportHeight;
    const photo = aboutPhoto.getBoundingClientRect();
    const progress = scrollRange > 0 ? Math.max(0, Math.min(1, window.scrollY / scrollRange)) : 0;
    bar.style.transform = `scaleX(${progress})`;

    if (photo.bottom > 0 && photo.top < viewportHeight) {
      const photoProgress = (photo.top * 2 + photo.height - viewportHeight) / (photo.height + viewportHeight);
      const drift = photoProgress * Math.min(22, photo.height * .045);
      aboutPhoto.style.setProperty('--photo-drift', `${drift.toFixed(2)}px`);
    }
  }

  function scheduleScrollEffects() {
    if (scrollFramePending) return;
    scrollFramePending = true;
    nextFrame(updateScrollEffects);
  }

  listen(window, 'scroll', scheduleScrollEffects, { passive: true });
  listen(window, 'resize', scheduleScrollEffects);
  scheduleScrollEffects();
  disposers.push(() => {
    aboutPhoto.style.removeProperty('--photo-drift');
    bar.style.removeProperty('transform');
  });


  /* Role text streams in token by token, like model output */
  var typed = byId('typed');
  var phrases = ['NLP models', 'RAG pipelines', 'computer vision systems', 'compliance auditors', 'ML-powered web apps'];
  var pi = 0;
  function stream() {
    var text = phrases[pi], pos = 0;
    typed.textContent = '';
    (function next() {
      pos = Math.min(text.length, pos + 1 + Math.floor(Math.random() * 3));
      typed.textContent = text.slice(0, pos);
      if (pos < text.length) delay(next, 60 + Math.random() * 110);
      else delay(function () { pi = (pi + 1) % phrases.length; stream(); }, 2200);
    })();
  }
  delay(function () { pi = 1; stream(); }, 1200);


  if ('IntersectionObserver' in window) {
    root.classList.add('js-anim');
    var io = observe(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        en.target.classList.add('in');
        io.unobserve(en.target);
      });
    }, { threshold: 0.04 });
    root.querySelectorAll('[data-reveal]').forEach(function (el) { io.observe(el); });
    disposers.push(() => {
      root.classList.remove('js-anim');
      root.querySelectorAll('[data-reveal].in').forEach((element) => element.classList.remove('in'));
    });
  }
  return cleanup;
}
