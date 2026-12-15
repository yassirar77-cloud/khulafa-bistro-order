// Khulafa staff apps: install button, keeps the screen awake, "no internet" page when offline.
(function () {
  const app = document.currentScript && document.currentScript.dataset.app;
  const standalone = matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: fullscreen)').matches
                     || navigator.standalone === true;

  if ('serviceWorker' in navigator) {
    addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
  }

  // Screens that stay on all day: never let the tablet or TV go to sleep
  if (['cashier', 'kitchen', 'board'].includes(app) && 'wakeLock' in navigator) {
    let lock = null;
    const keepAwake = async () => {
      if (document.visibilityState !== 'visible' || lock) return;
      try { lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { lock = null; }); } catch (e) {}
    };
    document.addEventListener('visibilitychange', keepAwake);
    ['click', 'touchstart'].forEach(ev => document.addEventListener(ev, keepAwake, {passive: true}));
    keepAwake();
  }

  if (standalone) return;

  const btn = document.createElement('button');
  btn.textContent = '📲 Pasang app';
  btn.style.cssText = 'position:fixed;right:14px;bottom:14px;z-index:99;padding:12px 18px;font-size:16px;font-weight:700;' +
    'border:0;border-radius:12px;background:#16a34a;color:#fff;box-shadow:0 4px 14px rgba(0,0,0,.35);cursor:pointer;display:none';
  const help = document.createElement('div');
  help.style.cssText = 'position:fixed;left:14px;right:14px;bottom:70px;z-index:99;background:#1a2028;color:#eef1f5;border:1px solid #2c3541;' +
    'border-radius:12px;padding:14px;font:15px/1.5 system-ui,sans-serif;display:none';
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  help.innerHTML = ios
    ? '<b>Pasang di iPhone / iPad:</b> buka di <b>Safari</b>, tekan butang <b>Kongsi</b> (⬆) di bawah, pilih <b>“Add to Home Screen”</b>, tekan <b>Add</b>.'
    : '<b>Pasang:</b> tekan menu <b>⋮</b> Chrome di atas kanan, pilih <b>“Install app”</b> atau <b>“Add to Home screen”</b>.';
  let prompt = null;
  const wanted = /[?&]install=1/.test(location.search) || app === 'staff';   // never over the buttons during service
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); prompt = e; if (wanted) btn.style.display = 'block'; });
  addEventListener('appinstalled', () => { btn.remove(); help.remove(); });
  btn.onclick = async () => {
    if (prompt) { prompt.prompt(); await prompt.userChoice.catch(() => {}); prompt = null; btn.style.display = 'none'; return; }
    help.style.display = help.style.display === 'none' ? 'block' : 'none';
  };
  addEventListener('DOMContentLoaded', () => {
    document.body.append(btn, help);
    if (/[?&]install=1/.test(location.search)) {      // opened from the /apps page or its QR code
      btn.style.display = 'block';
      if (ios) help.style.display = 'block';
    }
  });
})();
