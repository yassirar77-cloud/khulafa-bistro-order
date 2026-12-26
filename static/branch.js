// Which restaurant branch this screen belongs to. Chosen once per device (or by ?branch=),
// then every order list, TV board, sales page and QR sheet shows only that branch.
(function () {
  const q = new URLSearchParams(location.search).get('branch');
  if (q) try { localStorage.setItem('kb_branch', q); } catch (e) {}
  let b = q;
  try { b = b || localStorage.getItem('kb_branch'); } catch (e) {}
  // The Aisha Cashier app and a restaurant that subscribes to Aisha belong to no Khulafa branch:
  // without their own code they go to the code screen (/mula), never to Khulafa's screens.
  let other = /AishaCashierApp/.test(navigator.userAgent);
  try { other = other || localStorage.getItem('kb_shop') === '1'; } catch (e) {}
  const toCode = () => { if (location.pathname !== '/mula') location.replace('/mula'); };
  if (other && !b) return toCode();
  window.BRANCH = (b || 'bistro').toLowerCase();
  window.BRANCH_NAME = 'Khulafa Bistro';

  // Every call to the staff APIs carries the branch, without changing each page's code
  const scoped = u => /^\/api\/(kds|board|manager)\b/.test(u);
  const add = u => u + (u.includes('?') ? '&' : '?') + 'branch=' + encodeURIComponent(window.BRANCH);
  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    if (typeof input === 'string' && scoped(input)) input = add(input);
    return realFetch(input, init);
  };

  function chip(name, shop) {
    const a = document.createElement('a');
    a.id = 'branch-chip';
    a.href = shop ? '/mula' : '/pilih?next=' + encodeURIComponent(location.pathname);
    a.textContent = '📍 ' + name + ' ▾';
    a.title = shop ? 'Tukar restoran' : 'Tukar cawangan';
    a.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);bottom:10px;z-index:98;background:#0f766e;color:#fff;' +
      'padding:8px 14px;border-radius:999px;font:600 14px system-ui,sans-serif;text-decoration:none;box-shadow:0 3px 10px rgba(0,0,0,.35);opacity:.92';
    document.body.appendChild(a);
    const st = document.createElement('style');           // never on a printed page
    st.textContent = '@media print { #branch-chip { display: none !important; } }';
    document.head.appendChild(st);
  }
  function rename(name) {
    // the page titles and headings say "Khulafa Bistro": show this branch's name instead
    // (a subscriber restaurant's pages say nothing of Khulafa at all: a bare "Khulafa" becomes its name too)
    const swap = s => s.replace(/Khulafa Bistro/g, name).replace(/KHULAFA BISTRO/g, name.toUpperCase())
                       .replace(/Khulafa/g, window.BRANCH_SHOP ? name : 'Khulafa');
    const seen = window.BRANCH_SHOP ? /khulafa/i : /khulafa bistro/i;
    document.title = swap(document.title);
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) if (seen.test(n.nodeValue)) n.nodeValue = swap(n.nodeValue);
    new MutationObserver(() => { if (seen.test(document.title)) document.title = swap(document.title); })
      .observe(document.querySelector('title') || document.head, {childList: true, subtree: true, characterData: true});
  }
  realFetch('/api/branches?me=' + encodeURIComponent(window.BRANCH)).then(r => r.json()).then(d => {
    const me = d.branches.find(x => x.id === window.BRANCH && x.ready);
    if (!me && other) { try { localStorage.removeItem('kb_branch'); } catch (e) {} return toCode(); }
    if (!me) { window.BRANCH = 'bistro'; try { localStorage.setItem('kb_branch', 'bistro'); } catch (e) {} }
    window.BRANCH_NAME = (me || d.branches[0]).name;
    window.BRANCH_SHOP = !!(me && me.shop);
    try { if (window.BRANCH_SHOP) localStorage.setItem('kb_shop', '1'); } catch (e) {}
    const go = () => { if (window.BRANCH !== 'bistro') rename(window.BRANCH_NAME); chip(window.BRANCH_NAME, window.BRANCH_SHOP); };
    document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', go) : go();
  }).catch(() => {});
})();
