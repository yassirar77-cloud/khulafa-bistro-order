'use strict';
Auth.key = 'mejapos.till.token';
const app = document.getElementById('app');
let B = null, tab = 'tables', openBills = [], cur = null, cat = null, sub = null, find = '', poller = null, busy = false;
Auth.onExpired = () => renderLogin();
const can = r => B.rights.includes(r);
const C = () => B.outlet.currency + ' ';

// ------------------------------------------------------------ sign in
function renderLogin() {
  clearInterval(poller);
  let pin = '';
  const code = el('input', {type: 'text', value: localStorage.getItem('mejapos.code') || '', maxlength: 8, autocapitalize: 'characters', style: 'text-transform:uppercase;text-align:center;font-size:20px;letter-spacing:.1em', 'aria-label': 'Outlet code'});
  const dots = el('div', {class: 'stat', style: 'text-align:center;min-height:38px;letter-spacing:.3em', 'aria-live': 'polite'});
  const err = el('p', {class: 'note bad', style: 'display:none', role: 'alert'});
  const show = () => { dots.textContent = '\u25CF'.repeat(pin.length); };
  const go = async () => {
    err.style.display = 'none';
    try {
      const r = await api('POST', '/api/till/login', {outlet_code: code.value, pin});
      Auth.token = r.token; localStorage.setItem('mejapos.code', code.value.toUpperCase().trim());
      await start();
    } catch (e) { pin = ''; show(); err.textContent = e.message; err.style.display = 'block'; }
  };
  const key = k => el('button', {class: 'btn', text: k, 'aria-label': k === '\u232B' ? 'Delete' : k, onclick: () => {
    if (k === '\u232B') pin = pin.slice(0, -1); else if (k === 'OK') return go(); else if (pin.length < 6) pin += k;
    show();
  }});
  const card = el('div', {class: 'card', style: 'max-width:380px;margin:5vh auto'}, el('h1', {style: 'text-align:center', text: 'MejaPOS Till'}), err,
    el('label', {text: 'Outlet code'}), code, el('label', {text: 'Your PIN'}), dots,
    el('div', {class: 'pad'}, ['1', '2', '3', '4', '5', '6', '7', '8', '9', '\u232B', '0', 'OK'].map(key)),
    el('p', {class: 'mut small', style: 'text-align:center'}, 'Owner? ', el('a', {href: '/', text: 'Cloud dashboard'})),
    tabletButton());
  card.addEventListener('keydown', e => { if (e.target === code) return; if (/^\d$/.test(e.key) && pin.length < 6) { pin += e.key; show(); } else if (e.key === 'Backspace') { pin = pin.slice(0, -1); show(); } else if (e.key === 'Enter') go(); });
  app.replaceChildren(el('div', {style: 'padding:12px'}, card));
}

// ------------------------------------------------------------ log out, Back key, tablet settings
function logOut() { Auth.token = ''; cur = null; document.querySelectorAll('.modal').forEach(m => m.remove()); renderLogin(); }
// "Tablet settings" (printers, unpair) only inside the MejaPOS app.
function tabletButton() {
  return window.MejaBridge && MejaBridge.openSettings ? el('button', {class: 'btn sm', text: 'Tablet settings', onclick: () => MejaBridge.openSettings()}) : null;
}
// The phone's Back key (the app calls this): close a window, then leave the bill. false = nothing left to close.
window.tillBack = () => {
  if (hearBox) { const app = window.MejaBridge; if (app && app.cancelListening) app.cancelListening(); closeHearing(); return true; }
  const open = document.querySelectorAll('.modal');
  if (open.length) { open[open.length - 1].remove(); return true; }
  if (cur) { cur = null; refresh(); return true; }
  return false;
};

// ------------------------------------------------------------ shell
async function start() {
  if (!Auth.token) return renderLogin();
  try { B = await api('GET', '/api/till/bootstrap'); } catch (e) { if (!Auth.token) return; return app.replaceChildren(el('p', {class: 'note bad', style: 'margin:20px', text: e.message}), el('button', {class: 'btn', style: 'margin:0 20px', text: 'Try again', onclick: start})); }
  app.replaceChildren(
    el('div', {id: 'bar'}, el('b', {text: B.outlet.name}), el('span', {id: 'shiftPill'}), el('span', {class: 'grow'}), el('span', {class: 'small', text: B.who}),
      can('shift.manage') ? el('button', {class: 'btn sm', text: 'Shift', onclick: shiftMenu}) : null,
      el('button', {class: 'btn sm', text: 'Paid bills', onclick: paidBills}),
      tabletButton(),
      el('button', {class: 'btn sm', style: 'background:#7f1d1d;border-color:#991b1b', text: 'Log out', onclick: logOut})),
    el('div', {id: 'alerts', 'aria-live': 'assertive'}), el('div', {id: 'view'}));
  cur = null;
  await refresh();
  clearInterval(poller);
  poller = setInterval(() => { if (!busy && !document.querySelector('.modal')) refresh(true).catch(() => {}); }, 6000);
}
function shiftPill() {
  const p = document.getElementById('shiftPill');
  if (!p) return;
  const sh = B.shift, due = shiftDue();
  p.replaceChildren(sh ? (due ? el('button', {class: 'btn sm', style: 'background:#b91c1c;border-color:#b91c1c', text: `${dueTime()} - close ${shiftName()} now`, onclick: () => can('shift.manage') ? shiftMenu() : toast('Tell the cashier: it is time to count the cash and close the shift.', true)}) :
    el('span', {class: 'pill ok', text: shiftName() + ' ' + sh.number + ' open'})) :
    el('button', {class: 'btn sm', style: 'background:#b45309;border-color:#b45309', text: 'No shift open - Open shift', onclick: openShift}));
}
// Fixed shift times (e.g. 7 am and 7 pm): when the time comes the cashier is asked to count the cash and close.
const shiftName = () => B.shift && B.shift.period ? B.shift.period + ' shift' : 'Shift';
const shiftDue = () => !!(B.shift && B.shift.due_at && Date.now() >= Date.parse(B.shift.due_at));
const dueTime = () => new Date(Date.parse(B.shift.due_at)).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
let dueAsked = 0;
function askShiftClose() {
  if (!shiftDue() || !can('shift.manage') || busy || document.querySelector('.modal') || Date.now() - dueAsked < 5 * 60000) return;
  dueAsked = Date.now();
  modal(`It is ${dueTime()} - time to close the ${shiftName().toLowerCase()}`, el('div', {}, el('p', {text: 'Count the cash in the drawer now and write the total. The report is e-mailed to the owner as soon as you close, and the next shift opens by itself.'}),
    el('p', {class: 'mut', text: 'Bills still open stay open for the next shift.'})), [{label: 'In 5 minutes'}, {label: 'Count cash and close', cls: 'pri', run: () => { setTimeout(shiftMenu, 0); }}]);
}
async function refresh(quiet) {
  const [orders, problems, boot] = await Promise.all([api('GET', '/api/till/orders'), api('GET', '/api/print-jobs?problems=1'), quiet ? api('GET', '/api/till/bootstrap') : B]);
  if (boot.outlet.menu_version !== B.outlet.menu_version || quiet) { const keep = B; B = boot; if (keep.outlet.menu_version !== B.outlet.menu_version) cat = null; }
  openBills = orders;
  shiftPill();
  if (quiet) askShiftClose();
  const a = document.getElementById('alerts');
  a.replaceChildren(...(problems.length ? [el('div', {class: 'note bad', role: 'alert'}, el('b', {text: `${problems.length} ticket(s) did NOT print: `}),
    problems.slice(0, 3).map(p => p.title).join('; ') + (problems.length > 3 ? ' ...' : '') + '. Tell the kitchen by voice now. ',
    el('button', {class: 'btn sm', text: 'Show', onclick: () => printProblems(problems)}))] : []));
  if (cur) {
    if (!quiet) return drawOrder();
    const fresh = await api('GET', '/api/till/orders/' + cur.id);
    if (JSON.stringify(fresh) !== JSON.stringify(cur)) { cur = fresh; drawOrder(); }
  } else drawHome();
}
async function act(fn, okMsg) {
  if (busy) return;
  busy = true;
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); } finally { busy = false; }
}
function printProblems(list) {
  modal('Tickets that did not print', el('div', {}, list.map(j => el('div', {style: 'padding:8px 0;border-bottom:1px solid var(--line)'}, el('b', {text: j.title}),
    el('div', {class: 'mut small', text: `${j.printer || 'No printer set'} - ${j.error || 'waiting for the tablet'} - ${waitText(j.age_s)} ago`}),
    el('div', {class: 'row', style: 'margin-top:6px'}, j.status !== 'no_printer' ? el('button', {class: 'btn sm pri', text: 'Print again', onclick: e => act(async () => { await api('POST', `/api/print-jobs/${j.id}/retry`); e.target.disabled = true; }, 'Sent again')}) : null,
      el('button', {class: 'btn sm', text: 'Kitchen has it - dismiss', onclick: e => act(async () => { await api('POST', `/api/print-jobs/${j.id}/dismiss`); e.target.closest('div').parentNode.remove(); })})))),
  el('p', {class: 'mut small', style: 'margin-top:10px', text: 'Check: printer on, paper in, tablet with the MejaPOS app on the same Wi-Fi.'})), [{label: 'Close', run: () => { refresh(); }}]);
}

// ------------------------------------------------------------ home: tables / takeaway / delivery
function drawHome() {
  const view = document.getElementById('view');
  const byTable = Object.fromEntries(openBills.filter(o => o.table_id).map(o => [o.table_id, o]));
  const tabBtn = (id, label, n) => el('button', {class: 'btn', 'aria-pressed': tab === id, text: label + (n ? ` (${n})` : ''), onclick: () => { tab = id; drawHome(); }});
  const loose = t => openBills.filter(o => o.order_type === t);
  const kids = [el('div', {class: 'tabs', role: 'group', 'aria-label': 'Order type'}, tabBtn('tables', 'Tables', openBills.filter(o => o.table_id).length), tabBtn('takeaway', 'Takeaway', loose('takeaway').length), tabBtn('delivery', 'Delivery', loose('delivery').length))];
  const billTile = o => el('button', {class: 'tbl ' + (o.held ? 'alert' : o.status === 'billed' ? 'billed' : 'busy'), onclick: () => openOrder(o.id)}, el('b', {text: o.label}),
    el('span', {class: 'small', text: `${C()}${money(o.total)} - ${waitText(o.wait_s)}`}), el('br'),
    el('span', {class: 'small', text: o.held ? 'QR order waiting' : o.status === 'billed' ? 'Bill printed' : o.unsent ? 'Not sent yet' : o.source !== 'till' ? o.source.toUpperCase() + ' order' : ''}));
  if (tab === 'tables') {
    const secs = [...B.sections, {id: null, name: B.sections.length ? 'Other' : ''}];
    for (const s of secs) {
      const ts = B.tables.filter(t => (t.section_id || null) === s.id);
      if (!ts.length) continue;
      if (s.name) kids.push(el('h3', {text: s.name}));
      kids.push(el('div', {class: 'tiles'}, ts.map(t => byTable[t.id] ? billTile(byTable[t.id]) :
        el('button', {class: 'tbl', onclick: () => newOrder({order_type: 'dine_in', table_id: t.id})}, el('b', {text: t.name}), el('span', {class: 'small mut', text: t.seats + ' seats - free'})))));
    }
    if (!B.tables.length) kids.push(el('p', {class: 'mut', text: 'No tables yet. Add them in the cloud dashboard under Floor > Tables.'}));
  } else if (tab === 'takeaway') {
    kids.push(el('div', {class: 'tiles'}, el('button', {class: 'tbl', style: 'border-style:dashed', onclick: () => newOrder({order_type: 'takeaway'})}, el('b', {text: '+ New'}), el('span', {class: 'small mut', text: 'Takeaway / bungkus'})), loose('takeaway').map(billTile)));
  } else {
    kids.push(el('div', {class: 'tiles'}, B.platforms.map(p => el('button', {class: 'tbl', style: 'border-style:dashed', onclick: () => {
      const ref = el('input', {type: 'text', placeholder: 'e.g. 4471'});
      modal('New ' + p.name + ' order', el('div', {}, el('label', {text: 'Order number from the ' + p.name + ' app'}), ref), [{label: 'Back'}, {label: 'Start', cls: 'pri', run: () => newOrder({order_type: 'delivery', platform_id: p.id, label: ref.value.trim() ? `${p.name} ${ref.value.trim()}` : ''})}]);
    }}, el('b', {text: '+ ' + p.name}), el('span', {class: 'small mut', text: 'New delivery order'}))), loose('delivery').map(billTile)));
  }
  view.replaceChildren(...kids);
}
async function newOrder(body) { const o = await act(() => api('POST', '/api/till/orders', body)); if (o) { cur = o; cat = null; sub = null; find = ''; drawOrder(); } }
async function openOrder(id) { const o = await act(() => api('GET', '/api/till/orders/' + id)); if (o) { cur = o; cat = null; sub = null; find = ''; drawOrder(); } }

// ------------------------------------------------------------ one bill
function drawOrder() {
  const view = document.getElementById('view'), o = cur, open = o.status === 'open' || o.status === 'billed';
  const takeaway = o.order_type !== 'dine_in';
  const menu = menuPanel(open, takeaway);
  const lines = o.items.map(i => el('button', {class: 'line ' + i.status, disabled: !open || i.status === 'void', onclick: () => lineMenu(i)}, el('span', {class: 'q', text: i.qty}),
    el('span', {class: 'grow'}, i.name, i.takeaway && !takeaway ? el('span', {class: 'pill warn', style: 'margin-left:6px', text: 'bungkus'}) : null,
      i.addons.map(a => el('div', {class: 'small mut', text: '+ ' + a.name})), i.note ? el('div', {class: 'small', style: 'color:var(--warn)', text: '** ' + i.note}) : null,
      i.status === 'new' ? el('div', {class: 'small', style: 'color:var(--warn);font-weight:700', text: 'not sent yet'}) : i.status === 'held' ? el('div', {class: 'small', style: 'color:var(--bad);font-weight:700', text: 'QR order - waiting for you'}) : null),
    el('span', {class: 'num', text: money(i.line_total)})));
  const row = (l, v, cls) => el('tr', {class: cls || ''}, el('td', {text: l}), el('td', {class: 'num', text: v}));
  const b = (label, cls, fn, off) => el('button', {class: 'btn ' + cls, text: label, disabled: off, onclick: fn});
  const bill = el('div', {class: 'card', id: 'bill'},
    el('div', {class: 'row'}, el('button', {class: 'btn sm', text: '\u2190 Back', onclick: () => { cur = null; refresh(); }}), el('h2', {class: 'grow', style: 'margin:0', text: o.label}), el('span', {class: 'pill', text: '#' + o.number})),
    el('p', {class: 'mut small', style: 'margin:6px 0', text: `${{dine_in: 'Dine-in', takeaway: 'Takeaway', delivery: 'Delivery'}[o.order_type]} - ${o.status === 'billed' ? 'bill printed' : o.status}` + (o.source !== 'till' ? ` - came in by ${o.source}` : '')}),
    el('div', {class: 'lines'}, lines.length ? lines : el('p', {class: 'mut', style: 'padding:14px 0', text: 'Tap items to add them.'})),
    el('table', {class: 'tot', style: 'margin-top:8px'}, row('Subtotal', money(o.subtotal)), o.discount ? row('Discount', '-' + money(o.discount)) : null, o.service ? row('Service charge', money(o.service)) : null,
      o.tax ? row('Tax', money(o.tax)) : null, o.rounding ? row('Rounding', money(o.rounding)) : null, row('TOTAL', C() + money(o.total), 'big')),
    open ? el('div', {class: 'acts'},
      o.held ? b(`Accept QR order (${o.held})`, 'pri big', () => doAct('accept', 'Sent to kitchen')) : b(o.unsent ? `Send to kitchen (${o.unsent})` : 'All sent', 'pri big', () => doAct('send', 'Sent to kitchen'), !o.unsent),
      b('Pay', 'big', payBox, !o.item_count), b('Print bill', '', () => doAct('bill', 'Bill sent to printer'), !o.item_count), b('More...', '', moreMenu)) :
      el('div', {class: 'acts'}, can('till.reprint') && o.status === 'paid' ? b('Print receipt again', '', () => act(() => api('POST', `/api/till/orders/${o.id}/reprint`, {what: 'receipt'}), 'Sent to printer')) : null));
  view.replaceChildren(el('div', {id: 'order'}, menu, bill));
  const bar = document.getElementById('bar');
  if (bar) document.documentElement.style.setProperty('--bar', bar.offsetHeight + 'px');
  const last = bill.querySelector('.line.new:last-of-type') || bill.querySelector('.lines .line:last-child');
  if (last) { const box = window.innerWidth < 560 ? bill.querySelector('.lines') : bill; box.scrollTop = box.scrollHeight; }   // newest item in view
}
// ------------------------------------------------------------ finding an item: groups, search, voice
const words = t => String(t || '').toLowerCase().replace(/-/g, ' ').match(/[a-z0-9]+/g) || [];
const title = t => t.replace(/\b\w/g, ch => ch.toUpperCase());
// "teh ta" finds Teh Tarik; "tt" finds Teh Tarik by its first letters.
function matches(item, q) {
  const qw = words(q), nw = words(item.name);
  if (!qw.length) return true;
  if (qw.every(w => nw.some(n => n.startsWith(w)))) return true;
  return qw.length === 1 && qw[0].length >= 2 && nw.map(n => n[0]).join('').startsWith(qw[0]);
}
// A big category is split by how the names start: Teh, Kopi, Milo... or Nasi Goreng, Nasi Lemak...
function groupsOf(list) {
  if (list.length <= 24) return {key: () => '', names: []};
  const w1 = i => words(i.name)[0] || '', w2 = i => words(i.name).slice(0, 2).join(' ');
  const tally = f => list.reduce((t, i) => (t[f(i)] = (t[f(i)] || 0) + 1, t), {});
  const t1 = tally(w1);
  const raw = i => t1[w1(i)] > list.length * 0.4 ? w2(i) : w1(i);
  const t = tally(raw);
  const names = Object.keys(t).filter(k => t[k] >= 3).sort((a, b) => t[b] - t[a]).slice(0, 14);
  const key = i => names.includes(raw(i)) ? raw(i) : 'other';
  return {key, names: names.sort().concat(list.some(i => key(i) === 'other') ? ['other'] : [])};
}
function menuPanel(open, takeaway) {
  const cats = B.categories.filter(c => B.items.some(i => i.category_id === c.id));
  const hasLoose = B.items.some(i => !i.category_id);
  if (cat === null) cat = cats.length ? cats[0].id : 0;
  const box = el('div', {class: 'items'}), subs = el('div', {class: 'cats subs', role: 'group', 'aria-label': 'Groups'});
  const search = el('input', {type: 'search', value: find, placeholder: 'Search: type teh ta, rc, nasi goreng...', 'aria-label': 'Search the menu', autocomplete: 'off',
    style: 'flex:1;min-width:0;font-size:17px', oninput: () => { find = search.value; fill(); }});
  const fill = () => {
    let list;
    if (find.trim()) {
      list = B.items.filter(i => matches(i, find)).slice(0, 60);
      subs.replaceChildren();
    } else {
      const inCat = B.items.filter(i => cat === 0 ? !i.category_id : i.category_id === cat);
      const g = groupsOf(inCat);
      if (sub && !g.names.includes(sub)) sub = null;
      subs.replaceChildren(g.names.length ? [el('button', {class: 'btn sm', 'aria-pressed': !sub, text: 'All', onclick: () => { sub = null; fill(); }})].concat(
        g.names.map(n => el('button', {class: 'btn sm', 'aria-pressed': sub === n, text: n === 'other' ? 'Others' : title(n), onclick: () => { sub = n; fill(); }}))) : []);
      list = sub ? inCat.filter(i => g.key(i) === sub) : inCat;
    }
    box.replaceChildren(list.length ? list.map(i => el('button', {class: 'it', disabled: i.sold_out || !open, onclick: () => pick(i)}, el('span', {style: 'font-weight:600', text: i.name}),
      el('span', {class: 'p', text: i.sold_out ? 'SOLD OUT' : money(takeaway && i.takeaway_price !== null ? i.takeaway_price : i.price)}))) :
      el('p', {class: 'mut', text: find.trim() ? 'Nothing found. Try fewer letters.' : 'Nothing here.'}));
  };
  const mic = canListen() && open ? el('button', {class: 'btn pri', text: '\u{1F3A4} Speak', 'aria-label': 'Say the order', onclick: listen}) : null;
  const clear = el('button', {class: 'btn', text: '\u00D7', 'aria-label': 'Clear search', onclick: () => { find = ''; search.value = ''; fill(); search.focus(); }});
  fill();
  return el('div', {}, el('div', {class: 'row', style: 'gap:6px;margin-bottom:8px;flex-wrap:nowrap'}, search, clear, mic),
    el('div', {class: 'cats', role: 'group', 'aria-label': 'Categories'},
      cats.map(c => el('button', {class: 'btn', 'aria-pressed': cat === c.id && !find.trim(), text: c.name, onclick: () => { cat = c.id; sub = null; find = ''; drawOrder(); }})),
      hasLoose ? el('button', {class: 'btn', 'aria-pressed': cat === 0 && !find.trim(), text: 'Other', onclick: () => { cat = 0; sub = null; find = ''; drawOrder(); }}) : null),
    subs, box,
    !B.items.length ? el('p', {class: 'mut', text: 'The menu is empty. Add items in the cloud dashboard under Menu > Items.'}) : null);
}
function canListen() { return !!((window.MejaBridge && MejaBridge.listen) || window.SpeechRecognition || window.webkitSpeechRecognition); }
// The listening box: the words show while the person talks; it closes by itself when they stop.
let hearBox = null;
function hearingBox(stop, cancel) {
  closeHearing();
  const live = el('p', {style: 'min-height:54px;font-size:20px;font-weight:600;text-align:center', 'aria-live': 'polite', text: ''});
  const state = el('p', {class: 'mut', style: 'text-align:center', text: 'Starting...'});
  const close = modal('\u{1F3A4} Say the order', el('div', {}, state, live,
    el('p', {class: 'mut small', style: 'text-align:center', text: 'Example: roti canai satu, mee goreng dua bungkus'})),
    [{label: 'Cancel', run: () => { hearBox = null; cancel(); }}, {label: 'Done', cls: 'pri', run: () => { state.textContent = 'One moment...'; stop(); return false; }}]);
  hearBox = {close, live, state};
}
function closeHearing() { if (hearBox) { hearBox.close(); hearBox = null; } }
// The app reports here: 'listening', 'partial' (words so far), 'thinking', 'done', 'error'.
window.onHearing = (state, text) => {
  if (state === 'error') { closeHearing(); if (text) toast(text, true); return; }
  if (!hearBox) return;
  if (state === 'listening') hearBox.state.textContent = 'Listening... speak now';
  else if (state === 'partial') hearBox.live.textContent = text;
  else if (state === 'thinking') hearBox.state.textContent = 'One moment...';
  else if (state === 'done') { hearBox.live.textContent = text; closeHearing(); }
};
function listen() {
  const app = window.MejaBridge;
  if (app && app.listenLive) {                            // app 1.5+: listens inside the till, no pop-up
    hearingBox(() => app.stopListening(), () => app.cancelListening());
    return app.listenLive();
  }
  if (app && app.listen) return app.listen();             // older app: the phone's voice typing pop-up
  const R = window.SpeechRecognition || window.webkitSpeechRecognition;
  const r = new R();
  let said = null, stopped = false;
  r.lang = 'ms-MY'; r.interimResults = true; r.maxAlternatives = 5;
  hearingBox(() => r.stop(), () => { stopped = true; r.abort(); });
  r.onstart = () => window.onHearing('listening', '');
  r.onresult = e => {
    const res = e.results[e.results.length - 1];
    window.onHearing('partial', res[0].transcript);
    if (res.isFinal) said = Array.from(res).map(a => a.transcript);
  };
  r.onerror = e => { if (stopped || e.error === 'aborted') return; stopped = true;
    window.onHearing('error', e.error === 'not-allowed' ? 'Allow the microphone for this page first.' : 'Did not hear anything. Try again.'); };
  r.onend = () => { closeHearing(); if (said && !stopped) window.onHeard(said); };
  r.start();
}
// What was said comes here (from the app or the browser); nothing is added until the person taps Add.
window.onHeard = async said => {
  const all = (Array.isArray(said) ? said : [said]).map(t => String(t || '').trim()).filter(Boolean);
  if (!cur || !all.length) return;
  let r;
  try { r = await api('POST', '/api/till/hear', {text: all[0], alternatives: all.slice(1)}); } catch (e) { return toast(e.message, true); }
  const lines = r.lines.filter(l => !l.sold_out);
  const gone = r.lines.filter(l => l.sold_out).map(l => l.name);
  let unsure = r.unsure.slice();
  const list = el('div', {}), ask = el('div', {});
  const draw = () => {
    list.replaceChildren(lines.length ? lines.map((l, n) => el('div', {class: 'row', style: 'padding:6px 0;border-bottom:1px solid var(--line)'},
      el('button', {class: 'btn sm', text: '-', 'aria-label': 'One less ' + l.name, onclick: () => { if (l.qty > 1) l.qty--; else lines.splice(n, 1); draw(); }}),
      el('b', {style: 'min-width:26px;text-align:center;font-size:18px', text: l.qty}),
      el('button', {class: 'btn sm', text: '+', 'aria-label': 'One more ' + l.name, onclick: () => { if (l.qty < 99) l.qty++; draw(); }}),
      el('span', {class: 'grow'}, l.name, l.guessed ? el('span', {class: 'pill warn', style: 'margin-left:6px', text: 'check'}) : null,
        l.takeaway ? el('span', {class: 'pill warn', style: 'margin-left:6px', text: 'bungkus'}) : null,
        l.note ? el('div', {class: 'small', style: 'color:var(--warn)', text: '** ' + l.note}) : null),
      el('button', {class: 'btn sm bad', text: '\u00D7', 'aria-label': 'Remove ' + l.name, onclick: () => { lines.splice(n, 1); draw(); }}))) :
      el('p', {class: 'mut', text: unsure.length ? 'Choose below.' : 'No menu item was heard.'}));
    // a dish it is not sure about: the waiter taps the right one, nothing is guessed
    ask.replaceChildren(unsure.map(u => el('div', {style: 'margin-top:10px;padding:8px;border:1px dashed var(--line);border-radius:10px'},
      el('div', {class: 'small'}, 'Not sure: ', el('b', {text: `${u.qty}x "${u.said}"`}), u.could_be.length ? ' - did you mean:' : ' - not on the menu'),
      el('div', {class: 'row', style: 'flex-wrap:wrap;gap:6px;margin-top:6px'},
        u.could_be.filter(c => !c.sold_out).map(c => el('button', {class: 'btn sm', text: c.name, onclick: () => {
          lines.push({item_id: c.item_id, name: c.name, qty: u.qty, takeaway: u.takeaway, note: u.note}); unsure = unsure.filter(x => x !== u); draw(); }})),
        el('button', {class: 'btn sm', text: 'Search', onclick: () => { document.querySelectorAll('.modal').forEach(m => m.remove()); find = u.said; drawOrder(); }}),
        el('button', {class: 'btn sm bad', text: 'Skip', onclick: () => { unsure = unsure.filter(x => x !== u); draw(); }})))));
  };
  draw();
  const body = el('div', {}, el('p', {class: 'mut small', text: 'Heard: "' + r.text + '"'}), list, ask,
    gone.length ? el('p', {class: 'small', style: 'color:var(--bad)', text: 'Sold out: ' + gone.join(', ')}) : null);
  modal('Add these?', body, [{label: 'Back'}, {label: 'Say again', run: () => { setTimeout(listen, 50); }},
    {label: 'Add to bill', cls: 'pri', run: async () => {
      if (!lines.length) { toast(unsure.length ? 'Choose the dish first, or press Skip.' : 'Nothing to add.', true); return false; }
      if (unsure.length) { toast('Choose or skip the "Not sure" dish first.', true); return false; }
      await doAct('items', 'Added', {lines: lines.map(l => ({item_id: l.item_id, qty: l.qty, takeaway: l.takeaway, note: l.note}))});
    }}]);
};

async function doAct(path, msg, body) {
  const r = await act(() => api('POST', `/api/till/orders/${cur.id}/${path}`, body || {}), msg);
  if (r) { cur = r; drawOrder(); refresh(true).catch(() => {}); }
  return r;
}
function pick(item) {
  const groups = B.addon_groups.filter(g => item.addon_group_ids.includes(g.id));
  if (!groups.length) return doAct('items', null, {lines: [{item_id: item.id, qty: 1}]});
  lineBox(item, groups);
}
function lineBox(item, groups) {
  let qty = 1;
  const q = el('b', {class: 'stat', text: '1', style: 'min-width:44px;text-align:center', 'aria-live': 'polite'});
  const note = el('input', {type: 'text', placeholder: 'e.g. kurang manis', maxlength: 200});
  const bung = el('input', {type: 'checkbox'});
  const boxes = groups.map(g => el('div', {}, el('label', {text: g.name + (g.min_select ? ` (choose at least ${g.min_select})` : '') + (g.max_select ? ` (at most ${g.max_select})` : '')}),
    B.addons.filter(a => a.group_id === g.id).map(a => el('label', {class: 'chk'}, el('input', {type: 'checkbox', value: a.id}), a.name + (a.price ? ` (+${money(a.price)})` : '')))));
  const body = el('div', {}, el('div', {class: 'row', style: 'justify-content:center'}, el('button', {class: 'btn big', text: '-', 'aria-label': 'Less', onclick: () => { qty = Math.max(1, qty - 1); q.textContent = qty; }}), q,
    el('button', {class: 'btn big', text: '+', 'aria-label': 'More', onclick: () => { qty = Math.min(99, qty + 1); q.textContent = qty; }})), boxes,
  el('label', {text: 'Note for the kitchen'}), note, cur.order_type === 'dine_in' ? el('label', {class: 'chk', style: 'margin-top:10px'}, bung, 'Bungkus (takeaway) for this item') : null);
  modal(item.name, body, [{label: 'Back'}, {label: 'Add', cls: 'pri', run: async () => {
    const r = await api('POST', `/api/till/orders/${cur.id}/items`, {lines: [{item_id: item.id, qty, note: note.value, takeaway: bung.checked, addon_ids: [...body.querySelectorAll('input[type=checkbox][value]:checked')].map(i => Number(i.value))}]});
    cur = r; drawOrder();
  }}]);
}
function lineMenu(i) {
  if (i.status === 'new' || i.status === 'held') {
    let qty = i.qty;
    const q = el('b', {class: 'stat', text: qty, style: 'min-width:44px;text-align:center'}), note = el('input', {type: 'text', value: i.note, maxlength: 200});
    return modal(i.name, el('div', {}, i.status === 'new' ? [el('div', {class: 'row', style: 'justify-content:center'}, el('button', {class: 'btn big', text: '-', 'aria-label': 'Less', onclick: () => { qty = Math.max(1, qty - 1); q.textContent = qty; }}), q,
      el('button', {class: 'btn big', text: '+', 'aria-label': 'More', onclick: () => { qty = Math.min(99, qty + 1); q.textContent = qty; }})), el('label', {text: 'Note for the kitchen'}), note] : el('p', {text: 'A customer ordered this by QR. Accept the order to send it to the kitchen, or remove it.'})),
    [{label: 'Back'}, {label: 'Remove', cls: 'bad', run: async () => { cur = await api('POST', `/api/till/orders/${cur.id}/items/${i.id}/void`, {}); drawOrder(); }},
      i.status === 'new' ? {label: 'Save', cls: 'pri', run: async () => { cur = await api('PUT', `/api/till/orders/${cur.id}/items/${i.id}`, {qty, note: note.value}); drawOrder(); }} : null].filter(Boolean));
  }
  if (!can('till.void')) return toast('This item is already with the kitchen. Ask a manager to cancel it.', true);
  const reason = el('input', {type: 'text', placeholder: 'e.g. customer changed mind', maxlength: 200});
  modal(`Cancel ${i.qty} x ${i.name}?`, el('div', {}, el('p', {text: 'The kitchen already has this. A CANCEL ticket will print at the station, and it is recorded in the shift report.'}), el('label', {text: 'Reason'}), reason),
    [{label: 'Back'}, {label: 'Cancel item', cls: 'bad', run: async () => { cur = await api('POST', `/api/till/orders/${cur.id}/items/${i.id}/void`, {reason: reason.value}); drawOrder(); toast('Cancelled. Kitchen ticket sent.'); }}]);
}
function moreMenu() {
  const o = cur, opts = [];
  const add = (label, fn, cls) => opts.push(el('button', {class: 'btn big ' + (cls || ''), style: 'width:100%;margin-bottom:8px', text: label, onclick: () => { close(); fn(); }}));
  if (can('till.discount')) add(o.discount ? 'Change discount' : 'Discount', discountBox);
  if (o.order_type === 'dine_in') add('Move to another table', moveBox);
  if (can('till.reprint') && o.kots) add('Print kitchen tickets again', () => act(() => api('POST', `/api/till/orders/${o.id}/reprint`, {what: 'kot'}), 'Sent to the kitchen printers'));
  add('Cancel this bill', cancelBill, 'bad');
  const close = modal('More', el('div', {}, opts));
}
function discountBox() {
  const kind = el('select', {}, el('option', {value: 'percent', text: 'Percent %'}), el('option', {value: 'amount', text: 'Amount ' + B.outlet.currency})), val = el('input', {type: 'text', inputmode: 'decimal', placeholder: '0'});
  modal('Discount', el('div', {}, el('label', {text: 'Kind'}), kind, el('label', {text: 'Value (0 removes the discount)'}), val), [{label: 'Back'}, {label: 'Apply', cls: 'pri', run: async () => {
    const n = Number(val.value || 0); if (isNaN(n) || n < 0) throw new Error('Enter a number');
    cur = await api('POST', `/api/till/orders/${cur.id}/discount`, {kind: kind.value, value: Math.round(n * 100)}); drawOrder();
  }}]);
}
function moveBox() {
  const busyIds = new Set(openBills.filter(x => x.table_id).map(x => x.table_id));
  const sel = el('select', {}, B.tables.filter(t => !busyIds.has(t.id)).map(t => el('option', {value: t.id, text: t.name})));
  modal('Move ' + cur.label + ' to', sel, [{label: 'Back'}, {label: 'Move', cls: 'pri', run: async () => { cur = await api('POST', `/api/till/orders/${cur.id}/move`, {table_id: Number(sel.value)}); drawOrder(); toast('Moved'); }}]);
}
function cancelBill() {
  const sent = cur.items.some(i => i.status === 'sent');
  if (sent && !can('till.void')) return toast('Food was already sent to the kitchen. Ask a manager to cancel this bill.', true);
  const reason = el('input', {type: 'text', maxlength: 200});
  modal('Cancel bill ' + cur.label + '?', el('div', {}, el('p', {text: sent ? 'CANCEL tickets will print at the kitchen and this is recorded in the shift report.' : 'Nothing was sent to the kitchen yet.'}), sent ? [el('label', {text: 'Reason'}), reason] : null),
    [{label: 'Back'}, {label: 'Cancel the bill', cls: 'bad', run: async () => { await api('POST', `/api/till/orders/${cur.id}/void`, {reason: reason.value}); cur = null; toast('Bill cancelled'); refresh(); }}]);
}

// ------------------------------------------------------------ pay
function payBox() {
  const o = cur;
  if (!B.shift) return toast('Open the shift first (top of the screen), then take payment.', true);
  if (o.held) return toast('Accept or remove the QR items first.', true);
  const pays = [];   // {method, amount}
  const listBox = el('div', {}), info = el('p', {class: 'stat', style: 'text-align:center', 'aria-live': 'polite'}), amt = el('input', {type: 'text', inputmode: 'decimal', style: 'font-size:22px;text-align:right', 'aria-label': 'Amount'});
  const paid = () => pays.reduce((s, p) => s + p.amount, 0);
  const draw = () => {
    const left = o.total - paid();
    listBox.replaceChildren(...pays.map((p, n) => el('div', {class: 'row', style: 'padding:6px 0;border-bottom:1px solid var(--line)'}, el('span', {class: 'grow', text: p.method.name}), el('b', {text: money(p.amount)}),
      el('button', {class: 'btn sm', text: 'Remove', onclick: () => { pays.splice(n, 1); draw(); }}))));
    info.textContent = left > 0 ? `To pay: ${C()}${money(left)}` : left < 0 ? `Change / Baki: ${C()}${money(-left)}` : 'Paid in full';
    info.style.color = left > 0 ? 'var(--ink)' : 'var(--ok)';
    amt.value = left > 0 ? money(left).replace(/,/g, '') : '';
  };
  const addPay = method => {
    const sen = toSen(amt.value);
    if (isNaN(sen) || sen <= 0) return toast('Enter the amount first', true);
    const left = o.total - paid();
    if (method.kind !== 'cash' && sen > left) return toast(`${method.name} cannot be more than what is left to pay`, true);
    pays.push({method, amount: sen}); draw();
  };
  const quick = [1000, 2000, 5000, 10000].map(v => el('button', {class: 'btn sm', text: money(v).slice(0, -3), onclick: () => { amt.value = money(v).replace(/,/g, ''); }}));
  const body = el('div', {}, el('p', {class: 'mut', style: 'text-align:center;margin:0', text: `${o.label} - bill ${C()}${money(o.total)}`}), info, listBox,
    el('label', {text: 'Amount received'}), amt, el('div', {class: 'row', style: 'margin-top:6px'}, el('span', {class: 'mut small', text: 'Cash note:'}), quick),
    el('label', {text: 'Paid by'}), el('div', {class: 'row'}, B.payment_methods.map(m => el('button', {class: 'btn big grow', text: m.name, onclick: () => addPay(m)}))));
  draw();
  modal('Payment', body, [{label: 'Back'}, {label: 'Finish payment', cls: 'pri', run: async () => {
    if (paid() < o.total) throw new Error(`Still ${C()}${money(o.total - paid())} to pay. Tap a payment method.`);
    const r = await api('POST', `/api/till/orders/${o.id}/pay`, {payments: pays.map(p => ({method_id: p.method.id, amount: p.amount}))});
    cur = null;
    modal('Paid', el('div', {}, r.change ? el('p', {class: 'stat', style: 'text-align:center;color:var(--ok)', text: `Give change: ${C()}${money(r.change)}`}) : el('p', {class: 'stat', style: 'text-align:center;color:var(--ok)', text: 'Paid in full'}),
      el('pre', {class: 'slip', text: r.preview})), [{label: 'Done', cls: 'pri', run: () => { refresh(); }}]);
    refresh();
  }}]);
}
async function paidBills() {
  const rows = await act(() => api('GET', '/api/till/orders?status=closed'));
  if (!rows) return;
  const close = modal('Last paid and cancelled bills', el('div', {style: 'max-height:60vh;overflow:auto'}, rows.length ? rows.map(o => el('button', {class: 'line', onclick: () => { close(); openOrder(o.id); }}, el('span', {class: 'q', text: '#' + o.number}),
    el('span', {class: 'grow', text: o.label}), el('span', {class: 'pill ' + (o.status === 'paid' ? 'ok' : 'bad'), text: o.status}), el('span', {class: 'num', text: money(o.total)}))) : el('p', {class: 'mut', text: 'None yet.'})));
}

// ------------------------------------------------------------ shift
function openShift() {
  if (!can('shift.manage')) return toast('Ask the cashier or manager to open the shift.', true);
  const f = el('input', {type: 'text', inputmode: 'decimal', placeholder: '0.00'});
  modal('Open shift', el('div', {}, el('label', {text: 'Cash in the drawer now (opening float)'}), f), [{label: 'Back'}, {label: 'Open shift', cls: 'pri', run: async () => {
    const sen = f.value.trim() ? toSen(f.value) : 0; if (isNaN(sen) || sen < 0) throw new Error('Enter an amount');
    await api('POST', '/api/till/shift/open', {opening_float: sen}); B = await api('GET', '/api/till/bootstrap'); shiftPill(); toast('Shift opened');
  }}]);
}
async function shiftMenu() {
  if (!B.shift) return openShift();
  const r = await act(() => api('GET', '/api/till/shift'));
  if (!r || !r.shift) return;
  const s = r.shift, row = (l, v) => el('tr', {}, el('td', {text: l}), el('td', {class: 'num', text: v}));
  const close = modal(shiftName() + ' ' + s.shift_number, el('div', {}, el('p', {class: 'mut', text: `Opened ${s.opened_at} by ${s.opened_by}`}),
    el('table', {}, row('Sales so far', money(s.total)), row('Bills paid', s.bills), (s.methods || []).map(m => row('  ' + m.name, money(m.amount))), row('Paid out in cash', money(s.cash_out || 0)), row('Paid online', money(s.online_out || 0)), row('Sales after expenses', money(s.net_after_expenses == null ? s.total : s.net_after_expenses)), row('Cash that should be in the drawer', money(s.expected_cash)), row('Bills still open', s.pending_bills)),
    el('div', {class: 'acts'}, el('button', {class: 'btn', style: 'grid-column:1/3', text: 'Pay out (supplier, staff, expense)', onclick: () => { close(); payOut(); }}),
      el('button', {class: 'btn', style: 'grid-column:1/3', text: 'Put cash into the drawer', onclick: () => { close(); cashMove('in'); }}),
      el('button', {class: 'btn pri big', style: 'grid-column:1/3', text: 'Close shift', onclick: () => { close(); closeShift(s); }}))));
}
// A pay-out: cash taken from the drawer, or an online transfer (does not touch the drawer). Both show as expenses on the reports.
function payOut() {
  const pick = (opts) => { const box = el('div', {class: 'row', style: 'flex-wrap:wrap;gap:8px'}); let val = opts[0][0];
    const draw = () => box.replaceChildren(...opts.map(([v, t]) => el('button', {class: 'btn' + (v === val ? ' pri' : ''), type: 'button', text: t, 'aria-pressed': String(v === val), onclick: () => { val = v; draw(); }})));
    draw(); return {box, get value() { return val; }, set(v) { val = v; draw(); }}; };
  const how = pick([['out', 'Cash from drawer'], ['bank', 'Online transfer']]), type = pick([['purchase', 'Supplier'], ['staff', 'Staff'], ['other', 'Other']]);
  const a = el('input', {type: 'text', inputmode: 'decimal', placeholder: '0.00'}), why = el('input', {type: 'text', maxlength: 200, placeholder: 'e.g. Pay to gas / Advance to Taj', list: 'payees', autocomplete: 'off'});
  const names = el('datalist', {id: 'payees'}, (B.payees || []).map(p => el('option', {value: p.name})));
  why.oninput = () => { const p = (B.payees || []).find(x => x.name.toLowerCase() === why.value.trim().toLowerCase()); if (p) type.set(p.kind); };
  modal('Pay out', el('div', {}, el('label', {text: 'Paid by'}), how.box, el('label', {text: 'Kind of expense'}), type.box, el('label', {text: 'Paid to / what for'}), why, names, el('label', {text: 'Amount'}), a,
    el('p', {class: 'mut small', text: 'Online transfer is not taken from the drawer cash. Both kinds show on the shift and monthly report.'})), [{label: 'Back'}, {label: 'Save', cls: 'pri', run: async () => {
    const sen = toSen(a.value); if (isNaN(sen) || sen <= 0) throw new Error('Enter an amount');
    await api('POST', '/api/till/shift/cash', {kind: how.value, category: type.value, amount: sen, reason: why.value}); toast(how.value === 'bank' ? 'Online payment recorded' : 'Cash pay-out recorded');
  }}]);
}
function cashMove(kind) {
  const a = el('input', {type: 'text', inputmode: 'decimal'}), why = el('input', {type: 'text', maxlength: 200, placeholder: kind === 'out' ? 'e.g. beli ais' : 'e.g. tambah duit kecil'});
  modal(kind === 'out' ? 'Cash out of the drawer' : 'Cash into the drawer', el('div', {}, el('label', {text: 'Amount'}), a, el('label', {text: 'What for'}), why), [{label: 'Back'}, {label: 'Save', cls: 'pri', run: async () => {
    const sen = toSen(a.value); if (isNaN(sen) || sen <= 0) throw new Error('Enter an amount');
    await api('POST', '/api/till/shift/cash', {kind, amount: sen, reason: why.value}); toast('Recorded');
  }}]);
}
function closeShift(s) {
  const inputs = {}, total = el('b', {class: 'stat'}), diff = el('p', {'aria-live': 'polite'});
  const coins = el('input', {type: 'text', inputmode: 'decimal', placeholder: '0.00', style: 'max-width:120px;text-align:right'}), float = el('input', {type: 'text', inputmode: 'decimal', placeholder: '0.00'});
  const sum = () => B.notes.reduce((t, n) => t + n * (parseInt(inputs[n].value, 10) || 0), 0) + (toSen(coins.value || 0) || 0);
  const draw = () => { const c = sum(), d = c - s.expected_cash; total.textContent = C() + money(c);
    diff.textContent = d === 0 ? 'Cash matches the sales.' : `Cash is ${d > 0 ? 'OVER' : 'SHORT'} by ${C()}${money(Math.abs(d))}`; diff.style.color = d === 0 ? 'var(--ok)' : 'var(--bad)'; diff.style.fontWeight = 700; };
  const rows = B.notes.map(n => el('tr', {}, el('td', {text: `${B.outlet.currency === 'MYR' ? 'RM' : ''} ${n / 100}`}), el('td', {text: 'x'}), el('td', {}, inputs[n] = el('input', {type: 'text', inputmode: 'numeric', placeholder: '0', style: 'max-width:120px;text-align:right', 'aria-label': `Number of ${n / 100} notes`, oninput: draw}))));
  coins.oninput = draw;
  const body = el('div', {}, s.pending_bills ? el('div', {class: 'note warn', text: `${s.pending_bills} bill(s) are still open (${C()}${money(s.pending_amount)}). They stay open for the next shift.`}) : null,
    el('p', {text: 'Count the cash in the drawer:'}), el('table', {}, rows, el('tr', {}, el('td', {text: 'Coins'}), el('td', {}), el('td', {}, coins))),
    el('p', {class: 'mut small', text: 'Quick way: leave the notes empty and type the TOTAL cash in the Coins box.'}),
    el('div', {class: 'row', style: 'margin-top:10px'}, el('span', {class: 'grow', text: 'Counted'}), total), el('div', {class: 'row'}, el('span', {class: 'grow mut', text: 'Should be'}), el('span', {class: 'mut', text: C() + money(s.expected_cash)})), diff,
    el('label', {text: 'Cash left in the drawer for the next shift'}), float);
  draw();
  modal(`Close ${shiftName().toLowerCase()} ${s.shift_number}`, body, [{label: 'Back'}, {label: 'Close shift', cls: 'pri', run: async () => {
    const den = {coins: toSen(coins.value || 0) || 0}; for (const n of B.notes) den[n] = parseInt(inputs[n].value, 10) || 0;
    const cf = float.value.trim() ? toSen(float.value) : 0; if (isNaN(cf) || cf < 0) throw new Error('Check the cash left for the next shift');
    const r = await api('POST', '/api/till/shift/close', {denominations: den, closing_float: cf});
    B = await api('GET', '/api/till/bootstrap'); shiftPill();
    const e = r.email, msg = !e ? 'E-mail report is switched off.' : e.status === 'pending' || e.status === 'sent' ? 'Report is being e-mailed to: ' + e.to : e.status === 'no_recipient' ? 'Report NOT e-mailed: no address is set (Settings > Report e-mails).' : 'Report NOT e-mailed: ' + (e.error || e.status);
    dueAsked = 0;
    modal('Shift closed', el('div', {}, r.next_shift ? el('div', {class: 'note', text: `${r.next_shift.period ? r.next_shift.period + ' shift' : 'Shift'} ${r.next_shift.number} is now open. Keep selling.`}) : null, el('div', {class: 'note ' + (e && (e.status === 'pending' || e.status === 'sent') ? '' : 'warn'), text: msg}), el('pre', {class: 'slip', style: 'max-height:55vh', text: r.text})));
  }}]);
}

start();
