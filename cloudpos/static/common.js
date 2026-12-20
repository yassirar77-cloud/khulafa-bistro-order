// Shared helpers for the MejaPOS screens. Text always goes in with textContent, never as HTML.
'use strict';
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'value') e.value = v;
    else if (k === 'checked' || k === 'disabled' || k === 'selected') e[k] = !!v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return e;
}
function money(sen) {
  sen = Math.round(Number(sen) || 0);
  const neg = sen < 0; sen = Math.abs(sen);
  return (neg ? '-' : '') + Math.floor(sen / 100).toLocaleString('en-MY') + '.' + String(sen % 100).padStart(2, '0');
}
function toSen(text) {
  const n = Number(String(text).replace(/,/g, '').trim());
  return Number.isFinite(n) ? Math.round(n * 100) : NaN;
}
function waitText(s) {
  s = Math.max(0, s | 0);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m`;
}
let toastTimer;
function toast(msg, bad) {
  document.querySelectorAll('.toast').forEach(t => t.remove());
  const t = el('div', {class: 'toast' + (bad ? ' bad' : ''), role: bad ? 'alert' : 'status', text: msg});
  document.body.append(t);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.remove(), bad ? 6000 : 2600);
}
const Auth = {
  key: 'mejapos.token',
  // A support sign-in (MejaPOS owner helping a client) lives only in its own tab, so it never replaces the owner's own sign-in.
  get support() { return !!sessionStorage.getItem(this.key); },
  get token() { return sessionStorage.getItem(this.key) || localStorage.getItem(this.key) || ''; },
  set token(v) {
    const st = this.support ? sessionStorage : localStorage;
    v ? st.setItem(this.key, v) : st.removeItem(this.key);
  },
  // Each browser tab keeps its own outlet, so switching outlet in one tab never changes another tab.
  // (a support tab never reads or writes the owner's own outlet)
  get outlet() { return sessionStorage.getItem('mejapos.outlet') || (this.support ? '' : localStorage.getItem('mejapos.outlet')) || ''; },
  set outlet(v) {
    for (const st of this.support ? [sessionStorage] : [sessionStorage, localStorage]) v ? st.setItem('mejapos.outlet', v) : st.removeItem('mejapos.outlet');
  },
  onExpired: null,
};
async function api(method, url, body) {
  const headers = {};
  if (Auth.token) headers.Authorization = 'Bearer ' + Auth.token;
  if (Auth.outlet) headers['X-Outlet'] = Auth.outlet;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let r;
  try {
    r = await fetch(url, {method, headers, body: body !== undefined ? JSON.stringify(body) : undefined});
  } catch (e) {
    throw new Error('No connection to the server. Check the internet and try again.');
  }
  let data = null;
  try { data = await r.json(); } catch (e) { /* not JSON */ }
  if (r.status === 401 && Auth.token && !url.includes('/login')) {
    Auth.token = '';
    if (Auth.onExpired) Auth.onExpired();
  }
  if (!r.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map(x => x.msg).join('; ');
    const err = new Error(msg || `Server error (${r.status})`);
    err.status = r.status;
    throw err;
  }
  return data;
}
function modal(title, body, buttons) {
  const wrap = el('div', {class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': title});
  const close = () => wrap.remove();
  const bar = el('div', {class: 'row', style: 'margin-top:16px;justify-content:flex-end'});
  for (const b of buttons || [{label: 'Close'}]) {
    const btn = el('button', {class: 'btn ' + (b.cls || ''), text: b.label, onclick: async () => {
      if (!b.run) return close();
      btn.disabled = true;
      try { if (await b.run() !== false) close(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
    }});
    bar.append(btn);
  }
  wrap.append(el('div', {class: 'card'}, el('h2', {text: title}), body, bar));
  wrap.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  document.body.append(wrap);
  const first = wrap.querySelector('input,select,textarea,button');
  if (first) first.focus();
  return close;
}
function confirmBox(title, text, okLabel, run, bad) {
  return modal(title, el('p', {text}), [{label: 'Back'}, {label: okLabel, cls: bad ? 'bad' : 'pri', run}]);
}
// replaceChildren that accepts arrays and skips empty values, like el() does.
(function () {
  const orig = Element.prototype.replaceChildren;
  Element.prototype.replaceChildren = function (...kids) {
    return orig.apply(this, kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false));
  };
})();
