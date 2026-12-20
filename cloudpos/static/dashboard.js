'use strict';
const app = document.getElementById('app');
let ME = null, page = 'dashboard', timer = null;
const cache = {};
Auth.onExpired = () => { ME = null; renderAuth(); };
if (location.hash.startsWith('#support=')) {          // opened from the Owner console: this tab only
  sessionStorage.setItem(Auth.key, location.hash.slice(9));
  sessionStorage.removeItem('mejapos.outlet');
  history.replaceState(null, '', location.pathname);
}

const NAV = [
  ['', [['dashboard', 'Dashboard']]],
  ['Menu', [['taxes', 'Taxes'], ['categories', 'Categories'], ['items', 'Items'], ['addon-groups', 'Add-on groups'], ['addons', 'Add-ons']]],
  ['Floor', [['tables', 'Tables & QR'], ['sections', 'Sections']]],
  ['Kitchen', [['stations', 'Kitchen stations']]],
  ['Reports', [['running', 'Running shifts'], ['sales', 'Sales report'], ['monthly', 'Monthly summary'], ['monthreport', 'Monthly report'], ['accounts', 'Accounts for auditor'], ['shiftclose', 'Shift closing report'],
    ['dayclose', 'Day close report'], ['platformrep', 'Delivery platforms'], ['activity', 'Activity log']]],
  ['Settings', [['till', 'Till settings'], ['printers', 'Printer settings'], ['payment-methods', 'Payment methods'],
    ['payees', 'Suppliers & payees'], ['report-emails', 'Report e-mails'], ['platforms', 'Delivery platforms'], ['orderapi', 'Voice & online orders'], ['claude', 'Connect Claude'], ['password', 'My password']]],
  ['People', [['staff', 'Staff'], ['roles', 'Roles & rights']]],
  ['Help', [['manual', 'User manual'], ['download', 'Download the app']]],
];

// ---- set-up lists: one description drives the table and the form
const pct = {toForm: v => (v || 0) / 100, fromForm: v => Math.round(Number(v) * 100)};
const LISTS = {
  taxes: {title: 'Taxes', one: 'tax', hint: 'A tax is only charged when it is chosen under Settings > Till settings (for everything) or on an item.',
    fields: [{k: 'name', label: 'Name'}, {k: 'rate_bp', label: 'Rate %', type: 'pct'}]},
  categories: {title: 'Categories', one: 'category', hint: 'Every category prints at one kitchen station. An item can override it.',
    fields: [{k: 'name', label: 'Name'}, {k: 'station_id', label: 'Prints at station', type: 'select', from: 'stations', empty: '(default station)'},
      {k: 'sort', label: 'Order on screen', type: 'int', def: 0}]},
  items: {title: 'Items', one: 'item', search: true,
    fields: [{k: 'name', label: 'Name'}, {k: 'category_id', label: 'Category', type: 'select', from: 'categories', empty: '(none)'},
      {k: 'price', label: 'Price', type: 'money'}, {k: 'takeaway_price', label: 'Takeaway price', type: 'money', optional: true, hint: 'Leave empty to use the normal price.'},
      {k: 'station_id', label: 'Station', type: 'select', from: 'stations', empty: '(same as category)', list: false},
      {k: 'tax_id', label: 'Tax', type: 'select', from: 'taxes', empty: '(default)', list: false},
      {k: 'addon_group_ids', label: 'Add-on groups', type: 'multi', from: 'addon-groups', list: false},
      {k: 'aliases', label: 'Other names (for voice orders)', optional: true, list: false, hint: 'Comma separated, e.g. "teh o ais limau, teholimau".'},
      {k: 'sort', label: 'Order on screen', type: 'int', def: 0, list: false}, {k: 'sold_out', label: 'Sold out today', type: 'bool'}]},
  'addon-groups': {title: 'Add-on groups', one: 'add-on group', hint: 'Example: "Telur" with at most 1 choice. Attach groups to items under Menu > Items.',
    fields: [{k: 'name', label: 'Name'}, {k: 'min_select', label: 'Must choose at least', type: 'int', def: 0}, {k: 'max_select', label: 'At most (0 = no limit)', type: 'int', def: 0}]},
  addons: {title: 'Add-ons', one: 'add-on',
    fields: [{k: 'group_id', label: 'Group', type: 'select', from: 'addon-groups'}, {k: 'name', label: 'Name'}, {k: 'price', label: 'Extra price', type: 'money', def: 0}]},
  sections: {title: 'Sections', one: 'section', hint: 'Areas of the restaurant: Main hall, Outside, Upstairs.',
    fields: [{k: 'name', label: 'Name'}, {k: 'sort', label: 'Order on screen', type: 'int', def: 0}]},
  tables: {title: 'Tables & QR', one: 'table', hint: 'Each table has its own QR code for customers to order from their phone.',
    fields: [{k: 'name', label: 'Table name'}, {k: 'section_id', label: 'Section', type: 'select', from: 'sections', empty: '(none)'}, {k: 'seats', label: 'Seats', type: 'int', def: 4}],
    rowButtons: r => [el('button', {class: 'btn sm', text: 'QR code', onclick: () => showQr(r)})]},
  stations: {title: 'Kitchen stations', one: 'station',
    hint: 'A station is a place that prepares food or drinks (Kitchen, Drinks, Roti). Give each station its printer; categories and items are sent to their station.',
    fields: [{k: 'name', label: 'Name'}, {k: 'printer_id', label: 'Printer', type: 'select', from: 'printers', empty: '(no printer yet)'}, {k: 'copies', label: 'Copies of each ticket', type: 'int', def: 1}]},
  'payment-methods': {title: 'Payment methods', one: 'payment method', hint: 'Only "Cash" kinds are counted in the cash drawer at shift close.',
    fields: [{k: 'name', label: 'Name'}, {k: 'kind', label: 'Kind', type: 'select', options: [['cash', 'Cash'], ['qr', 'QR / DuitNow'], ['card', 'Card'], ['ewallet', 'E-wallet'], ['platform', 'Delivery platform'], ['other', 'Other']]},
      {k: 'sort', label: 'Order on screen', type: 'int', def: 0}]},
  platforms: {title: 'Delivery platforms', one: 'platform', fields: [{k: 'name', label: 'Name'}, {k: 'commission_bp', label: 'Commission %', type: 'pct', def: 0}]},
  payees: {title: 'Suppliers & payees', one: 'supplier', hint: 'Everyone the shop pays: suppliers, gas, staff advance. The cashier picks the name at the till (Shift > Pay out). Give each one the account code from your accounting software, and the Accounts for auditor file fills it in by itself.',
    fields: [{k: 'name', label: 'Name (same as in your accounting software)'}, {k: 'kind', label: 'Kind', type: 'select', options: [['purchase', 'Supplier / purchase'], ['staff', 'Staff (advance, salary)'], ['other', 'Other expense']], def: 'purchase'},
      {k: 'account_code', label: 'Account code', optional: true, hint: 'e.g. 5-10000. Ask your auditor.'}, {k: 'account_name', label: 'Account name', optional: true, list: false}]},
  'report-emails': {title: 'Report e-mails', one: 'e-mail address', hint: 'These addresses receive the report automatically every time a shift is closed (for example 7 am and 7 pm), and the day and monthly reports. If the list is empty, reports go to the owner\'s sign-in e-mail.',
    fields: [{k: 'email', label: 'E-mail address', type: 'email'}, {k: 'shift_close', label: 'Shift close report', type: 'bool', def: true}, {k: 'day_close', label: 'Day close and monthly report', type: 'bool', def: true}]},
};

async function load(name, fresh) {
  if (fresh || !cache[name]) cache[name] = await api('GET', '/api/admin/' + name);
  return cache[name];
}
function nameOf(list, id) { const r = (list || []).find(x => x.id === id); return r ? r.name : ''; }

// ------------------------------------------------------------ sign in / sign up
function renderAuth(mode) {
  clearInterval(timer);
  mode = mode || 'in';
  const f = {};
  const field = (k, label, type, extra) => [el('label', {for: 'a_' + k, text: label}), f[k] = el('input', {id: 'a_' + k, type: type || 'text', ...(extra || {})})];
  const err = el('p', {class: 'note bad', style: 'display:none', role: 'alert'});
  const go = async () => {
    err.style.display = 'none';
    try {
      const body = Object.fromEntries(Object.entries(f).map(([k, i]) => [k, i.value]));
      const r = await api('POST', mode === 'in' ? '/api/auth/login' : '/api/auth/signup', body);
      Auth.token = r.token; Auth.outlet = r.outlet_id ? String(r.outlet_id) : '';
      await start();
      if (mode === 'up') modal('Your restaurant is ready', el('div', {},
        el('p', {text: 'Write this down. Staff type it at the till, together with their PIN:'}),
        el('p', {class: 'stat', text: 'Outlet code: ' + r.outlet_code}),
        el('p', {class: 'mut', text: 'Next: add your menu (Menu > Items), then connect printers (Settings > Printer settings). The User manual under Help shows every step.'})));
    } catch (e) { err.textContent = e.message; err.style.display = 'block'; }
  };
  const newBtn = el('button', {class: 'btn', text: mode === 'in' ? 'New restaurant' : 'I have an account', onclick: () => renderAuth(mode === 'in' ? 'up' : 'in')});
  const card = el('div', {class: 'card'},
    el('h1', {text: mode === 'in' ? 'Sign in' : 'Create your restaurant'}),
    el('p', {class: 'mut', text: mode === 'in' ? 'Cloud dashboard for owners and managers.' : 'Takes one minute. You can add more outlets later.'}),
    err,
    mode === 'up' ? [field('restaurant', 'Restaurant name'), field('name', 'Your name')] : null,
    field('email', 'E-mail', 'email', {autocomplete: 'username'}),
    field('password', mode === 'in' ? 'Password' : 'Password (at least 8 characters)', 'password', {autocomplete: mode === 'in' ? 'current-password' : 'new-password'}),
    mode === 'up' ? [field('pin', 'Your till PIN (4 to 6 digits)', 'password', {inputmode: 'numeric', maxlength: 6, autocomplete: 'off'}),
      field('invite_code', 'Invite code (if your supplier gave you one)')] : null,
    el('div', {class: 'row', style: 'margin-top:16px'},
      el('button', {class: 'btn pri grow', text: mode === 'in' ? 'Sign in' : 'Create', onclick: go}),
      newBtn));
  const closedNote = el('p', {class: 'mut small', style: 'margin-top:12px', text: 'New restaurant? Ask your MejaPOS supplier for an account.'});
  if (mode === 'in') { newBtn.style.display = 'none'; fetch('/api/auth/config').then(r => r.json()).then(c => { if (c.signup_open) newBtn.style.display = ''; else card.append(closedNote); }).catch(() => { newBtn.style.display = ''; }); }
  card.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
  app.replaceChildren(el('div', {class: 'auth'}, el('p', {style: 'font-weight:800;font-size:22px;color:var(--brand2)', text: 'MejaPOS'}), card,
    el('p', {class: 'mut small', style: 'margin-top:14px'}, 'Cashier or waiter? ', el('a', {href: '/till', text: 'Open the till'}))));
}

// ------------------------------------------------------------ shell
async function start() {
  if (!Auth.token) return renderAuth();
  try { ME = await api('GET', '/api/me'); } catch (e) { return e.status === 403 ? pausedScreen(e.message) : renderAuth(); }
  if (ME.kind !== 'user' && !ME.rights.includes('reports.view') && !ME.rights.includes('settings.edit') && !ME.rights.includes('menu.edit')) {
    location.href = '/till'; return;
  }
  Auth.outlet = String(ME.outlet.id);
  const side = el('nav', {id: 'side', 'aria-label': 'Main menu'}, el('div', {class: 'brand'}, el('span', {class: 'logo', text: 'M'}), 'MejaPOS'));
  for (const [grp, links] of (ME.platform ? [['MejaPOS owner', [['clients', 'Owner console']]]] : []).concat(NAV)) {
    if (grp) side.append(el('div', {class: 'grp', text: grp}));
    for (const [id, label] of links) side.append(el('button', {class: 'nav', 'data-page': id, text: label, onclick: () => { side.classList.remove('open'); go(id); }}));
  }
  const pick = el('select', {'aria-label': 'Outlet', onchange: async e => {
    if (e.target.value === '+') return addOutlet();
    Auth.outlet = e.target.value; for (const k in cache) delete cache[k]; await start();
  }}, ME.outlets.map(o => el('option', {value: o.id, text: `${o.name} (${o.code})`, selected: o.id === ME.outlet.id})),
  ME.kind === 'user' ? el('option', {value: '+', text: '+ Add another outlet'}) : null);
  const top = el('div', {id: 'top'},
    el('button', {class: 'btn sm', id: 'menuBtn', text: 'Menu', onclick: () => side.classList.toggle('open')}),
    ME.outlets.length || ME.kind === 'user' ? pick : el('b', {text: ME.outlet.name}),
    el('span', {class: 'pill', text: 'Code ' + ME.outlet.code}),
    el('a', {class: 'btn sm right', href: '/till', text: 'Open till'}),
    el('button', {class: 'btn sm', text: 'Sign out', onclick: async () => { try { await api('POST', '/api/auth/logout'); } catch (e) { /* ignore */ } Auth.token = ''; renderAuth(); }}));
  const banner = ME.support ? el('div', {class: 'note warn', style: 'margin:0;border-radius:0;display:flex;gap:10px;align-items:center;flex-wrap:wrap'},
    el('b', {text: 'Support view: '}), `you are inside ${ME.outlet.name}'s dashboard. Changes are logged as "MejaPOS support".`,
    el('button', {class: 'btn sm', text: 'Close support view', onclick: () => { sessionStorage.removeItem(Auth.key); sessionStorage.removeItem('mejapos.outlet'); window.close(); location.href = '/'; }})) : null;
  app.replaceChildren(el('div', {id: 'shell'}, side, el('div', {}, banner, top, el('main', {id: 'main'}))));
  go(page);
  if (ME.must_change) askNewPassword();
}
function pausedScreen(msg) {
  clearInterval(timer);
  app.replaceChildren(el('div', {class: 'auth'}, el('p', {style: 'font-weight:800;font-size:22px;color:var(--brand2)', text: 'MejaPOS'}),
    el('div', {class: 'card'}, el('h1', {text: 'Account paused'}), el('p', {text: msg}),
      el('button', {class: 'btn', text: 'Sign out', onclick: () => { Auth.token = ''; renderAuth(); }}))));
}
function passwordForm(first) {
  const old = el('input', {type: 'password', autocomplete: 'current-password'}), nw = el('input', {type: 'password', autocomplete: 'new-password'}),
    again = el('input', {type: 'password', autocomplete: 'new-password'});
  const save = async () => {
    if (nw.value !== again.value) throw new Error('The two new passwords are not the same');
    await api('POST', '/api/auth/password', {old: old.value, new: nw.value});
    ME.must_change = false; toast('Password changed');
  };
  return {save, body: el('div', {},
    first ? el('p', {text: 'Welcome to MejaPOS! Choose your own password now. Nobody else, not even your supplier, will know it.'}) : null,
    el('label', {text: first ? 'Password you were given' : 'Current password'}), old,
    el('label', {text: 'New password (at least 8 characters)'}), nw, el('label', {text: 'New password again'}), again)};
}
function askNewPassword() {
  const f = passwordForm(true);
  const close = modal('Choose your password', f.body, [{label: 'Save my password', cls: 'pri', run: f.save}]);
  return close;
}
function addOutlet() {
  const name = el('input', {type: 'text'}), pin = el('input', {type: 'password', inputmode: 'numeric', maxlength: 6});
  modal('Add another outlet', el('div', {}, el('label', {text: 'Outlet name'}), name, el('label', {text: 'Your till PIN at this outlet'}), pin), [
    {label: 'Back', run: () => { start(); }},
    {label: 'Add outlet', cls: 'pri', run: async () => {
      const r = await api('POST', '/api/admin/outlets', {name: name.value, pin: pin.value});
      Auth.outlet = String(r.id); for (const k in cache) delete cache[k]; await start(); toast('Outlet added. Code: ' + r.code);
    }}]);
}
function go(id) {
  page = id;
  document.body.classList.remove('print-modal');
  clearInterval(timer);
  document.querySelectorAll('#side .nav').forEach(b => b.dataset.page === id ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  const main = document.getElementById('main');
  main.replaceChildren(el('p', {class: 'mut', text: 'Loading...'}));
  const fn = PAGES[id] || (LISTS[id] ? () => listPage(id) : null);
  Promise.resolve(fn(main)).catch(e => main.replaceChildren(el('p', {class: 'note bad', text: e.message})));
  window.scrollTo(0, 0);
}
function head(title, sub, ...buttons) {
  return el('div', {class: 'row', style: 'margin-bottom:14px'}, el('div', {class: 'grow'}, el('h1', {text: title}), sub ? el('p', {class: 'mut', style: 'margin:0', text: sub}) : null), buttons);
}

// ------------------------------------------------------------ generic list page
async function listPage(name) {
  const main = document.getElementById('main'), spec = LISTS[name];
  const refs = {};
  for (const f of spec.fields) if (f.from) refs[f.from] = await load(f.from, true);
  let rows = await load(name, true), filter = '';
  const tbody = el('tbody');
  const shown = f => f.list !== false;
  const cell = (f, r) => {
    const v = r[f.k];
    if (f.type === 'money') return el('td', {class: 'num', text: v === null || v === undefined ? '' : money(v)});
    if (f.type === 'pct') return el('td', {class: 'num', text: ((v || 0) / 100) + ' %'});
    if (f.type === 'bool') return el('td', {}, v ? el('span', {class: 'pill ' + (f.k === 'sold_out' ? 'warn' : 'ok'), text: 'Yes'}) : '');
    if (f.type === 'select') return el('td', {text: f.options ? (f.options.find(o => o[0] === v) || [0, v])[1] : (nameOf(refs[f.from], v) || (f.empty || ''))});
    return el('td', {text: v === null || v === undefined ? '' : v});
  };
  const draw = () => {
    const list = rows.filter(r => !filter || JSON.stringify(r).toLowerCase().includes(filter));
    tbody.replaceChildren(...list.map(r => el('tr', {}, spec.fields.filter(shown).map(f => cell(f, r)),
      el('td', {class: 'num'}, el('div', {class: 'row', style: 'justify-content:flex-end;flex-wrap:nowrap'}, spec.rowButtons ? spec.rowButtons(r) : null,
        el('button', {class: 'btn sm', text: 'Edit', onclick: () => edit(r)}))))));
    if (!list.length) tbody.append(el('tr', {}, el('td', {colspan: 9, class: 'mut', text: rows.length ? 'Nothing matches.' : `No ${spec.one} yet. Press "Add ${spec.one}".`})));
  };
  const edit = row => {
    const inputs = {};
    const body = el('div', {});
    for (const f of spec.fields) {
      const cur = row ? row[f.k] : f.def;
      let inp;
      if (f.type === 'bool') {
        inp = el('input', {type: 'checkbox', checked: !!cur});
        body.append(el('label', {class: 'chk', style: 'margin-top:12px'}, inp, f.label));
      } else if (f.type === 'select') {
        const opts = f.options || refs[f.from].map(r => [r.id, r.name]);
        inp = el('select', {}, f.empty ? el('option', {value: '', text: f.empty}) : null, opts.map(([v, t]) => el('option', {value: v, text: t, selected: v === cur})));
        body.append(el('label', {text: f.label}), inp);
      } else if (f.type === 'multi') {
        inp = el('div', {}, refs[f.from].map(r => el('label', {class: 'chk'}, el('input', {type: 'checkbox', value: r.id, checked: (cur || []).includes(r.id)}), r.name)));
        if (!refs[f.from].length) inp.append(el('span', {class: 'mut small', text: 'None made yet.'}));
        body.append(el('label', {text: f.label}), inp);
      } else {
        const val = cur === null || cur === undefined ? '' : f.type === 'money' ? money(cur).replace(/,/g, '') : f.type === 'pct' ? pct.toForm(cur) : cur;
        inp = el('input', {type: f.type === 'email' ? 'email' : 'text', value: val, inputmode: ['money', 'pct'].includes(f.type) ? 'decimal' : f.type === 'int' ? 'numeric' : null});
        body.append(el('label', {text: f.label}), inp);
      }
      if (f.hint) body.append(el('div', {class: 'mut small', text: f.hint}));
      inputs[f.k] = inp;
    }
    const read = () => {
      const out = {};
      for (const f of spec.fields) {
        const inp = inputs[f.k];
        if (f.type === 'bool') out[f.k] = inp.checked;
        else if (f.type === 'multi') out[f.k] = [...inp.querySelectorAll('input:checked')].map(i => Number(i.value));
        else if (f.type === 'select') out[f.k] = inp.value === '' ? null : (f.options && isNaN(Number(inp.value)) ? inp.value : Number(inp.value));
        else if (f.type === 'money') {
          if (inp.value.trim() === '' && f.optional) { out[f.k] = null; continue; }
          const s = toSen(inp.value); if (isNaN(s) || s < 0) throw new Error(f.label + ' is not a valid amount'); out[f.k] = s;
        } else if (f.type === 'pct') { const n = Number(inp.value); if (isNaN(n) || n < 0) throw new Error(f.label + ' is not a number'); out[f.k] = pct.fromForm(n); }
        else if (f.type === 'int') out[f.k] = inp.value.trim() === '' ? 0 : inp.value.trim();
        else out[f.k] = inp.value;
      }
      return out;
    };
    const again = async () => { rows = await load(name, true); draw(); };
    const buttons = [{label: 'Back'}];
    if (row) buttons.push({label: 'Delete', cls: 'bad', run: () => { confirmBox('Delete ' + spec.one + '?', `"${row.name || row.email}" will be removed. Past bills and reports are not changed.`, 'Delete',
      async () => { await api('DELETE', `/api/admin/${name}/${row.id}`); toast('Deleted'); await again(); }, true); }});
    buttons.push({label: 'Save', cls: 'pri', run: async () => {
      const body = read();
      row ? await api('PUT', `/api/admin/${name}/${row.id}`, body) : await api('POST', '/api/admin/' + name, body);
      toast('Saved'); await again();
    }});
    modal((row ? 'Edit ' : 'Add ') + spec.one, body, buttons);
  };
  let filler = null;
  if (name === 'items' && ME.rights.includes('menu.edit') && ME.rights.includes('settings.edit')) {
    const A = await api('GET', '/api/admin/aisha').catch(() => null);
    if (A && (!A.shop || A.missing || A.price_differs)) {
      const fill = x => confirmBox(`Copy the menu of ${x.name}?`, `Every food and drink of ${x.name} is added to ${ME.outlet.name} at that shop's exact prices, and Aisha is switched on here. Items you added yourself are kept.`, 'Copy menu', async () => {
        await api('PUT', '/api/admin/aisha', {shop: x.id});
        const r = await api('POST', '/api/admin/aisha/import');
        for (const k in cache) delete cache[k];
        toast(`${r.added} item(s) added, ${r.repriced} price(s) changed`); go('items');
      });
      const cur = A.shops.find(x => x.id === A.shop);
      filler = el('div', {class: 'note warn', style: 'margin-bottom:12px'},
        el('b', {text: cur ? `This outlet follows ${cur.name}: ${A.missing} item(s) still to add and ${A.price_differs} price(s) to update.` : (rows.length ? 'Fill this outlet\'s menu from one of your shops' : 'This outlet has no menu yet. Copy it from one of your shops:')}),
        el('div', {class: 'row', style: 'margin-top:8px'}, (cur ? [cur] : A.shops).map(x => el('button', {class: 'btn pri sm', text: (cur ? 'Update from ' : 'Copy ') + x.name, onclick: () => fill(x)}))));
    }
  }
  main.replaceChildren(head(spec.title, spec.hint, el('button', {class: 'btn pri', text: 'Add ' + spec.one, onclick: () => edit(null)})), filler,
    spec.search ? el('input', {type: 'text', placeholder: 'Search...', 'aria-label': 'Search', style: 'margin-bottom:10px;max-width:320px', oninput: e => { filter = e.target.value.toLowerCase().trim(); draw(); }}) : null,
    el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, el('table', {}, el('thead', {}, el('tr', {}, spec.fields.filter(shown).map(f => el('th', {class: ['money', 'pct'].includes(f.type) ? 'num' : '', text: f.label})), el('th', {}))), tbody)));
  draw();
}
function showQr(t) {
  const img = el('div', {style: 'text-align:center'}, el('p', {class: 'mut', text: 'Loading...'}));
  fetch(`/api/tables/${t.id}/qr.svg`, {headers: {Authorization: 'Bearer ' + Auth.token, 'X-Outlet': Auth.outlet}}).then(r => r.blob()).then(b => {
    img.replaceChildren(el('img', {src: URL.createObjectURL(b), alt: 'QR code for ' + t.name, style: 'width:260px;max-width:100%'}),
      el('p', {class: 'stat', text: t.name}), el('p', {class: 'mut small', text: location.origin + '/q/' + t.qr_token}));
  });
  modal('QR code - ' + t.name, img, [{label: 'Close'}, {label: 'Print', cls: 'pri', run: () => { if (window.MejaAdmin) { document.body.classList.add('print-modal'); MejaAdmin.print(); return false; } const w = window.open(''); w.document.write('<div style="text-align:center;font-family:sans-serif">' + img.innerHTML + '<p>Scan to order</p></div>'); w.document.close(); w.print(); return false; }}]);
}

// ------------------------------------------------------------ pages
const PAGES = {};
const tile = (label, value, cls) => el('div', {class: 'card'}, el('div', {class: 'stat', text: value}), el('div', {class: 'lbl ' + (cls || ''), text: label}));
function figureTable(title, rows, cur) {
  if (!rows || !rows.length) return null;
  const max = Math.max(...rows.map(r => r.amount), 1);
  return el('div', {class: 'card'}, el('h2', {text: title}), el('table', {}, rows.map(r => el('tr', {},
    el('td', {}, r.name, el('div', {class: 'bar', style: `width:${Math.max(2, Math.round(r.amount / max * 100))}%;margin-top:4px`})),
    el('td', {class: 'num mut', text: r.qty}), el('td', {class: 'num', text: money(r.amount)})))));
}

const DASH = {filter: 'all', period: 'today', from: '', to: '', sales: null, salesAt: 0};
const PERIODS = [['today', 'Today'], ['yesterday', 'Yesterday'], ['7d', 'Last 7 days'], ['month', 'This month'], ['last_month', 'Last month'], ['custom', 'Choose dates']];
const TYPE_NAME = {dine_in: 'Dine-in', takeaway: 'Takeaway', delivery: 'Delivery'};
const LONG_WAIT_S = 3600;
const chip = (label, on, run) => el('button', {class: 'chip', 'aria-pressed': on ? 'true' : 'false', text: label, onclick: run});
const kpi = (label, value, sub, onclick) => el(onclick ? 'button' : 'div', {class: 'kpi' + (onclick ? ' tap' : ''), onclick},
  el('div', {class: 'lbl', text: label}), el('div', {class: 'stat', text: value}), sub ? el('div', {class: 'mut small', text: sub}) : null);
const section = (title, sub, ...right) => el('div', {class: 'row sec'}, el('div', {class: 'grow'}, el('h2', {text: title}), sub ? el('div', {class: 'mut small', text: sub}) : null), right);

function hourChart(hours, cur) {
  const used = hours.filter(h => h.bills);
  if (!used.length) return el('p', {class: 'mut', style: 'margin:0', text: 'No paid bills in this period yet.'});
  let a = Math.min(...used.map(h => h.hour)), b = Math.max(...used.map(h => h.hour));
  while (b - a < 7) { if (a > 0) a--; if (b - a < 7 && b < 23) b++; }
  const rows = hours.slice(a, b + 1), max = Math.max(...rows.map(h => h.amount), 1), peak = rows.find(h => h.amount === max);
  const hh = h => String(h).padStart(2, '0') + ':00';
  const say = h => `${hh(h.hour)} to ${hh((h.hour + 1) % 24)}: ${h.bills} bill(s), ${cur} ${money(h.amount)}`;
  const tip = el('div', {class: 'mut small', 'aria-live': 'polite', text: 'Busiest hour - ' + say(peak)});
  const show = h => { tip.textContent = say(h); };
  return el('div', {},
    el('div', {class: 'hours', role: 'img', 'aria-label': 'Sales for each hour of the day. Busiest hour - ' + say(peak)}, rows.map(h =>
      el('button', {class: 'hcol', title: say(h), 'aria-label': say(h), onmouseenter: () => show(h), onfocus: () => show(h), onclick: () => show(h)},
        el('span', {class: 'hval', text: h === peak ? money(h.amount) : ''}),
        el('span', {class: 'hbar', style: `height:${h.amount ? Math.max(3, Math.round(h.amount / max * 86)) : 0}%`}),
        el('span', {class: 'hlbl', text: (h.hour - a) % 2 === 0 ? String(h.hour).padStart(2, '0') : ''})))),
    tip,
    el('details', {style: 'margin-top:8px'}, el('summary', {class: 'small', text: 'Show as a table'}),
      el('table', {}, el('tr', {}, el('th', {text: 'Hour'}), el('th', {class: 'num', text: 'Bills'}), el('th', {class: 'num', text: cur})),
        used.map(h => el('tr', {}, el('td', {text: hh(h.hour)}), el('td', {class: 'num', text: h.bills}), el('td', {class: 'num', text: money(h.amount)}))))));
}

PAGES.dashboard = async main => {
  const cur = ME.outlet.currency;
  let live = null;
  const loadSales = async force => {
    if (!ME.rights.includes('reports.view')) return;
    if (DASH.period === 'custom' && !(DASH.from && DASH.to)) { DASH.sales = null; return; }
    if (!force && DASH.sales && Date.now() - DASH.salesAt < 60000) return;
    const q = DASH.period === 'custom' ? `&date_from=${DASH.from}&date_to=${DASH.to}` : '';
    DASH.sales = await api('GET', `/api/dashboard/sales?period=${DASH.period}${q}`);
    DASH.salesAt = Date.now();
  };
  const paint = () => {
    if (page !== 'dashboard' || !live) return;
    const d = live, s = DASH.sales, open = d.open;
    const hour = new Date().getHours();
    const kids = [head((hour < 12 ? 'Good morning, ' : hour < 18 ? 'Good afternoon, ' : 'Good evening, ') + ME.who,
      `${ME.outlet.name} - ${d.shift ? 'shift ' + d.shift.number + ' is open' : 'no shift open'}`)];
    kids.push(el('div', {class: 'quick'}, el('a', {class: 'btn pri', href: '/till', text: 'Open the till'}),
      [['items', 'Menu items'], ['tables', 'Tables & QR'], ['printers', 'Printers'], ['staff', 'Staff'], ['sales', 'Sales report']]
        .map(([id, label]) => el('button', {class: 'btn', text: label, onclick: () => go(id)}))));
    if (d.print_problems) kids.push(el('div', {class: 'note bad', role: 'alert'}, el('b', {text: `${d.print_problems} ticket(s) did not print. `}),
      el('button', {class: 'btn sm', text: 'See printing problems', onclick: () => go('printers')})));
    if (!d.devices_online) kids.push(el('div', {class: 'note warn'}, 'No tablet with the MejaPOS app is connected, so nothing can print. ',
      el('button', {class: 'btn sm', text: 'Printer settings', onclick: () => go('printers')})));
    if (!d.shift) kids.push(el('div', {class: 'note warn', text: 'No shift is open. Open the shift at the till before taking payment.'}));

    // ---- open bills right now
    const sum = list => list.reduce((t, o) => t + o.total, 0);
    const of = type => open.filter(o => o.order_type === type);
    const groups = {all: open, dine_in: of('dine_in'), takeaway: of('takeaway'), delivery: of('delivery'),
      billed: open.filter(o => o.status === 'billed'), late: open.filter(o => o.wait_s > LONG_WAIT_S)};
    const pair = list => [list.length, `${cur} ${money(sum(list))}`];
    kids.push(section('Open bills now', 'Sent to the kitchen and not paid yet. Updated ' + new Date().toLocaleTimeString('en-MY', {hour: '2-digit', minute: '2-digit', second: '2-digit'}) + ', refreshes by itself.',
      el('button', {class: 'btn sm', text: 'Refresh', onclick: () => tick(true)})));
    kids.push(el('div', {class: 'kpis'}, kpi('Unpaid bills', open.length, `${cur} ${money(sum(open))} not yet paid`),
      kpi('Dine-in', ...pair(groups.dine_in)), kpi('Takeaway', ...pair(groups.takeaway)), kpi('Delivery', ...pair(groups.delivery)),
      kpi('Bill printed, unpaid', ...pair(groups.billed)), kpi('Longest wait', waitText(d.longest_wait_s), 'Average ' + waitText(d.average_wait_s))));
    if (!groups[DASH.filter]) DASH.filter = 'all';
    kids.push(el('div', {class: 'chips', role: 'group', 'aria-label': 'Show which open bills'},
      [['all', 'All'], ['dine_in', 'Dine-in'], ['takeaway', 'Takeaway'], ['delivery', 'Delivery'], ['billed', 'Bill printed'], ['late', 'Waiting long']]
        .map(([id, label]) => chip(`${label} ${groups[id].length}`, DASH.filter === id, () => { DASH.filter = id; paint(); }))));
    const shown = groups[DASH.filter];
    kids.push(shown.length ? el('div', {class: 'bills'}, shown.map(o => el('div', {class: 'bill' + (o.wait_s > LONG_WAIT_S ? ' late' : '')},
      el('div', {class: 'row'}, el('b', {class: 'grow', text: o.label}), el('span', {class: 'pill ' + (o.wait_s > LONG_WAIT_S ? 'bad' : ''), text: waitText(o.wait_s)})),
      el('div', {class: 'mut small', text: `${TYPE_NAME[o.order_type] || o.order_type} - ${o.waiter || o.source}`}),
      el('div', {class: 'mut small', text: `${o.kots} kitchen ticket(s), ${o.item_count} item(s)`}),
      el('div', {class: 'row', style: 'margin-top:6px'}, el('span', {class: 'pill ' + (o.status === 'billed' ? 'warn' : o.unsent || o.held ? 'bad' : 'ok'),
        text: o.status === 'billed' ? 'Bill printed' : o.held ? 'QR waiting' : o.unsent ? 'Not sent to kitchen' : 'Sent'}),
      el('b', {class: 'right', text: cur + ' ' + money(o.total)})))))
      : el('p', {class: 'mut', text: open.length ? 'No open bills of this kind.' : 'No open bills right now.'}));

    // ---- sales for a period
    if (ME.rights.includes('reports.view')) {
      kids.push(section('Sales', s ? (s.date_from === s.date_to ? s.date_from : `${s.date_from} to ${s.date_to}`) + ' - paid bills only' : 'Paid bills only'));
      kids.push(el('div', {class: 'chips', role: 'group', 'aria-label': 'Sales period'}, PERIODS.map(([id, label]) =>
        chip(label, DASH.period === id, async () => { DASH.period = id; paint(); await loadSales(true).catch(e => toast(e.message, true)); paint(); }))));
      if (DASH.period === 'custom') {
        const f = el('input', {type: 'date', value: DASH.from, 'aria-label': 'From date'}), t = el('input', {type: 'date', value: DASH.to, 'aria-label': 'To date'});
        kids.push(el('div', {class: 'row', style: 'margin-bottom:12px'}, el('div', {style: 'width:160px'}, f), el('span', {text: 'to'}), el('div', {style: 'width:160px'}, t),
          el('button', {class: 'btn pri', text: 'Show', onclick: async () => {
            if (!f.value || !t.value) return toast('Choose both dates', true);
            DASH.from = f.value; DASH.to = t.value;
            try { await loadSales(true); } catch (e) { toast(e.message, true); } paint();
          }})));
      }
      if (s) {
        let delta;
        if (!s.prev_total) delta = el('span', {class: 'mut small', text: 'No sales in the period before to compare with'});
        else {
          const p = (s.total - s.prev_total) / s.prev_total * 100, up = p >= 0;
          delta = el('span', {}, el('span', {class: 'pill ' + (up ? 'ok' : 'bad'), text: `${up ? 'Up' : 'Down'} ${Math.abs(p).toFixed(1)}%`}),
            el('span', {class: 'mut small', text: `  against ${cur} ${money(s.prev_total)} in the ${s.days === 1 ? 'day' : s.days + ' days'} before`}));
        }
        kids.push(el('div', {class: 'card hero'}, el('div', {class: 'lbl', text: `Total sales (${cur})`}), el('div', {class: 'big', text: money(s.total)}), delta));
        kids.push(el('div', {class: 'kpis'}, kpi('Bills paid', s.bills, `${s.voided} cancelled`), kpi('Average bill', money(s.average_bill)),
          s.days > 1 ? kpi('Average per day', money(s.average_day), `over ${s.days} days`) : null,
          kpi('Before tax', money(s.before_tax)), kpi('Tax', money(s.tax)), kpi('Service charge', money(s.service)), kpi('Discounts given', money(s.discount))));
        kids.push(el('div', {class: 'card', style: 'margin-top:12px'}, el('h2', {text: 'Sales by hour'}), hourChart(s.hours, cur)));
        const lists = [figureTable('How customers paid', s.methods), figureTable('How orders came in', s.sources), figureTable('Dine-in, takeaway, delivery', s.types),
          figureTable('Best-selling items', s.top_items), figureTable('Sales by category', s.categories)].filter(Boolean);
        if (lists.length) kids.push(el('div', {class: 'grid g2', style: 'margin-top:12px'}, lists));
      } else if (DASH.period !== 'custom') kids.push(el('p', {class: 'mut', text: 'Loading sales...'}));
    }

    // ---- set-up at a glance, each one opens its page
    const su = d.setup || {};
    kids.push(section('Your set-up', 'Tap a box to open it.'));
    kids.push(el('div', {class: 'kpis'}, kpi('Categories', su.categories, null, () => go('categories')), kpi('Menu items', su.items, null, () => go('items')),
      kpi('Tables', su.tables, null, () => go('tables')), kpi('Printers', su.printers, null, () => go('printers')),
      kpi('Tablets', su.tablets, `${d.devices_online} connected now`, () => go('printers')), kpi('Staff', su.staff, null, () => go('staff'))));
    kids.push(section('Apps', 'Outlet code ' + ME.outlet.code + ' - staff type it with their PIN at the till.'));
    kids.push(el('div', {class: 'card apps'},
      el('div', {class: 'row'}, el('div', {class: 'grow'}, el('b', {text: 'Till app for Android'}), el('div', {class: 'mut small', text: 'Takes orders and sends tickets to your printers.'})),
        el('button', {class: 'btn sm', text: 'Download', onclick: () => go('download')})),
      el('div', {class: 'row'}, el('div', {class: 'grow'}, el('b', {text: 'Till in the browser'}), el('div', {class: 'mut small', text: location.host + '/till'})),
        el('a', {class: 'btn sm', href: '/till', text: 'Open'})),
      el('div', {class: 'row'}, el('div', {class: 'grow'}, el('b', {text: 'QR ordering for guests'}), el('div', {class: 'mut small', text: 'Each table has its own QR code to print.'})),
        el('button', {class: 'btn sm', text: 'QR codes', onclick: () => go('tables')}))));
    const y = window.scrollY;
    main.replaceChildren(...kids);
    window.scrollTo(0, y);
  };
  const tick = async force => {
    const [d] = await Promise.all([api('GET', '/api/dashboard'), loadSales(force).catch(() => {})]);
    live = d;
    paint();
  };
  await tick(true);
  timer = setInterval(() => { if (!document.querySelector('.modal') && document.activeElement?.type !== 'date') tick().catch(() => {}); }, 15000);
};

PAGES.printers = async main => {
  const draw = async () => {
    const [devices, printers, stations, jobs, problems] = await Promise.all([api('GET', '/api/devices'), load('printers', true), load('stations', true),
      api('GET', '/api/print-jobs'), api('GET', '/api/print-jobs?problems=1')]);
    if (page !== 'printers') return;
    const usedBy = id => stations.filter(s => s.printer_id === id).map(s => s.name).concat(ME.outlet.settings.receipt_printer_id === id ? ['Bills & receipts'] : []).join(', ');
    const editPrinter = p => {
      const v = p || {conn: 'lan', port: 9100, paper_mm: 80, cut: true, beep: false};
      const name = el('input', {type: 'text', value: v.name || '', placeholder: 'Kitchen printer'}), host = el('input', {type: 'text', value: v.host || '', placeholder: '192.168.1.50', inputmode: 'decimal'});
      const port = el('input', {type: 'text', value: v.port, inputmode: 'numeric'}), mac = el('input', {type: 'text', value: v.bt_mac || '', placeholder: '00:11:22:AA:BB:CC'});
      const conn = el('select', {}, el('option', {value: 'lan', text: 'Wi-Fi / LAN cable (recommended)', selected: v.conn === 'lan'}), el('option', {value: 'bluetooth', text: 'Bluetooth', selected: v.conn === 'bluetooth'}));
      const paper = el('select', {}, el('option', {value: 80, text: '80 mm (wide)', selected: v.paper_mm === 80}), el('option', {value: 58, text: '58 mm (narrow)', selected: v.paper_mm === 58}));
      const cut = el('input', {type: 'checkbox', checked: v.cut}), beep = el('input', {type: 'checkbox', checked: v.beep});
      const dev = el('select', {}, el('option', {value: '', text: 'Any connected tablet'}), devices.filter(d => d.paired).map(d => el('option', {value: d.id, text: 'Only ' + d.name, selected: d.id === v.device_id})));
      const lanBox = el('div', {}, el('label', {text: 'Printer IP address'}), host, el('div', {class: 'mut small', text: 'Printed on the printer\'s self-test page. See the User manual.'}), el('label', {text: 'Port'}), port);
      const btBox = el('div', {}, el('label', {text: 'Bluetooth address'}), mac, el('div', {class: 'mut small', text: 'Pair the printer in the tablet\'s Bluetooth settings first.'}));
      const sync = () => { lanBox.style.display = conn.value === 'lan' ? '' : 'none'; btBox.style.display = conn.value === 'bluetooth' ? '' : 'none'; };
      conn.onchange = sync; sync();
      const buttons = [{label: 'Back'}];
      if (p) buttons.push({label: 'Delete', cls: 'bad', run: async () => { await api('DELETE', '/api/admin/printers/' + p.id); toast('Printer deleted'); draw(); }});
      buttons.push({label: 'Save', cls: 'pri', run: async () => {
        const body = {name: name.value, conn: conn.value, host: host.value, port: port.value, bt_mac: mac.value, paper_mm: Number(paper.value), cut: cut.checked, beep: beep.checked, device_id: dev.value || null};
        p ? await api('PUT', '/api/admin/printers/' + p.id, body) : await api('POST', '/api/admin/printers', body); toast('Saved'); draw();
      }});
      modal(p ? 'Edit printer' : 'Add printer', el('div', {}, el('label', {text: 'Name'}), name, el('label', {text: 'Connection'}), conn, lanBox, btBox, el('label', {text: 'Paper'}), paper,
        el('label', {class: 'chk', style: 'margin-top:12px'}, cut, 'Cut the paper after each ticket'), el('label', {class: 'chk'}, beep, 'Beep for kitchen tickets (if the printer has a buzzer)'),
        el('label', {text: 'Which tablet prints to it'}), dev), buttons);
    };
    const pair = async () => {
      const r = await api('POST', '/api/devices', {name: 'New tablet'});
      modal('Pair a tablet', el('div', {}, el('p', {text: 'On the tablet, open the MejaPOS app and type:'}),
        el('p', {}, el('span', {class: 'mut', text: 'Server address  '}), el('b', {text: location.host})),
        el('p', {class: 'stat', style: 'letter-spacing:.12em', text: r.pair_code}), el('p', {class: 'mut', text: 'Type this code now. It works once, for ' + r.valid_minutes + ' minutes. Pressing Pair a tablet again makes a new code and the old one stops working.'})), [{label: 'Done', cls: 'pri', run: () => { draw(); }}]);
    };
    const kids = [head('Printer settings', 'Printers are reached through a tablet or phone running the MejaPOS app on the same Wi-Fi as the printers.',
      el('button', {class: 'btn', text: 'User manual', onclick: () => go('manual')}))];
    if (problems.length) kids.push(el('div', {class: 'card', style: 'border-color:#e9a3a3;margin-bottom:14px'}, el('h2', {text: 'Tickets that did not print'}),
      el('table', {}, problems.map(j => el('tr', {}, el('td', {}, el('b', {text: j.title}), el('div', {class: 'mut small', text: `${j.printer || 'No printer'} - ${j.error || (j.status === 'queued' ? 'Waiting for a tablet' : j.status)} - ${waitText(j.age_s)} ago`})),
        el('td', {class: 'num'}, el('div', {class: 'row', style: 'justify-content:flex-end'},
          j.status !== 'no_printer' ? el('button', {class: 'btn sm pri', text: 'Print again', onclick: async () => { try { await api('POST', `/api/print-jobs/${j.id}/retry`); toast('Sent to the printer again'); draw(); } catch (e) { toast(e.message, true); } }}) : null,
          el('button', {class: 'btn sm', text: 'Dismiss', onclick: async () => { await api('POST', `/api/print-jobs/${j.id}/dismiss`); draw(); }}))))))));
    kids.push(el('div', {class: 'card', style: 'margin-bottom:14px'}, el('div', {class: 'row'}, el('h2', {class: 'grow', text: '1. Tablets with the MejaPOS app'}), el('button', {class: 'btn pri', text: 'Pair a tablet', onclick: pair})),
      devices.length ? el('table', {}, devices.map(d => el('tr', {}, el('td', {}, el('b', {text: d.name}), el('div', {class: 'mut small', text: d.paired ? 'App ' + (d.app_version || '?') : 'Waiting for the pairing code'})),
        el('td', {}, el('span', {class: 'pill ' + (d.online ? 'ok' : d.paired ? 'bad' : 'warn'), text: d.online ? 'Connected' : d.paired ? 'Not connected' : 'Not paired'})),
        el('td', {class: 'num'}, d.paired ? '' : el('button', {class: 'btn sm pri', text: 'Show code', onclick: pair}), ' ', el('button', {class: 'btn sm bad', text: 'Remove', onclick: () => confirmBox('Remove tablet?', d.name + ' will stop printing until it is paired again.', 'Remove', async () => { await api('DELETE', '/api/devices/' + d.id); draw(); }, true)}))))) :
        el('p', {class: 'mut', text: 'No tablet yet. Install the app (Help > Download the app), then press "Pair a tablet".'})));
    kids.push(el('div', {class: 'card', style: 'margin-bottom:14px'}, el('div', {class: 'row'}, el('h2', {class: 'grow', text: '2. Printers'}), el('button', {class: 'btn pri', text: 'Add printer', onclick: () => editPrinter(null)})),
      printers.length ? el('div', {class: 'tablewrap'}, el('table', {}, el('thead', {}, el('tr', {}, ['Printer', 'Address', 'Prints for', 'Last result', ''].map(t => el('th', {text: t})))),
        el('tbody', {}, printers.map(p => el('tr', {}, el('td', {}, el('b', {text: p.name}), el('div', {class: 'mut small', text: p.paper_mm + ' mm'})),
          el('td', {text: p.conn === 'lan' ? `${p.host}:${p.port}` : 'Bluetooth ' + p.bt_mac}),
          el('td', {}, usedBy(p.id) || el('span', {class: 'pill warn', text: 'Nothing yet'})),
          el('td', {}, p.last_error ? el('span', {class: 'pill bad', title: p.last_error, text: 'Failed'}) : p.last_ok_at ? el('span', {class: 'pill ok', text: 'Printed OK'}) : el('span', {class: 'mut', text: 'Not tried'}),
            p.last_error ? el('div', {class: 'small', style: 'color:var(--bad)', text: p.last_error}) : null),
          el('td', {class: 'num'}, el('div', {class: 'row', style: 'justify-content:flex-end;flex-wrap:nowrap'},
            el('button', {class: 'btn sm pri', text: 'Test print', onclick: async () => { try { await api('POST', `/api/printers/${p.id}/test`); toast('Test sent. A slip should come out in a few seconds.'); setTimeout(draw, 5000); } catch (e) { toast(e.message, true); } }}),
            el('button', {class: 'btn sm', text: 'Edit', onclick: () => editPrinter(p)})))))))) : el('p', {class: 'mut', text: 'No printer yet.'})));
    const sel = (label, key, list, empty) => {
      const s = el('select', {onchange: async e => { await api('PUT', '/api/admin/settings', {settings: {[key]: e.target.value || null}}); ME = await api('GET', '/api/me'); toast('Saved'); draw(); }},
        el('option', {value: '', text: empty}), list.map(r => el('option', {value: r.id, text: r.name, selected: ME.outlet.settings[key] === r.id})));
      return el('div', {}, el('label', {text: label}), s);
    };
    kids.push(el('div', {class: 'card', style: 'margin-bottom:14px'}, el('h2', {text: '3. What prints where'}),
      el('div', {class: 'grid g2'}, sel('Bills, receipts and shift report print on', 'receipt_printer_id', printers, '(no printer - shown on screen only)'),
        sel('Items without a station go to', 'default_station_id', stations, '(none)')),
      el('h3', {text: 'Kitchen stations'}),
      el('table', {}, stations.map(s => el('tr', {}, el('td', {}, el('b', {text: s.name})), el('td', {}, nameOf(printers, s.printer_id) || el('span', {class: 'pill bad', text: 'No printer - tickets will NOT print'})),
        el('td', {class: 'num'}, el('button', {class: 'btn sm', text: 'Change', onclick: () => go('stations')}))))),
      el('p', {class: 'mut small', style: 'margin-top:10px', text: 'Which food goes to which station is set on each category (Menu > Categories) or item (Menu > Items).'})));
    kids.push(el('div', {class: 'card'}, el('h2', {text: 'Last print jobs'}), el('div', {class: 'tablewrap'}, el('table', {}, jobs.slice(0, 25).map(j => el('tr', {},
      el('td', {text: j.title}), el('td', {class: 'mut', text: j.printer}), el('td', {}, el('span', {class: 'pill ' + ({printed: 'ok', failed: 'bad', no_printer: 'bad', queued: 'warn', sent: 'warn'}[j.status] || ''), text: j.status.replace('_', ' ')})),
      el('td', {class: 'mut small num', text: waitText(j.age_s) + ' ago'})))))));
    main.replaceChildren(...kids);
  };
  await draw();
  timer = setInterval(() => { if (!document.querySelector('.modal')) draw().catch(() => {}); }, 10000);
};

PAGES.till = async main => {
  ME = await api('GET', '/api/me');
  const s = ME.outlet.settings, o = ME.outlet, f = {};
  const [taxes, stations] = await Promise.all([load('taxes', true), load('stations', true)]);
  const text = (k, label, val, multi) => el('div', {}, el('label', {text: label}), f[k] = multi ? el('textarea', {rows: 3}, val || '') : el('input', {type: 'text', value: val || ''}));
  const chk = (k, label, hint) => el('div', {}, el('label', {class: 'chk', style: 'margin-top:10px'}, f[k] = el('input', {type: 'checkbox', checked: !!s[k]}), label), hint ? el('div', {class: 'mut small', text: hint}) : null);
  f.default_tax_id = el('select', {}, el('option', {value: '', text: 'No tax'}), taxes.map(t => el('option', {value: t.id, text: `${t.name} (${t.rate_bp / 100} %)`, selected: s.default_tax_id === t.id})));
  f.sc = el('input', {type: 'text', inputmode: 'decimal', value: (s.service_charge_bp || 0) / 100});
  const save = async () => {
    try {
      const st = {};
      for (const k of ['receipt_title', 'receipt_header', 'receipt_footer', 'tax_reg_no']) st[k] = f[k].value;
      st.shift_times = f.shift_times.value.trim() || 'off';
      for (const k of ['acc_cash_in_hand', 'acc_cash_at_bank', 'acc_sales', 'acc_other_expense']) st[k] = f[k].value.trim();
      for (const k of ['tax_inclusive', 'rounding_5sen', 'service_on_takeaway', 'print_receipt_on_pay', 'qr_ordering', 'qr_auto_accept', 'email_on_shift_close', 'require_cash_count']) st[k] = f[k].checked;
      st.default_tax_id = f.default_tax_id.value || null;
      st.service_charge_bp = Math.round(Number(f.sc.value || 0) * 100);
      await api('PUT', '/api/admin/settings', {name: f.name.value, address: f.address.value, phone: f.phone.value, settings: st});
      toast('Saved'); ME = await api('GET', '/api/me');
    } catch (e) { toast(e.message, true); }
  };
  main.replaceChildren(head('Till settings', 'How bills are worked out and what the receipt says.', el('button', {class: 'btn pri', text: 'Save', onclick: save})),
    el('div', {class: 'grid g2'},
      el('div', {class: 'card'}, el('h2', {text: 'Outlet'}), text('name', 'Outlet name', o.name), text('address', 'Address', o.address, true), text('phone', 'Phone', o.phone)),
      el('div', {class: 'card'}, el('h2', {text: 'Receipt'}), text('receipt_title', 'Name on top of the receipt', s.receipt_title || o.name), text('receipt_header', 'Lines under the name', s.receipt_header, true),
        text('receipt_footer', 'Thank-you line', s.receipt_footer || 'Terima kasih. Sila datang lagi!'), text('tax_reg_no', 'SST registration number', s.tax_reg_no), chk('print_receipt_on_pay', 'Print a receipt after every payment')),
      el('div', {class: 'card'}, el('h2', {text: 'Tax and charges'}), el('label', {text: 'Tax on everything (an item can have its own)'}), f.default_tax_id,
        chk('tax_inclusive', 'Menu prices already include the tax'), el('label', {text: 'Service charge %'}), f.sc, chk('service_on_takeaway', 'Service charge also on takeaway and delivery'),
        chk('rounding_5sen', 'Round the bill to the nearest 5 sen')),
      el('div', {class: 'card'}, el('h2', {text: 'Account codes (for the auditor file)'}), text('acc_cash_in_hand', 'Cash in hand', s.acc_cash_in_hand), text('acc_cash_at_bank', 'Cash at bank', s.acc_cash_at_bank), text('acc_sales', 'Sales (income)', s.acc_sales), text('acc_other_expense', 'Other expenses', s.acc_other_expense)),
      el('div', {class: 'card'}, el('h2', {text: 'Ordering and closing'}), chk('qr_ordering', 'Customers can order from the table QR code'),
        chk('qr_auto_accept', 'QR orders go straight to the kitchen', 'Off: the order waits on the till until staff press Accept.'),
        text('shift_times', 'Shift change times (24-hour clock)', s.shift_times === 'off' ? '' : s.shift_times),
        el('div', {class: 'mut small', text: '07:00,19:00 = morning shift 7 am to 7 pm, night shift 7 pm to 7 am. At each time the till asks the cashier to count the cash and close; the report is e-mailed and the next shift opens by itself. Leave empty to open and close shifts by hand.'}),
        chk('require_cash_count', 'Cash must be counted to close a shift'), chk('email_on_shift_close', 'E-mail the report when a shift is closed', 'Addresses are under Settings > Report e-mails.'))));
};

PAGES['report-emails'] = async main => {
  await listPage('report-emails');
  const log = await api('GET', '/api/reports/email-log').catch(() => []);
  if (page !== 'report-emails') return;
  if (!ME.email_set_up) main.insertBefore(el('div', {class: 'note warn', role: 'alert', text: 'E-mail sending is not set up on this server yet, so reports are saved but NOT e-mailed. Your POS supplier must add the e-mail sending key (see the User manual, "Automatic e-mail").'}), main.children[1]);
  main.append(el('h3', {text: 'Last reports sent'}), el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, log.length ? el('table', {}, log.map(e => el('tr', {}, el('td', {}, el('b', {text: e.subject}), el('div', {class: 'mut small', text: (e.to || 'no address') + (e.error ? ' - ' + e.error : '')})),
    el('td', {}, el('span', {class: 'pill ' + ({sent: 'ok', pending: 'warn'}[e.status] || 'bad'), text: e.status.replace(/_/g, ' ')})), el('td', {class: 'mut small num', text: e.at})))) : el('p', {class: 'mut', style: 'padding:10px', text: 'Nothing sent yet.'})));
};

function slip(text) { return el('pre', {class: 'slip', text}); }
function periodPage(main, title, kind) {
  const today = new Date(Date.now() + ME.outlet.tz_offset_min * 60000).toISOString().slice(0, 10);
  const a = el('input', {type: kind === 'month' ? 'month' : 'date', value: kind === 'month' ? today.slice(0, 7) : today, 'aria-label': 'From'});
  const b = kind === 'month' ? null : el('input', {type: 'date', value: today, 'aria-label': 'To'});
  const out = el('div', {});
  const run = async () => {
    try {
      const r = await api('GET', kind === 'month' ? '/api/reports/monthly?month=' + a.value : `/api/reports/sales?date_from=${a.value}&date_to=${b.value}`);
      const cur = ME.outlet.currency;
      const max = Math.max(...r.days.map(d => d.total), 1);
      out.replaceChildren(el('div', {class: 'grid g4 tiles', style: 'margin-bottom:12px'}, tile('Total sales', cur + ' ' + money(r.total)), tile('Bills paid', r.bills),
        tile('Average bill', money(r.bills ? r.total / r.bills : 0)), tile('Discount given', money(r.discount)), tile('Tax collected', money(r.tax)), tile('Service charge', money(r.service))),
        el('div', {class: 'grid g2'}, r.days.length > 1 ? el('div', {class: 'card'}, el('h2', {text: 'Day by day'}), el('table', {}, r.days.map(d => el('tr', {}, el('td', {}, d.day, el('div', {class: 'bar', style: `width:${Math.max(1, Math.round(d.total / max * 100))}%;margin-top:4px`})),
          el('td', {class: 'num mut', text: d.bills}), el('td', {class: 'num', text: money(d.total)}))))) : null,
        figureTable('Payments', r.methods), figureTable('Order type', r.types), figureTable('How orders came in', r.sources), figureTable('Delivery platforms', r.platforms),
        figureTable('Categories', r.categories), figureTable('Items', r.items)));
    } catch (e) { out.replaceChildren(el('p', {class: 'note bad', text: e.message})); }
  };
  main.replaceChildren(head(title, 'Paid bills only.', el('button', {class: 'btn noprint', text: 'Print', onclick: () => window.print()})),
    el('div', {class: 'row noprint', style: 'margin-bottom:12px'}, el('div', {}, a), b ? el('span', {text: 'to'}) : null, b ? el('div', {}, b) : null, el('button', {class: 'btn pri', text: 'Show', onclick: run})), out);
  return run();
}
PAGES.accounts = main => {
  const today = new Date(Date.now() + ME.outlet.tz_offset_min * 60000).toISOString().slice(0, 7);
  const a = el('input', {type: 'month', value: today, 'aria-label': 'Month'}), out = el('div', {});
  const tbl = (head, rows) => el('div', {class: 'card tablewrap', style: 'padding:4px 8px;margin-bottom:12px'}, el('table', {}, el('thead', {}, el('tr', {}, head.map(t => el('th', {text: t})))), el('tbody', {}, rows)));
  const dmy = d => d.split('-').reverse().join('/');
  const run = async () => {
    try {
      const r = await api('GET', '/api/reports/accounts?month=' + a.value);
      out.replaceChildren(el('div', {class: 'grid g4 tiles', style: 'margin-bottom:12px'}, tile('Received (sales)', money(r.total_received)), tile('Paid out', money(r.total_paid)), tile('Payment vouchers', r.payments.length), tile('Lines to check', r.to_check)),
        r.to_check ? el('div', {class: 'note warn', text: `${r.to_check} payment(s) could not be matched to a supplier with an account code. Add the supplier under Settings > Suppliers & payees (with its account code) and press Show again: old entries are matched too.`}) : null,
        r.open_shifts ? el('div', {class: 'note', text: 'A shift is still open: its sales are added after it is closed. Its pay-outs are already listed.'}) : null,
        el('h2', {text: 'Payments (cash and online)'}),
        r.payments.length ? tbl(['Voucher', 'Date', 'Paid from', 'Pay to', 'Account', 'Memo', 'Amount', ''], r.payments.map(p => el('tr', {}, el('td', {text: p.voucher}), el('td', {text: dmy(p.date)}), el('td', {text: p.from_name}), el('td', {text: p.pay_to}),
          el('td', {text: p.account_code || '-'}), el('td', {text: p.memo}), el('td', {class: 'num', text: money(p.amount)}), el('td', {}, p.check ? el('span', {class: 'pill bad', text: p.check}) : el('span', {class: 'pill ok', text: 'OK'}))))) : el('p', {class: 'mut', text: 'No pay-outs keyed in this month.'}),
        el('h2', {text: 'Daily sales received'}),
        r.receipts.length ? tbl(['Receipt', 'Date', 'Deposit to', 'Description', 'Amount'], r.receipts.map(p => el('tr', {}, el('td', {text: p.voucher}), el('td', {text: dmy(p.date)}), el('td', {text: p.to_name}), el('td', {text: p.description}), el('td', {class: 'num', text: money(p.amount)})))) : el('p', {class: 'mut', text: 'No closed shift this month yet.'}));
    } catch (e) { out.replaceChildren(el('p', {class: 'note bad', text: e.message})); }
  };
  const dl = async () => { try {
    const res = await fetch('/api/reports/accounts.xlsx?month=' + a.value, {headers: {Authorization: 'Bearer ' + Auth.token, 'X-Outlet': Auth.outlet}});
    if (!res.ok) throw new Error('Could not make the file. Try again.');
    const url = URL.createObjectURL(await res.blob()), link = el('a', {href: url, download: `accounts-${a.value}.xlsx`});
    document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) { toast(e.message, true); } };
  main.replaceChildren(head('Accounts for auditor', 'Every pay-out becomes a payment voucher with the supplier and account code, and every day of sales a receipt. Nobody has to key it in again: download the Excel file and give it to your auditor or import it into your accounting software.',
    el('button', {class: 'btn pri', text: 'Download Excel', onclick: dl})),
    el('div', {class: 'row', style: 'margin-bottom:12px'}, el('div', {}, a), el('button', {class: 'btn', text: 'Show', onclick: run})), out);
  return run();
};
PAGES.sales = main => periodPage(main, 'Sales report', 'range');
PAGES.monthly = main => periodPage(main, 'Monthly summary', 'month');
PAGES.monthreport = main => {
  const today = new Date(Date.now() + ME.outlet.tz_offset_min * 60000).toISOString().slice(0, 7);
  const a = el('input', {type: 'month', value: today, 'aria-label': 'Month'}), out = el('div', {});
  const run = async () => {
    try {
      const d = await api('GET', '/api/reports/month-report?month=' + a.value), r = d.report, cur = ME.outlet.currency;
      out.replaceChildren(el('div', {class: 'grid g4 tiles noprint', style: 'margin-bottom:12px'}, tile('Total sales', cur + ' ' + money(r.total)), tile('Expenses (cash + online)', money(r.expenses)),
        tile('Net after expenses', money(r.net_after_expenses)), tile('Cash over / short', money(r.difference))),
        r.shifts.length ? slip(d.text) : el('p', {class: 'mut', text: 'No shift was closed in this month yet.'}));
    } catch (e) { out.replaceChildren(el('p', {class: 'note bad', text: e.message})); }
  };
  const send = async () => { try { const x = await api('POST', '/api/reports/month-report/email?month=' + a.value); toast(x.status === 'sent' ? 'Sent to ' + x.to : 'Not sent: ' + (x.error || x.status), x.status !== 'sent'); } catch (e) { toast(e.message, true); } };
  main.replaceChildren(head('Monthly report', 'Every closed shift of the month added together: day by day, payments, paid-out, items and staff. It is e-mailed by itself when the last shift of the month is closed.',
    el('button', {class: 'btn noprint', text: 'E-mail it now', onclick: send}), el('button', {class: 'btn noprint', text: 'Print', onclick: () => window.print()})),
    el('div', {class: 'row noprint', style: 'margin-bottom:12px'}, el('div', {}, a), el('button', {class: 'btn pri', text: 'Show', onclick: run})), out);
  return run();
};

PAGES.running = async main => {
  const rows = await api('GET', '/api/reports/shifts?running=1');
  main.replaceChildren(head('Running shifts', 'Shifts that are open right now. Close a shift at the till.'),
    rows.length ? el('div', {class: 'grid g2'}, rows.map(r => el('div', {class: 'card'}, el('h2', {text: 'Shift ' + r.number}),
      el('p', {class: 'mut', text: `Opened ${r.opened_at} by ${r.opened_by}`}),
      el('table', {}, el('tr', {}, el('td', {text: 'Sales so far'}), el('td', {class: 'num', text: money(r.total)})), el('tr', {}, el('td', {text: 'Bills paid'}), el('td', {class: 'num', text: r.bills})),
        r.methods.map(mth => el('tr', {}, el('td', {class: 'mut', text: mth.name}), el('td', {class: 'num', text: money(mth.amount)}))),
        el('tr', {}, el('td', {text: 'Cash that should be in the drawer'}), el('td', {class: 'num', text: money(r.expected_cash)}))),
      el('button', {class: 'btn', style: 'margin-top:10px', text: 'Full report so far', onclick: async () => { const d = await api('GET', '/api/reports/shifts/' + r.id); modal('Shift ' + r.number + ' so far', slip(d.text)); }})))) :
      el('p', {class: 'mut', text: 'No shift is open.'}));
};

PAGES.shiftclose = async main => {
  const rows = await api('GET', '/api/reports/shifts');
  const mail = e => !e ? el('span', {class: 'mut', text: '-'}) : el('span', {class: 'pill ' + ({sent: 'ok', pending: 'warn'}[e.status] || 'bad'), title: e.error || e.to, text: {sent: 'E-mailed', pending: 'Sending', not_set_up: 'E-mail not set up', no_recipient: 'No address', failed: 'E-mail failed'}[e.status] || e.status});
  main.replaceChildren(head('Shift closing report', 'Every closed shift. The report is e-mailed automatically when the shift is closed.'),
    el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, rows.length ? el('table', {}, el('thead', {}, el('tr', {}, ['Shift', 'Closed', 'By', 'Sales', 'Cash +/-', 'E-mail', ''].map(t => el('th', {text: t})))),
      el('tbody', {}, rows.map(r => el('tr', {}, el('td', {}, el('b', {text: r.number}), r.period ? el('div', {class: 'mut small', text: r.period + ' ' + r.business_day.split('-').reverse().join('/')}) : null), el('td', {text: r.closed_at}), el('td', {text: r.closed_by}), el('td', {class: 'num', text: money(r.total)}),
        el('td', {class: 'num', style: r.difference ? 'color:var(--bad);font-weight:700' : '', text: money(r.difference || 0)}), el('td', {}, mail(r.email)),
        el('td', {class: 'num'}, el('div', {class: 'row', style: 'justify-content:flex-end;flex-wrap:nowrap'},
          el('button', {class: 'btn sm', text: 'Open', onclick: async () => { const d = await api('GET', '/api/reports/shifts/' + r.id); modal('Shift ' + r.number, slip(d.text)); }}),
          el('button', {class: 'btn sm', text: 'E-mail again', onclick: async () => { try { const x = await api('POST', `/api/reports/shifts/${r.id}/email`); toast(x.status === 'sent' ? 'Sent to ' + x.to : 'Not sent: ' + (x.error || x.status), x.status !== 'sent'); go('shiftclose'); } catch (e) { toast(e.message, true); } }}))))))) :
      el('p', {class: 'mut', style: 'padding:10px', text: 'No shift has been closed yet.'})));
};

PAGES.dayclose = async main => {
  const d = await api('GET', '/api/reports/day-close');
  const close = () => confirmBox('Close the day?', `${d.shifts.length} shift(s) will be added together into one day report and e-mailed. This cannot be undone.`, 'Close the day', async () => {
    const r = await api('POST', '/api/reports/day-close'); modal('Day closed', el('div', {}, el('p', {text: 'E-mail: ' + (r.email || 'not sent')}), slip(r.text))); go('dayclose'); });
  main.replaceChildren(head('Day close report', 'Adds together every shift closed since the last day close.',
    el('button', {class: 'btn pri', text: 'Close the day', disabled: !d.shifts.length || d.running_shifts > 0, onclick: close})),
    d.running_shifts ? el('div', {class: 'note warn', text: 'A shift is still open. Close it at the till first.'}) : null,
    d.shifts.length ? el('div', {}, el('p', {class: 'mut', text: 'Shifts in this day: ' + d.shifts.map(s => s.number).join(', ')}), slip(d.text)) : el('p', {class: 'mut', text: 'Nothing to close: no finished shift since the last day close.'}));
};

PAGES.platformrep = async main => {
  const today = new Date(Date.now() + ME.outlet.tz_offset_min * 60000).toISOString().slice(0, 10);
  const [r, plats] = await Promise.all([api('GET', `/api/reports/sales?date_from=${today.slice(0, 8)}01&date_to=${today}`), load('platforms', true)]);
  const rows = r.platforms.map(p => { const bp = (plats.find(x => x.name === p.name) || {}).commission_bp || 0; return {...p, fee: Math.round(p.amount * bp / 10000), bp}; });
  main.replaceChildren(head('Delivery platforms', 'This month so far: orders keyed in as delivery, per platform.'),
    el('div', {class: 'card tablewrap'}, rows.length ? el('table', {}, el('thead', {}, el('tr', {}, ['Platform', 'Orders', 'Sales', 'Commission', 'You keep'].map((t, i) => el('th', {class: i ? 'num' : '', text: t})))),
      el('tbody', {}, rows.map(p => el('tr', {}, el('td', {text: p.name}), el('td', {class: 'num', text: p.qty}), el('td', {class: 'num', text: money(p.amount)}),
        el('td', {class: 'num', text: `${money(p.fee)} (${p.bp / 100} %)`}), el('td', {class: 'num', text: money(p.amount - p.fee)}))))) : el('p', {class: 'mut', text: 'No delivery orders this month.'})));
};

PAGES.activity = async main => {
  const rows = await api('GET', '/api/reports/audit');
  main.replaceChildren(head('Activity log', 'Cancelled items, discounts, reprints, price changes, shift open and close - who did it and when.'),
    el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, rows.length ? el('table', {}, rows.map(a => el('tr', {}, el('td', {class: 'mut small', text: a.at}), el('td', {}, el('b', {text: a.who})),
      el('td', {}, el('span', {class: 'pill ' + (a.action.startsWith('void') ? 'bad' : ''), text: a.action.replace(/_/g, ' ')})), el('td', {text: a.detail}), el('td', {class: 'num', text: a.amount ? money(a.amount) : ''})))) :
      el('p', {class: 'mut', style: 'padding:10px', text: 'Nothing yet.'})));
};

PAGES.staff = async main => {
  const draw = async () => {
    const [staff, roles] = await Promise.all([api('GET', '/api/people/staff'), load('roles', true)]);
    const edit = s => {
      const name = el('input', {type: 'text', value: s ? s.name : ''}), pin = el('input', {type: 'password', inputmode: 'numeric', maxlength: 6, autocomplete: 'off', placeholder: s ? 'Leave empty to keep the PIN' : ''});
      const role = el('select', {}, roles.map(r => el('option', {value: r.id, text: r.name, selected: s && s.role_id === r.id})));
      const buttons = [{label: 'Back'}];
      if (s) buttons.push({label: 'Remove', cls: 'bad', run: async () => { await api('DELETE', '/api/people/staff/' + s.id); toast('Removed'); draw(); }});
      buttons.push({label: 'Save', cls: 'pri', run: async () => { await api('POST', '/api/people/staff', {id: s ? s.id : undefined, name: name.value, role_id: Number(role.value), pin: pin.value || undefined}); toast('Saved'); draw(); }});
      modal(s ? 'Edit staff' : 'Add staff', el('div', {}, el('label', {text: 'Name'}), name, el('label', {text: 'Role'}), role, el('label', {text: 'PIN (4 to 6 digits)'}), pin,
        el('div', {class: 'mut small', text: 'Each person needs their own PIN, so the reports show who did what.'})), buttons);
    };
    main.replaceChildren(head('Staff', `Staff sign in at the till with outlet code ${ME.outlet.code} and their own PIN.`, el('button', {class: 'btn pri', text: 'Add staff', onclick: () => edit(null)})),
      el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, el('table', {}, staff.map(s => el('tr', {}, el('td', {}, el('b', {text: s.name})), el('td', {}, el('span', {class: 'pill', text: s.role || 'No role'})),
        el('td', {class: 'num'}, el('button', {class: 'btn sm', text: 'Edit', onclick: () => edit(s)})))))));
  };
  await draw();
};

PAGES.roles = async main => {
  const draw = async () => {
    const roles = await load('roles', true);
    const edit = r => {
      const name = el('input', {type: 'text', value: r ? r.name : ''});
      const boxes = Object.entries(ME.all_rights).map(([k, label]) => el('label', {class: 'chk'}, el('input', {type: 'checkbox', value: k, checked: r ? r.rights.includes(k) : false}), label));
      const buttons = [{label: 'Back'}];
      if (r) buttons.push({label: 'Delete', cls: 'bad', run: async () => { await api('DELETE', '/api/admin/roles/' + r.id); draw(); }});
      buttons.push({label: 'Save', cls: 'pri', run: async () => {
        const body = {name: name.value, rights: boxes.map(b => b.querySelector('input')).filter(i => i.checked).map(i => i.value)};
        r ? await api('PUT', '/api/admin/roles/' + r.id, body) : await api('POST', '/api/admin/roles', body); toast('Saved'); draw();
      }});
      modal(r ? 'Edit role' : 'Add role', el('div', {}, el('label', {text: 'Role name'}), name, el('label', {text: 'May do'}), boxes), buttons);
    };
    main.replaceChildren(head('Roles & rights', 'What each kind of staff may do at the till.', el('button', {class: 'btn pri', text: 'Add role', onclick: () => edit(null)})),
      el('div', {class: 'grid g2'}, roles.map(r => el('div', {class: 'card'}, el('div', {class: 'row'}, el('h2', {class: 'grow', text: r.name}), el('button', {class: 'btn sm', text: 'Edit', onclick: () => edit(r)})),
        r.rights.length ? el('ul', {style: 'margin:0;padding-left:18px'}, r.rights.map(k => el('li', {text: ME.all_rights[k] || k}))) : el('p', {class: 'mut', text: 'No rights.'})))));
  };
  await draw();
};

PAGES.claude = async main => {
  if (ME.kind !== 'user') { main.replaceChildren(head('Connect Claude', 'Only the owner can do this.')); return; }
  const keys = await api('GET', '/api/claude-keys');
  const make = async () => {
    const r = await api('POST', '/api/claude-keys', {days: 365});
    const box = el('textarea', {readonly: true, rows: 5, style: 'width:100%;font-family:monospace;font-size:12px', text: r.command});
    const link = el('textarea', {readonly: true, rows: 3, style: 'width:100%;font-family:monospace;font-size:12px', text: r.link});
    const copy = async (t, b) => { b.select(); try { await navigator.clipboard.writeText(t); } catch (e) { document.execCommand('copy'); } toast('Copied'); };
    modal('Your Claude key', el('div', {},
      el('p', {}, el('b', {text: 'Phone / claude.ai: '}), 'copy this link and paste it in Claude > Settings > Connectors > Add custom connector (name: MejaPOS).'), link,
      el('button', {class: 'btn pri', style: 'margin:6px 0 14px', text: 'Copy connector link', onclick: () => copy(r.link, link)}),
      el('p', {}, el('b', {text: 'Computer terminal: '}), 'or run this line once where Claude Code is installed. Both are shown only now.'), box,
      el('p', {class: 'note warn', text: 'This link and key can change menus, prices and settings in all your shops. Do not send them in a chat, e-mail or WhatsApp. If one leaks, press Remove here.'})),
      [{label: 'Copy terminal line', run: async () => { await copy(r.command, box); return false; }}, {label: 'Done', run: () => go('claude')}]);
  };
  main.replaceChildren(head('Connect Claude', 'Let Claude Code read your sales and change menus, prices and settings for you, just by asking: "naikkan harga teh tarik semua kedai ke RM2.80", "sales semua kedai semalam", "tambah Milo Ais RM3.50 dalam Drinks".'),
    el('div', {class: 'card', style: 'margin-bottom:14px'}, el('h2', {text: 'How to connect'}),
      el('ol', {}, el('li', {text: 'Press "Make a Claude key" below.'}), el('li', {text: 'On the phone: copy the connector link, then in the Claude app go to Settings > Connectors > Add custom connector, name it MejaPOS and paste the link. On a computer you can instead run the terminal line it shows.'}),
        el('li', {text: 'Open Claude Code and ask, for example: "show the menu of Khulafa Bistro". Claude says what it will change before it changes it.'})),
      el('p', {class: 'mut', text: 'Every change Claude makes is in Reports > Activity log with "(Claude)" after your name. Claude cannot see or change staff PINs.'}),
      el('button', {class: 'btn pri', text: 'Make a Claude key', onclick: make})),
    el('div', {class: 'card tablewrap', style: 'padding:4px 8px'}, keys.length ? el('table', {},
      el('thead', {}, el('tr', {}, ['Key', 'Made', 'Works until', ''].map(t => el('th', {text: t})))),
      el('tbody', {}, keys.map(k => el('tr', {}, el('td', {text: 'Claude key ' + k.id}), el('td', {text: k.made}), el('td', {text: k.until}),
        el('td', {class: 'num'}, el('button', {class: 'btn sm', text: 'Remove', onclick: () => confirmBox('Remove this Claude key?', 'Claude Code using it stops working at once.', 'Remove', async () => { await api('DELETE', '/api/claude-keys/' + k.id); toast('Removed'); go('claude'); })})))))) :
      el('p', {class: 'mut', style: 'padding:10px', text: 'No Claude key yet.'})));
};

PAGES.orderapi = async main => {
  ME = await api('GET', '/api/me');
  const A = await api('GET', '/api/admin/aisha');
  const pick = el('select', {'aria-label': 'Which shop\'s Aisha'}, el('option', {value: '', text: 'Off - no voice ordering'}),
    A.shops.map(x => el('option', {value: x.id, text: 'Aisha with the menu of ' + x.name, selected: x.id === A.shop})));
  const aishaCard = el('div', {class: 'card', style: 'margin-bottom:14px'}, el('h2', {text: 'Aisha at the table (voice ordering)'}),
    el('p', {class: 'mut', text: 'Guests who scan a table QR code get a "Talk to Aisha" button. What they order by voice goes into the table\'s bill and prints at your kitchen stations. The Aisha already running in the shops is not changed.'}),
    el('div', {class: 'row'}, el('div', {class: 'grow', style: 'min-width:220px'}, pick),
      el('button', {class: 'btn pri', text: 'Save', onclick: async () => { await api('PUT', '/api/admin/aisha', {shop: pick.value}); toast('Saved'); go('orderapi'); }})),
    !A.shop ? null : (A.missing || A.price_differs)
      ? el('div', {class: 'note warn', style: 'margin:12px 0 0'}, el('b', {text: `Compared with that shop: ${A.missing} item(s) are not on this outlet's menu and ${A.price_differs} have a different price. `}),
          'An order with an item that is not on the menu is refused, never changed to something else. ',
          el('button', {class: 'btn sm', text: 'Copy that shop\'s menu and prices here', onclick: () => confirmBox('Copy the shop\'s menu and prices into this outlet?',
            `${A.missing} item(s) will be added and ${A.price_differs} price(s) changed to match the shop. Nothing is removed.`, 'Copy menu', async () => {
              const r = await api('POST', '/api/admin/aisha/import'); for (const k in cache) delete cache[k]; toast(`${r.added} added, ${r.repriced} price(s) changed`); go('orderapi'); })}))
      : el('div', {class: 'note', style: 'margin:12px 0 0', text: `Ready: all ${A.menu_size} items are on this outlet's menu at that shop's prices.`}),
    ME.kind !== 'user' ? null : el('div', {style: 'margin-top:14px;padding-top:12px;border-top:1px solid var(--line)'},
      el('b', {text: 'All four Khulafa shops at once'}),
      el('p', {class: 'mut', style: 'margin:4px 0 8px', text: 'Makes one outlet for each shop (Khulafa Bistro, Vista Alam, Sek 6, Sek 7), each with that shop\'s own full menu and exact prices, and Aisha switched on. A shop you already have is brought up to date instead.'}),
      el('button', {class: 'btn', text: 'Add my 4 shops with their menus', onclick: () => {
        const pin = el('input', {type: 'password', inputmode: 'numeric', maxlength: 6, autocomplete: 'off'});
        modal('Add my 4 shops', el('div', {}, el('label', {text: 'Your till PIN for the new outlets (4 to 6 digits)'}), pin), [{label: 'Back'},
          {label: 'Add shops', cls: 'pri', run: async () => {
            const r = await api('POST', '/api/admin/aisha/shops', {pin: pin.value});
            for (const k in cache) delete cache[k];
            await start();
            modal('Done', el('table', {}, el('tr', {}, el('th', {text: 'Outlet'}), el('th', {text: 'Code'}), el('th', {class: 'num', text: 'Items'})),
              r.outlets.map(o => el('tr', {}, el('td', {text: o.name + (o.new ? ' (new)' : '')}), el('td', {text: o.code}), el('td', {class: 'num', text: o.total})))), [{label: 'OK', cls: 'pri'}]);
          }}]);
      }})));
  const sample = `POST ${location.origin}/api/v1/orders\nX-Api-Key: <your key>\nContent-Type: application/json\n\n{\n  "external_ref": "voice-T5-20261219-0001",\n  "source": "voice",\n  "order_type": "dine_in",\n  "table": "T5",\n  "items": [\n    {"name": "Nasi Goreng Ayam", "qty": 2, "note": "kurang pedas"},\n    {"name": "Teh Tarik", "qty": 1}\n  ]\n}`;
  main.replaceChildren(head('Voice & online orders', 'How a voice assistant, website or another system sends orders into this POS.'),
    aishaCard,
    el('div', {class: 'card', style: 'margin-bottom:14px'}, el('h2', {text: 'Order key'}),
      el('p', {text: ME.outlet.api_key_hint ? 'A key exists: ' + ME.outlet.api_key_hint : 'No key has been made yet.'}),
      el('p', {class: 'mut', text: 'The key is like a password for sending orders. It is shown once. Making a new key switches the old one off.'}),
      el('button', {class: 'btn pri', text: ME.outlet.api_key_hint ? 'Make a new key' : 'Make the key', onclick: () => confirmBox('Make a new order key?', 'Anything still using the old key will stop being able to send orders.', 'Make key', async () => {
        const r = await api('POST', '/api/admin/api-key'); modal('Your order key', el('div', {}, el('p', {text: 'Copy it now. It will not be shown again.'}), el('pre', {class: 'slip', style: 'white-space:pre-wrap;word-break:break-all', text: r.api_key}))); go('orderapi'); })})),
    el('div', {class: 'card'}, el('h2', {text: 'How it behaves'}),
      el('ul', {style: 'padding-left:18px;margin-top:0'},
        el('li', {text: 'The order is printed at the kitchen stations exactly like an order keyed in at the till, marked VOICE ORDER / QR ORDER.'}),
        el('li', {text: 'An item that is not on the menu is refused and the whole order is not booked. Nothing is ever replaced with a similar item.'}),
        el('li', {text: 'Sending the same external_ref twice books the order only once.'}),
        el('li', {text: 'A second order for a table that already has an open bill is added to that bill.'}),
        el('li', {text: 'GET /api/v1/menu gives the current menu, other names (aliases) and table names.'})),
      el('h3', {text: 'Example'}), slip(sample)));
};

PAGES.manual = async main => {
  main.replaceChildren(head('User manual', 'Set-up steps, printers by station, daily use.', el('a', {class: 'btn', href: '/manual', target: '_blank', rel: 'noopener', text: 'Open in a new tab'})),
    el('iframe', {src: '/manual?embed=1', title: 'User manual', style: 'width:100%;height:78vh;border:1px solid var(--line);border-radius:12px;background:#fff'}));
};

PAGES.download = async main => {
  main.replaceChildren(head('Download the apps', 'MejaPOS (green) is the till and the link to your printers. MejaPOS Admin (blue) is this dashboard.'),
    el('div', {class: 'card', style: 'max-width:560px'}, el('ol', {style: 'padding-left:20px;margin-top:0'},
      el('li', {text: 'On the Android tablet or phone, open this page and press Download.'}),
      el('li', {text: 'Open the downloaded file. If Android asks, allow "install unknown apps" for your browser.'}),
      el('li', {}, 'Open MejaPOS, type the server address ', el('b', {text: location.host}), ' and a pairing code from Settings > Printer settings > Pair a tablet.'),
      el('li', {text: 'Allow notifications, and set the app\'s battery use to "Unrestricted" so printing keeps working with the screen off.'})),
      el('a', {class: 'btn pri big', href: '/download/mejapos.apk', text: 'Download MejaPOS for Android (.apk)'}),
      el('p', {class: 'mut small', style: 'margin-top:12px', text: 'iPad, iPhone or a computer can use the till in the browser at ' + location.origin + '/till, but printing needs one Android device with the app on the same Wi-Fi as the printers.'})),
    el('div', {class: 'card', style: 'max-width:560px;margin-top:14px'}, el('h2', {text: 'MejaPOS Admin - this dashboard as an app'}),
      el('p', {text: 'For the owner\'s own phone: sales, menu, staff, printers and tables, with its own blue icon. It keeps you signed in. No pairing code is needed.'}),
      el('a', {class: 'btn pri big', href: '/download/mejapos-admin.apk', text: 'Download MejaPOS Admin for Android (.apk)'})));
};

// Inside the MejaPOS Admin app: the phone's Back key closes a window, then returns to the first page;
// printing goes through the phone's own print service.
window.dashBack = () => {
  const open = document.querySelectorAll('.modal');
  if (open.length) { open[open.length - 1].remove(); document.body.classList.remove('print-modal'); return true; }
  if (ME && page !== 'dashboard') { go('dashboard'); return true; }
  return false;
};
PAGES.password = main => {
  if (ME.kind !== 'user' || ME.support) { main.replaceChildren(head('My password', 'Only the owner, signed in with their own e-mail, can change the password here.')); return; }
  const f = passwordForm(false);
  main.replaceChildren(head('My password', 'Change the password you sign in to the dashboard with.'),
    el('div', {class: 'card', style: 'max-width:420px'}, f.body, el('button', {class: 'btn pri', style: 'margin-top:12px', text: 'Change password',
      onclick: async () => { try { await f.save(); go('password'); } catch (e) { toast(e.message, true); } }})));
};

// ------------------------------------------------------------ Owner console (only for the person who sells MejaPOS)
const isoDay = d => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const dmy = d => d ? d.split('-').reverse().join('/') : '-';
function clientForm(c) {
  const f = {}, inp = (k, label, attrs, val) => [el('label', {text: label}), f[k] = el('input', {type: 'text', ...(attrs || {}), value: val === undefined || val === null ? '' : val})];
  const next = new Date(); next.setMonth(next.getMonth() + 1);
  const body = el('div', {},
    c ? inp('name', 'Client (company / restaurant) name', {}, c.name) : [inp('restaurant', 'Restaurant name'), inp('owner_name', "Owner's name"),
      inp('email', "Owner's e-mail (they sign in with it)", {type: 'email', autocomplete: 'off'})],
    inp('phone', 'Phone / WhatsApp', {type: 'tel'}, c ? c.phone : ''),
    inp('plan', 'Plan name', {placeholder: 'e.g. Basic, Pro'}, c ? c.plan : 'Standard'),
    inp('monthly_fee', 'Monthly fee (RM)', {type: 'number', step: '0.01', min: 0, inputmode: 'decimal'}, c ? (c.monthly_fee / 100).toFixed(2) : ''),
    inp('max_outlets', 'Shops allowed (empty = no limit)', {type: 'number', min: 1, inputmode: 'numeric'}, c ? c.max_outlets : 1),
    inp('paid_until', 'Paid until', {type: 'date'}, c ? c.paid_until : isoDay(next)),
    inp('note', 'Note (only you see it)', {}, c ? c.note : ''),
    c ? null : el('label', {class: 'row', style: 'gap:8px;margin-top:10px'}, f.send_email = el('input', {type: 'checkbox', checked: true}), 'Also e-mail the login to the owner'));
  const values = () => Object.fromEntries(Object.entries(f).map(([k, i]) => [k, i.type === 'checkbox' ? i.checked : i.value]));
  return {body, values};
}
function loginDetails(title, lg, mail) {
  const text = `MejaPOS - your account\n\nDashboard (owner): ${lg.site}\nE-mail: ${lg.email}\nPassword: ${lg.password}\n(You will choose your own password the first time you sign in.)\n` +
    (lg.outlet_code ? `\nTill for cashiers: ${lg.till}\nOutlet code: ${lg.outlet_code}\nManager PIN: ${lg.pin}\n` : '');
  const box = el('textarea', {readonly: true, rows: 9, style: 'width:100%;font-family:monospace;font-size:13px', text});
  modal(title, el('div', {},
    el('p', {text: 'Give these to the client (shown only now). Send them privately, for example by WhatsApp to the owner only.'}), box,
    mail ? el('p', {class: 'note ' + (mail.status === 'sent' ? '' : 'warn'), text: mail.status === 'sent' ? 'Also e-mailed to ' + lg.email + '.' :
      mail.status === 'not_sent' ? 'Not e-mailed (you chose not to).' : 'Not e-mailed: ' + (mail.error || mail.status) + ' Send the text above yourself.'}) : null),
    [{label: 'Copy', run: async () => { box.select(); try { await navigator.clipboard.writeText(text); } catch (e) { document.execCommand('copy'); } toast('Copied'); return false; }},
      {label: 'Done', cls: 'pri', run: () => go('clients')}]);
}
PAGES.clients = async main => {
  if (!ME.platform) { main.replaceChildren(head('Owner console', 'Only the MejaPOS owner can open this.')); return; }
  const d = await api('GET', '/api/console/clients'), cur = 'RM ';
  const find = el('input', {type: 'search', placeholder: 'Find a client: name, code, e-mail', 'aria-label': 'Find a client', style: 'max-width:340px'});
  const list = el('div', {class: 'grid g2'});
  const act = (label, fn, cls) => el('button', {class: 'btn sm ' + (cls || ''), text: label, onclick: async () => { try { await fn(); } catch (e) { toast(e.message, true); } }});
  const card = c => {
    const paused = c.status === 'suspended';
    const pill = c.mine ? el('span', {class: 'pill ok', text: 'You'}) : paused ? el('span', {class: 'pill bad', text: 'Paused'}) :
      c.overdue ? el('span', {class: 'pill warn', text: 'Payment overdue'}) : el('span', {class: 'pill ok', text: 'Active'});
    const row = (l, v, st) => el('tr', {}, el('td', {class: 'mut', text: l}), el('td', {style: st || '', text: v}));
    return el('div', {class: 'card'},
      el('div', {class: 'row'}, el('h2', {class: 'grow', style: 'margin:0', text: c.name}), pill),
      el('table', {style: 'margin-top:8px'},
        c.mine ? null : row('Plan', `${c.plan || '-'} - ${cur}${money(c.monthly_fee)} / month`),
        c.mine ? null : row('Paid until', dmy(c.paid_until), c.overdue ? 'color:var(--bad);font-weight:700' : ''),
        row('Shops', `${c.outlets.length}${c.max_outlets ? ' of ' + c.max_outlets : ''}: ` + c.outlets.map(o => `${o.name} (${o.code})`).join(', ')),
        row('Owner', c.owners.map(u => u.email + (u.must_change ? ' (not signed in yet)' : '')).join(', ') + (c.phone ? ' - ' + c.phone : '')),
        row('Sales, last 30 days', `${cur}${money(c.sales_30d)} (${c.bills_30d} bills)`),
        row('Last order', c.last_order ? dmy(c.last_order) : 'never'),
        c.note ? row('Note', c.note) : null),
      c.mine ? null : el('div', {class: 'row', style: 'margin-top:10px;flex-wrap:wrap;gap:6px'},
        act('Paid 1 month', async () => { const r = await api('POST', `/api/console/clients/${c.id}/paid`, {months: 1}); toast('Paid until ' + dmy(r.paid_until)); go('clients'); }, 'pri'),
        act('Edit', () => { const f = clientForm(c); modal('Edit ' + c.name, f.body, [{label: 'Back'}, {label: 'Save', cls: 'pri', run: async () => { await api('PUT', `/api/console/clients/${c.id}`, f.values()); toast('Saved'); go('clients'); }}]); }),
        act('Open dashboard', async () => { const w = window.open('', '_blank'); const r = await api('POST', `/api/console/clients/${c.id}/open`); if (w) w.location = r.url; else location.href = r.url; }),
        act('New password', () => confirmBox('Give ' + c.name + ' a new password?', 'Use this when the owner forgot it. They are signed out and must choose their own password again.', 'New password', async () => {
          const r = await api('POST', `/api/console/clients/${c.id}/password`); loginDetails('New password for ' + c.name, {site: location.origin, email: r.email, password: r.password}); })),
        paused ? act('Switch on again', async () => { await api('POST', `/api/console/clients/${c.id}/resume`); toast(c.name + ' is on again'); go('clients'); }, 'pri') :
          act('Pause', () => confirmBox('Pause ' + c.name + '?', 'Their tills, dashboard, QR and voice orders stop and show "contact your MejaPOS supplier". Nothing is deleted; switch them on again any time.', 'Pause',
            async () => { await api('POST', `/api/console/clients/${c.id}/pause`); toast(c.name + ' is paused'); go('clients'); }, true))));
  };
  const fill = () => {
    const q = find.value.trim().toLowerCase();
    const rows = d.clients.filter(c => !q || [c.name, c.phone, ...c.outlets.map(o => o.name + ' ' + o.code), ...c.owners.map(u => u.email)].join(' ').toLowerCase().includes(q));
    list.replaceChildren(rows.length ? rows.map(card) : el('p', {class: 'mut', text: 'No client found.'}));
  };
  find.oninput = fill;
  const newClient = () => { const f = clientForm(null); modal('New client', f.body, [{label: 'Back'}, {label: 'Make account', cls: 'pri', run: async () => {
    const r = await api('POST', '/api/console/clients', f.values()); loginDetails('Account ready', r.login, r.email); }}]); };
  const signup = el('div', {class: 'card', style: 'margin-bottom:14px'}, el('div', {class: 'row'},
    el('div', {class: 'grow'}, el('b', {text: 'Anyone can sign up: ' + (d.signup_open ? 'ON' : 'OFF')}),
      el('div', {class: 'mut small', text: d.signup_open ? 'The sign-in page shows "New restaurant", so anyone can make an account.' : 'Only you make new accounts here. The sign-in page tells others to contact you.'})),
    act(d.signup_open ? 'Switch off' : 'Switch on', async () => { await api('PUT', '/api/console/settings', {signup_open: !d.signup_open}); go('clients'); })));
  main.replaceChildren(head('Owner console', 'Your MejaPOS clients: their plans, payments and shops. Only you can see this page.', el('button', {class: 'btn pri', text: '+ New client', onclick: newClient})),
    el('div', {class: 'grid g4 tiles', style: 'margin-bottom:14px'}, tile('Active clients', String(d.active)), tile('Paused', String(d.paused)),
      tile('Payment overdue', String(d.overdue), d.overdue ? 'bad' : ''), tile('Monthly income', cur + money(d.monthly_income)), tile("Clients' sales, 30 days", cur + money(d.sales_30d))),
    signup, el('div', {style: 'margin-bottom:10px'}, find), list);
  fill();
};

if (window.MejaAdmin) window.print = () => MejaAdmin.print();

start();
