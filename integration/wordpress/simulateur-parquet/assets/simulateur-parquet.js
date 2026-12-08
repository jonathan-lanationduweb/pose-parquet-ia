/* Simulateur Parquet — amélioration progressive des iframes [simulateur_parquet].
 * Sans ce script, l'iframe fonctionne déjà. Avec lui : état de chargement, message clair si le
 * simulateur ne répond pas, bouton plein écran. Plusieurs simulateurs par page : chacun n'écoute
 * QUE les messages de SA propre iframe, venant de l'origine configurée par l'administrateur. */
(function () {
  'use strict';
  var READY_TIMEOUT_MS = 15000;
  var SOURCE = 'pose-parquet-visualizer';
  var TYPES = ['READY', 'ROOM_SELECTED', 'PHOTO_IMPORTED', 'ANALYSIS_COMPLETED', 'PRODUCT_SELECTED',
    'FAVORITE_ADDED', 'FAVORITE_REMOVED', 'COMPARE_OPENED', 'SHARE_REQUESTED', 'DOWNLOAD_COMPLETED',
    'PRODUCT_PAGE_REQUESTED', 'FLOOR_EDIT_STARTED', 'FLOOR_EDIT_APPLIED', 'PROPOSAL_KEPT', 'COMMAND_RESULT'];
  var instances = [];

  function validEvent(data) {
    return !!data && typeof data === 'object' && !Array.isArray(data) && data.source === SOURCE &&
      data.version === 1 && TYPES.indexOf(data.type) !== -1 && !!data.payload && typeof data.payload === 'object';
  }

  function setup(root) {
    if (root.getAttribute('data-spq-ready')) return;
    root.setAttribute('data-spq-ready', '1');
    var frame = root.querySelector('iframe');
    var status = root.querySelector('.spq-status');
    var text = root.querySelector('.spq-status-text');
    var origin = root.getAttribute('data-spq-origin') || '';
    if (!frame || !status || !/^https?:\/\/[^/]+$/.test(origin)) return;
    root.classList.add('spq-js');
    var state = { root: root, frame: frame, origin: origin, ready: false, timer: 0 };

    function unavailable() {
      if (state.ready) return;
      root.classList.add('spq-unavailable');
      text.textContent = 'Le simulateur est momentanément indisponible. Réessayez dans quelques minutes.';
      var retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'spq-retry';
      retry.textContent = 'Réessayer';
      retry.addEventListener('click', function () {
        root.classList.remove('spq-unavailable');
        text.textContent = 'Ouverture du simulateur…';
        retry.remove();
        var src = frame.src; frame.src = 'about:blank'; frame.src = src;
        arm();
      });
      status.appendChild(retry);
    }
    function arm() {
      clearTimeout(state.timer);
      state.timer = setTimeout(unavailable, READY_TIMEOUT_MS);
    }
    // Lazy iframes: start the countdown only once the iframe is actually requested.
    if (frame.loading === 'lazy' && 'IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (entries) {
        if (entries.some(function (e) { return e.isIntersecting; })) { io.disconnect(); arm(); }
      }, { rootMargin: '200px' });
      io.observe(root);
    } else {
      arm();
    }

    var fs = root.querySelector('.spq-fullscreen');
    var target = root.querySelector('.spq-frame');
    if (fs && target && (target.requestFullscreen || target.webkitRequestFullscreen)) {
      fs.hidden = false;
      fs.addEventListener('click', function () {
        var req = target.requestFullscreen || target.webkitRequestFullscreen;
        try { var p = req.call(target); if (p && p.catch) p.catch(function () {}); } catch (e) { /* refused by browser */ }
      });
    }
    state.onEvent = function (data) {
      if (data.type === 'READY') {
        state.ready = true;
        clearTimeout(state.timer);
        root.classList.add('spq-loaded');
        root.classList.remove('spq-unavailable');
      }
      try { root.dispatchEvent(new CustomEvent('simulateur-parquet:' + data.type.toLowerCase(), { detail: data.payload, bubbles: true })); } catch (e) { /* old browsers */ }
    };
    instances.push(state);
  }

  window.addEventListener('message', function (event) {
    for (var i = 0; i < instances.length; i++) {
      var s = instances[i];
      if (event.origin === s.origin && event.source === s.frame.contentWindow && validEvent(event.data)) {
        s.onEvent(event.data);
        return;
      }
    }
  });

  function init() {
    var roots = document.querySelectorAll('.spq-embed');
    for (var i = 0; i < roots.length; i++) setup(roots[i]);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
