'use strict';
const ICONS = {
  menu: 'M4 6h16M4 12h16M4 18h16', search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L20 20',
  pen: 'M4 20l1-4L16 5l3 3L8 19zM14 7l3 3', inbox: 'M4 5h16v14H4zM4 14h4l2 3h4l2-3h4',
  star: 'M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.700l5.9-.8z',
  send: 'M4 4l17 8-17 8 3-8zM7 12h14', file: 'M6 3h8l4 4v14H6zM14 3v4h4', clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 3',
  stack: 'M3 8l9-5 9 5-9 5zM3 13l9 5 9-5', warn: 'M12 3l9 17H3zM12 10v4M12 17v.1', trash: 'M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6',
  tag: 'M3 4h9l9 9-8 8-10-9zM7.5 8v.1', plus: 'M12 5v14M5 12h14', box: 'M4 4h16v5H4zM5.5 9v11h13V9M10 13h4',
  mail: 'M3 5h18v14H3zM3 6l9 7 9-7', folder: 'M3 6h6l2 2h10v11H3z', x: 'M6 6l12 12M18 6L6 18', back: 'M19 12H5M11 6l-6 6 6 6',
  clip: 'M20 11l-8.5 8.500a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.500a2 2 0 0 1-3-3L14 7', more: 'M12 5v.1M12 12v.1M12 19v.1',
  drive: 'M4 5h16v6H4zM4 13h16v6H4zM8 8v.1M8 16v.1', refresh: 'M20 12a8 8 0 1 1-2.5-5.800M20 3v5h-5', undo: 'M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3', up: 'M12 19V5M6 11l6-6 6 6',
};
function icon(name) {
  const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg'), p = document.createElementNS(ns, 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); p.setAttribute('d', ICONS[name]); svg.append(p); return svg;
}
// Text always goes in as text, never as HTML, so nothing inside an email or a file name can run.
function h(spec, props = {}, ...kids) {
  const [tag, ...classes] = spec.split('.'), el = document.createElement(tag || 'div');
  if (classes.length) el.className = classes.join(' ');
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'color') el.style.background = v;
    else if (k in el && k !== 'list') el[k] = v; else el.setAttribute(k, v);
  }
  el.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false)); return el;
}
const $ = s => document.querySelector(s);
const iconButton = (name, label, onclick, cls = 'icon') => h('button.' + cls, { type: 'button', title: label, 'aria-label': label, onclick }, icon(name));
const size = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(0) + ' KB' : n < 1073741824 ? (n / 1048576).toFixed(1) + ' MB' : (n / 1073741824).toFixed(1) + ' GB';
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
function when(t, long) {
  const d = new Date(t * 1000), now = new Date();
  if (long) return d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return d.toLocaleDateString([], d.getFullYear() === now.getFullYear() ? { month: 'short', day: 'numeric' } : { dateStyle: 'short' });
}
let toastTimer;
function toast(text) { const t = $('#toast'); t.textContent = text; t.className = 'on'; clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = '', 5000); }

async function request(path, body) {
  let r;
  try { r = await fetch(path, { method: 'POST', headers: { 'X-Local-Mail': '1' }, body }); }
  catch { throw Error('Local Mail isn’t running. Start it again, then refresh this page.'); }
  const data = await r.json();
  if (r.status === 401) { door(false); throw Error(data.error); }
  if (!r.ok) throw Error(data.error);
  return data;
}
const api = (name, data = {}) => request('/api/' + name, JSON.stringify(data));
const attempt = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message); } };

const state = { info: null, identity: null, picked: new Map(), rows: [], page: 0, turn: 0 };
const VIEWS = [['inbox', 'Inbox', 'inbox'], ['starred', 'Starred', 'star'], ['sent', 'Sent', 'send'], ['drafts', 'Drafts', 'file'],
  ['outbox', 'Waiting to send', 'clock'], ['all', 'All mail', 'stack'], ['spam', 'Spam', 'warn'], ['trash', 'Bin', 'trash']];
const DRIVE = [['files', 'My files', 'drive'], ['recent', 'Recent', 'clock'], ['starred', 'Starred', 'star'], ['trash', 'Bin', 'trash']];
const identity = id => state.info.identities.find(i => i.id === id);

// Addresses in the bar: #mail/inbox, #mail/label/3, #mail/search/words, #talk/<thread>/<identity>/<back>, #drive/files/7
const go = (...parts) => { const next = '#' + parts.map(encodeURIComponent).join('/'); if (location.hash === next) render(); else location.hash = next; };
const route = () => { const p = location.hash.slice(1).split('/').map(decodeURIComponent); return p[0] ? p : ['mail', 'inbox']; };

function door(first) {
  $('#compose').replaceChildren();
  const err = h('p.err', { role: 'alert' });
  const pass = h('input', { type: 'password', required: true, 'aria-label': 'Password', placeholder: first ? 'Choose a password' : 'Password', autocomplete: first ? 'new-password' : 'current-password' });
  $('#app').replaceChildren(h('div.door', {}, h('form', { onsubmit: async e => {
    e.preventDefault(); err.textContent = '';
    try { await api(first ? 'setup' : 'login', { password: pass.value }); await render(); } catch (x) { err.textContent = x.message; }
  } }, h('img', { src: '/icon.svg', alt: '' }), h('h1', {}, first ? 'Set up Local Mail' : 'Local Mail'),
  h('p.soft', {}, first ? 'Your mail and files stay on this computer. Choose a password of at least 10 characters. It can’t be recovered, so keep it somewhere safe.' : 'Enter your password to open your mail and files.'),
  pass, err, h('button.primary', {}, first ? 'Set password' : 'Sign in'))));
  pass.focus();
}

async function render() {
  const turn = ++state.turn, r = route(), drive = r[0] === 'drive';
  state.picked.clear();
  try {
    state.info = await api('overview', { identity: state.identity });
    if (state.identity && !identity(state.identity)) { state.identity = null; return render(); }
    let page;
    if (!state.info.identities.length && !drive) page = welcome();
    else if (drive) page = await drivePage(r);
    else if (r[0] === 'talk') { page = await talkPage(r); state.info = await api('overview', { identity: state.identity }); } // opening it marked it read
    else page = await mailPage(r);
    if (turn !== state.turn) return;
    $('#app').replaceChildren(shell(r, page));
  } catch (e) {
    toast(e.message);
    if (turn === state.turn && r[0] === 'talk' && state.info) go('mail', 'inbox');
  }
}

function shell(r, page) {
  const drive = r[0] === 'drive', { info } = state, box = h('div.shell');
  const word = h('input', { type: 'search', 'aria-label': 'Search', placeholder: drive ? 'Search files' : 'Search mail, or try from:name, has:attachment', value: r[1] === 'search' ? r[2] : '' });
  const item = (on, ic, label, click, n) => h('button.item' + (on ? '.on' : ''), { onclick: click, 'aria-current': on ? 'page' : null }, ic, h('span.cut', {}, label), n ? h('span.n', {}, String(n)) : null);
  const pick = id => () => { state.identity = id; state.page = 0; go('mail', 'inbox'); };
  const nav = drive
    ? [h('button.new', { onclick: e => menu(e, [['New folder', () => newFolder(folderOf(r))], ['Upload files', () => pickFiles(fs => uploadAll(fs, folderOf(r)))]]) }, icon('plus'), 'New'),
      DRIVE.map(([k, l, i]) => item(r[1] === k, icon(i), l, () => go('drive', k))),
      h('p.soft', { style: 'padding:16px 14px' }, size(info.usage.used) + ' used on this computer')]
    : [h('button.new', { onclick: () => compose() }, icon('pen'), 'Compose'),
      VIEWS.map(([k, l, i]) => item(r[0] === 'mail' && r[1] === k, icon(i), l, () => { state.page = 0; go('mail', k); }, info.counts[k])),
      h('h2', {}, 'Business emails', iconButton('plus', 'New business email', () => editIdentity())),
      info.identities.length > 1 ? item(!state.identity, icon('mail'), 'All together', pick(null)) : null,
      info.identities.map(i => h('div.row', {}, item(state.identity === i.id, h('span.dot', { color: i.color }), i.business || i.address, pick(i.id), i.unread), iconButton('more', 'Edit ' + i.address, () => editIdentity(i)))),
      h('h2', {}, 'Labels', iconButton('plus', 'New label', () => editLabel())),
      info.labels.map(l => h('div.row', {}, item(r[1] === 'label' && +r[2] === l.id, icon('tag'), l.name, () => { state.page = 0; go('mail', 'label', l.id); }), iconButton('more', 'Edit label ' + l.name, () => editLabel(l))))];
  box.append(h('header', {},
    iconButton('menu', 'Menu', () => box.classList.toggle('nav-open'), 'icon.menu-btn'),
    h('div.brand', {}, h('img', { src: '/icon.svg', alt: '' }), 'Local Mail'),
    h('form.search', { onsubmit: e => { e.preventDefault(); state.page = 0; const q = word.value.trim(); q ? go(drive ? 'drive' : 'mail', 'search', q) : go(drive ? 'drive' : 'mail', drive ? 'files' : 'inbox'); } }, icon('search'), word),
    h('div.apps', {}, h('button' + (drive ? '' : '.on'), { onclick: () => go('mail', 'inbox') }, icon('mail'), 'Mail'), h('button' + (drive ? '.on' : ''), { onclick: () => go('drive', 'files') }, icon('drive'), 'Drive')),
    h('button', { onclick: attempt(async () => { await api('logout'); door(false); }) }, 'Sign out')),
  h('nav', { 'aria-label': drive ? 'Drive' : 'Mail' }, nav), page);
  return box;
}

const empty = (title, text, button) => h('div.empty', {}, h('h2', {}, title), h('p.soft', {}, text), button);
const welcome = () => h('main', {}, empty('Make your first business email', 'Give it a name and an address. You can make as many as you like and switch between them on the left.', h('button.primary', { onclick: () => editIdentity() }, 'New business email')));

// ---- mail ----
const act = attempt(async (action, targets, done, label) => { await api('act', { action, threads: targets, label }); if (done) toast(done); });
function actions(view, targets, after) {
  const n = targets.length, some = n === 1 ? 'Conversation' : plural(n, 'conversation');
  const b = (ic, label, action, done) => iconButton(ic, label, async () => { await act(action, targets, done); after(action); });
  if (view === 'trash') return [b('undo', 'Restore', 'restore', some + ' restored'), h('button.danger', { onclick: () => ask('Delete forever?', 'This can’t be undone.', 'Delete forever', async () => { await api('act', { action: 'delete', threads: targets }); after('delete'); }) }, 'Delete forever')];
  return [view === 'spam' || view === 'all' ? b('inbox', 'Move to inbox', 'inbox', some + ' moved to inbox') : b('box', 'Archive', 'archive', some + ' archived'),
    view === 'spam' ? null : b('warn', 'Report spam', 'spam', some + ' moved to spam'), b('trash', 'Move to bin', 'trash', some + ' moved to bin'),
    b('mail', 'Mark as unread', 'unread'), iconButton('tag', 'Label', e => labelMenu(e, targets, after))];
}
function labelMenu(e, targets, after) {
  menu(e, [...state.info.labels.map(l => [l.name, async () => { await act('label', targets, 'Labelled ' + l.name, l.id); after('label'); }]), ['New label…', () => editLabel()]]);
}

async function mailPage(r) {
  const [, view, value] = r, q = view === 'search' ? value : '', label = view === 'label' ? +value : null;
  const data = await api('threads', { view: q || label ? 'all' : view, label, q, identity: state.identity, page: state.page });
  state.rows = data.rows;
  const title = q ? 'Results for “' + q + '”' : label ? (state.info.labels.find(l => l.id === label) || { name: 'Label' }).name : (VIEWS.find(v => v[0] === view) || VIEWS[0])[1];
  const tools = h('div.row'), all = h('input', { type: 'checkbox', 'aria-label': 'Select all', onchange: () => { boxes.forEach(([c, row, line]) => { c.checked = all.checked; mark(c, row, line); }); } });
  const boxes = [];
  const mark = (c, row, line) => { c.checked ? state.picked.set(row.thread + row.identity, [row.thread, row.identity]) : state.picked.delete(row.thread + row.identity); line.classList.toggle('picked', c.checked); showTools(); };
  const showTools = () => tools.replaceChildren(...(state.picked.size ? actions(view, [...state.picked.values()], render).filter(Boolean) : [iconButton('refresh', 'Refresh', render), h('h1', {}, title)]));
  const lines = data.rows.map(row => {
    const me = identity(row.identity), open = () => row.draft ? openDraft(row.draft) : go('talk', row.thread, row.identity, view, value || '');
    const c = h('input', { type: 'checkbox', 'aria-label': 'Select ' + (row.subject || 'conversation'), onclick: e => e.stopPropagation(), onchange: () => mark(c, row, line) });
    const star = iconButton('star', row.starred ? 'Remove star' : 'Star', async e => { e.stopPropagation(); await act(row.starred ? 'unstar' : 'star', [[row.thread, row.identity]]); render(); }, 'star' + (row.starred ? '.on' : ''));
    const line = h('div.mail' + (row.unread ? '.unread' : ''), { onclick: open }, c, star,
      h('span.who.cut', {}, row.people.join(', '), row.count > 1 ? h('span.soft', {}, ' ' + row.count) : null),
      h('div.text.cut', {}, h('button.open.subject', { onclick: e => { e.stopPropagation(); open(); } }, row.subject || '(no subject)'), h('span.soft', {}, row.snippet ? ' – ' + row.snippet : '')),
      h('span.tags', {}, row.waiting ? h('span.tag.wait', {}, 'Waiting') : null, row.labels.map(l => h('span.tag', {}, l.name)), row.files ? icon('clip') : null, !state.identity && state.info.identities.length > 1 ? h('span.dot', { color: me.color, title: me.address }) : null),
      h('time', {}, when(row.date)));
    boxes.push([c, row, line]); return line;
  });
  showTools();
  const pager = state.page || data.more ? h('div.row', { style: 'margin-left:auto' }, h('button', { disabled: !state.page, onclick: () => { state.page--; render(); } }, 'Newer'), h('button', { disabled: !data.more, onclick: () => { state.page++; render(); } }, 'Older')) : null;
  const NOTHING = { inbox: ['Your inbox is empty', 'Mail sent to your business emails shows up here.'], outbox: ['Nothing is waiting', 'Mail to outside addresses waits here until outside sending is connected.'] };
  return h('main', {}, h('div.bar', {}, lines.length ? all : null, tools, pager),
    view === 'outbox' && lines.length ? h('p.note', { style: 'margin:12px 20px' }, 'These haven’t been sent. Local Mail isn’t connected to the outside email network yet.') : null,
    lines.length ? lines : empty(...(NOTHING[view] || (q ? ['No mail matches', 'Try fewer words, or search a name or address.'] : ['Nothing here yet', '']))));
}

function linked(text) {
  return text.split(/(https?:\/\/[^\s<>"]+)/).map((t, i) => i % 2 ? h('a', { href: t, target: '_blank', rel: 'noopener noreferrer' }, t) : t);
}
const quoted = m => `\n\nOn ${when(m.date, true)}, ${m.from_name || m.from_addr} wrote:\n` + m.body.split('\n').map(l => '> ' + l).join('\n');
const again = (word, s) => new RegExp('^' + word + ':', 'i').test(s) ? s : `${word}: ${s}`;

async function talkPage([, thread, idText, view, value]) {
  const id = +idText, me = identity(id), data = await api('thread', { thread, identity: id, trash: view === 'trash' });
  const back = () => value ? go('mail', view, value) : go('mail', view || 'inbox'), target = [[thread, id]];
  const real = data.messages.filter(m => m.place !== 'drafts'), last = real[real.length - 1], subject = data.messages[0].subject;
  const reply = everyone => {
    const mine = last.from_addr === me.address, list = s => s.split(', ').filter(Boolean);
    const to = mine ? list(last.to_addrs) : [last.from_addr];
    const others = everyone ? [...(mine ? [] : list(last.to_addrs)), ...list(last.cc)].filter(a => a.toLowerCase() !== me.address && !to.includes(a)) : [];
    compose({ identity: id, thread, to: to.join(', '), cc: others.join(', '), subject: again('Re', subject), body: quoted(last) });
  };
  const forward = () => compose({ identity: id, subject: again('Fwd', subject), body: quoted(last), attachments: last.attachments.map(a => ({ attachment: a.id, name: a.name, size: a.size })) });
  return h('main', {}, h('div.bar', {}, iconButton('back', 'Back', back), actions(view, target, a => a === 'label' ? render() : back())),
    h('div.talk', {}, h('div.row', { style: 'flex-wrap:wrap;margin-bottom:16px' }, h('h1', {}, subject || '(no subject)'),
      data.labels.map(l => h('span.tag.row', {}, l.name, h('button', { style: 'padding:0 3px', 'aria-label': 'Remove label ' + l.name, onclick: async () => { await act('unlabel', target, null, l.id); render(); } }, '×')))),
    data.messages.map(m => {
      const name = m.from_name || m.from_addr, sender = state.info.identities.find(i => i.address === m.from_addr);
      return h('article.msg', {}, h('div.row', {}, h('span.face', { color: sender ? sender.color : '#56645f', 'aria-hidden': 'true' }, name[0].toUpperCase()),
        h('div.grow', {}, h('div.cut', {}, h('strong', {}, name), h('span.soft', {}, ` <${m.from_addr}>`)),
          h('div.soft.cut', {}, 'to ' + ([m.to_addrs, m.cc].filter(Boolean).join(', ') || 'undisclosed people') + (m.bcc ? ', bcc ' + m.bcc : ''))),
        m.place === 'drafts' ? h('button', { onclick: () => openDraft(m.id) }, 'Edit draft') : null, h('time.soft', {}, when(m.date, true))),
      m.waiting ? h('p.note', {}, 'Not sent yet to ' + m.waiting + '. Outside sending isn’t connected.') : null,
      h('div.body', {}, linked(m.body)),
      m.attachments.length ? h('div.clips', {}, m.attachments.map(a => h('div.clip', {}, h('button.open.cut', { onclick: () => preview('attachment', a) }, a.name), h('span.soft', {}, size(a.size)),
        iconButton('drive', 'Save to Drive', attempt(async () => { await api('save_attachment', { id: a.id }); toast('Saved to My files'); }))))) : null);
    }),
    last && view !== 'trash' ? h('div.row', {}, h('button.primary', { onclick: () => reply(false) }, 'Reply'), h('button', { onclick: () => reply(true) }, 'Reply all'), h('button', { onclick: forward }, 'Forward')) : null));
}

const openDraft = attempt(async id => {
  const d = await api('draft', { id });
  compose({ identity: d.identity_id, thread: d.thread, draft: id, to: d.to_addrs, cc: d.cc, bcc: d.bcc, subject: d.subject, body: d.body, saved: true, attachments: d.attachments.map(a => ({ attachment: a.id, name: a.name, size: a.size })) });
});

let openCompose = null;
async function compose(m = {}) {
  if (!state.info.identities.length) return editIdentity();
  if (openCompose && !await openCompose()) return;
  const start = m.identity || state.identity || state.info.identities[0].id, clips = [...(m.attachments || [])];
  const sign = id => { const s = identity(id).signature; return s ? '\n\n' + s : ''; };
  const field = (value, label) => h('input', { value: value || '', 'aria-label': label, autocomplete: 'off', oninput: () => dirty = true });
  let dirty = false, current = sign(start), busy = 0;
  const from = h('select', { 'aria-label': 'From', onchange: () => { const next = sign(+from.value); if (current && body.value.includes(current)) body.value = body.value.replace(current, () => next); else if (!current) body.value += next; current = next; dirty = true; } },
    state.info.identities.map(i => h('option', { value: i.id, selected: i.id === start }, `${i.name} <${i.address}>`)));
  const to = field(m.to, 'To'), cc = field(m.cc, 'Cc'), bcc = field(m.bcc, 'Bcc'), subject = field(m.subject, 'Subject');
  subject.placeholder = 'Subject';
  const body = h('textarea', { 'aria-label': 'Message', oninput: () => dirty = true, value: m.saved ? m.body : current + (m.body || '') });
  const list = h('div.clips'), show = () => list.replaceChildren(...clips.map(c => h('div.clip', {}, h('span.cut', {}, c.name), h('span.soft', {}, size(c.size)), iconButton('x', 'Remove ' + c.name, () => { clips.splice(clips.indexOf(c), 1); dirty = true; show(); }))));
  const values = () => ({ identity: +from.value, to: to.value, cc: cc.value, bcc: bcc.value, subject: subject.value, body: body.value, thread: m.thread || null, draft: m.draft || null, attachments: clips });
  const shut = () => { openCompose = null; $('#compose').replaceChildren(); };
  const close = async () => {
    if (busy) { toast('Wait for the attachment to finish.'); return false; }
    try { if (dirty) { await api('save_draft', values()); toast('Draft saved'); } } catch (e) { toast(e.message); return false; }
    const changed = dirty; shut(); if (changed) await render(); return true;
  };
  const extra = h('div', { hidden: !(m.cc || m.bcc) }, h('label', {}, h('span', {}, 'Cc'), cc), h('label', {}, h('span', {}, 'Bcc'), bcc));
  const sendButton = h('button.primary', { onclick: async () => {
    if (busy) return toast('Wait for the attachment to finish.');
    sendButton.disabled = true;
    try {
      const r = await api('send', values()); shut();
      toast(r.waiting.length ? `${r.delivered ? 'Delivered to your own addresses. ' : ''}Waiting to send to ${r.waiting.join(', ')}` : 'Message sent'); render();
    } catch (e) { toast(e.message); sendButton.disabled = false; }
  } }, 'Send');
  const addFiles = attempt(async files => { busy++; try { for (const f of files) { clips.push(await request('/upload?name=' + encodeURIComponent(f.name), f)); dirty = true; show(); } } finally { busy--; } });
  openCompose = close; show();
  $('#compose').replaceChildren(h('section.compose', { 'aria-label': 'New message', onkeydown: e => { if (e.key === 'Escape') close(); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) sendButton.click(); } },
    h('div.head', {}, h('span.grow', {}, m.thread ? 'Reply' : 'New message'), iconButton('x', 'Save and close', close)),
    h('label', {}, h('span', {}, 'From'), from), h('label', {}, h('span', {}, 'To'), to, h('button', { type: 'button', onclick: e => { e.preventDefault(); extra.hidden = !extra.hidden; } }, 'Cc/Bcc')), extra,
    h('label', {}, subject), body, list,
    h('div.foot', {}, sendButton, iconButton('clip', 'Attach files', () => pickFiles(addFiles)),
      iconButton('drive', 'Attach from Drive', () => fromDrive(f => { clips.push({ file: f.id, name: f.name, size: f.size }); dirty = true; show(); })), h('span.grow'),
      iconButton('trash', 'Discard draft', attempt(async () => { if (m.draft) await api('discard_draft', { id: m.draft }); shut(); render(); })))));
  (m.to ? body : to).focus(); if (m.to && !m.saved) body.setSelectionRange(0, 0);
}

// ---- drive ----
const folderOf = r => r[1] === 'files' && r[2] ? +r[2] : null;
const change = (name, data, done) => attempt(async () => { await api(name, data); if (done) toast(done); render(); })();
const newFolder = parent => form('New folder', [['name', 'Name']], 'Create', async v => { await api('new_folder', { name: v.name, parent }); });
function pickFiles(fn) { const i = h('input', { type: 'file', multiple: true, onchange: () => fn([...i.files]) }); i.click(); }
const uploadAll = attempt(async (files, parent) => {
  let n = 0;
  try { for (const f of files) { toast(`Uploading ${f.name}…`); await request(`/upload?to=drive&name=${encodeURIComponent(f.name)}${parent ? '&parent=' + parent : ''}`, f); n++; } }
  finally { if (n) await render(); }
  toast(plural(n, 'file') + ' uploaded');
});

async function drivePage(r) {
  const [, view, value] = r, folder = folderOf(r), q = view === 'search' ? value : '';
  const { rows, path } = await api('files', { view, folder, q });
  const options = f => view === 'trash'
    ? [['Restore', () => change('restore', { id: f.id }, 'Restored')], ['Delete forever', () => ask('Delete forever?', `“${f.name}”${f.is_folder ? ' and everything in it' : ''} will be gone for good.`, 'Delete forever', async () => { await api('delete', { id: f.id }); render(); })]]
    : [f.is_folder ? null : ['Download', () => { location.href = '/file/' + f.id; }], f.is_folder ? null : ['Email this file', () => compose({ attachments: [{ file: f.id, name: f.name, size: f.size }] })],
      ['Rename', () => form('Rename', [['name', 'Name', f.name]], 'Save', v => api('rename', { id: f.id, name: v.name }))], ['Move', () => moveFile(f)],
      [f.starred ? 'Remove star' : 'Star', () => change('star', { id: f.id, on: !f.starred })], ['Move to bin', () => change('trash', { id: f.id }, 'Moved to bin')]].filter(Boolean);
  const tile = f => {
    const open = () => view === 'trash' ? toast('Restore it to open it.') : f.is_folder ? go('drive', 'files', f.id) : preview('file', f);
    return h('div.tile', {}, f.is_folder ? null : h('button.pic', { onclick: open, tabIndex: -1, 'aria-hidden': 'true' }, /^image\/(png|jpeg|gif|webp)$/.test(f.mime) ? h('img', { src: `/file/${f.id}?inline=1`, alt: '', loading: 'lazy' }) : icon('file')),
      h('div.name', {}, f.is_folder ? icon('folder') : null, h('button.open.grow.cut', { onclick: open, title: f.name }, f.name), f.starred ? h('span.starred', { title: 'Starred' }, icon('star')) : null, iconButton('more', 'Options for ' + f.name, e => menu(e, options(f)))));
  };
  const title = q ? `Results for “${q}”` : (DRIVE.find(d => d[0] === view) || DRIVE[0])[1];
  const group = (name, items) => items.length ? [h('h2', {}, name), h('div.grid', {}, items.map(tile))] : null;
  const page = h('main.drive', {}, h('div.bar.crumbs', {}, h('button', { onclick: () => q ? render() : go('drive', view) }, title), path.map(p => ['›', h('button', { onclick: () => go('drive', 'files', p.id) }, p.name)])),
    rows.length ? [group('Folders', rows.filter(f => f.is_folder)), group('Files', rows.filter(f => !f.is_folder)), h('div', { style: 'height:24px;flex:none' })]
      : view === 'files' ? empty(folder ? 'This folder is empty' : 'No files yet', 'Drop files here, or upload them.', h('button.primary', { onclick: () => pickFiles(fs => uploadAll(fs, folder)) }, 'Upload files')) : empty(q ? 'No files match' : 'Nothing here', ''));
  if (view === 'files') {
    page.addEventListener('dragover', e => { e.preventDefault(); page.classList.add('drop'); });
    page.addEventListener('dragleave', e => { if (!page.contains(e.relatedTarget)) page.classList.remove('drop'); });
    page.addEventListener('drop', e => { e.preventDefault(); page.classList.remove('drop'); if (e.dataTransfer.files.length) uploadAll([...e.dataTransfer.files], folder); });
  }
  return page;
}
const moveFile = attempt(async f => {
  const { rows } = await api('folders'), byId = new Map(rows.map(r => [r.id, r]));
  const full = r => (r.parent_id ? full(byId.get(r.parent_id)) + ' › ' : '') + r.name;
  choose(`Move “${f.name}” to`, [[null, 'My files'], ...rows.filter(r => r.id !== f.id).map(r => [r.id, full(r)])], 'folder', id => change('move', { id: f.id, parent: id }, 'Moved'));
});
const fromDrive = attempt(async (fn, folder = null) => {
  const { rows, path } = await api('files', { folder }), up = path.length > 1 ? path[path.length - 2].id : null;
  choose(path.length ? path[path.length - 1].name : 'Attach from Drive', [...(folder ? [['up', 'Back', 'back']] : []), ...rows.map(f => [f, f.name, f.is_folder ? 'folder' : 'file'])], 'file',
    f => f === 'up' ? fromDrive(fn, up) : f.is_folder ? fromDrive(fn, f.id) : fn(f), 'There are no files here yet.');
});
function preview(kind, f) {
  const url = `/${kind}/${f.id}`, inline = url + '?inline=1';
  const inner = /^image\/(png|jpeg|gif|webp)$/.test(f.mime) ? h('img', { src: inline, alt: f.name }) : ['application/pdf', 'text/plain'].includes(f.mime) ? h('iframe', { src: inline, title: f.name }) : h('p.soft', {}, 'This type of file can’t be shown here. Download it to open it.');
  dialog(f.name, close => [inner, h('div.end', {}, h('button', { onclick: close }, 'Close'), h('button.primary', { onclick: () => { location.href = url; } }, 'Download'))], 'view');
}

// ---- dialogs ----
function dialog(title, fill, cls) {
  const d = h('dialog', { onclose: () => d.remove() }), close = () => d.close();
  if (cls) d.className = cls;
  d.append(h('h2.cut', {}, title), ...fill(close).filter(Boolean)); document.body.append(d); d.showModal(); return d;
}
function form(title, fields, button, save, extra) {
  dialog(title, close => {
    const err = h('p.err', { role: 'alert' }), inputs = {};
    return [h('form', { onsubmit: async e => {
      e.preventDefault(); err.textContent = '';
      try { await save(Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]))); close(); await render(); } catch (x) { err.textContent = x.message; }
    } }, fields.map(([key, label, value, hint, kind]) => {
      inputs[key] = h(kind === 'long' ? 'textarea' : 'input', { value: value || '', readOnly: kind === 'fixed', rows: 4 });
      return h('label.field', {}, h('span', {}, label), inputs[key], hint ? h('small', {}, hint) : null);
    }), err, h('div.end', {}, extra ? extra(close) : null, h('button', { type: 'button', onclick: close }, 'Cancel'), h('button.primary', {}, button)))];
  });
}
const ask = (title, text, button, yes) => dialog(title, close => [h('p', {}, text), h('div.end', {}, h('button', { onclick: close }, 'Cancel'), h('button.primary', { onclick: attempt(async () => { close(); await yes(); }) }, button))]);
const choose = (title, items, ic, pick, none) => dialog(title, close => [h('div.choices', {}, items.map(([v, label, i]) => h('button', { onclick: () => { close(); pick(v); } }, icon(i || ic), h('span.cut', {}, label)))), items.length ? null : h('p.soft', {}, none), h('div.end', {}, h('button', { onclick: close }, 'Cancel'))]);
function menu(e, items) {
  document.querySelectorAll('.menu').forEach(m => m.remove());
  const button = e.currentTarget, at = button.getBoundingClientRect();
  const off = back => { m.remove(); removeEventListener('pointerdown', out, true); if (back === true && button.isConnected) button.focus(); }, out = x => { if (!m.contains(x.target)) off(); };
  const m = h('div.menu', { onkeydown: x => { if (x.key === 'Escape') off(true); } }, items.map(([label, fn]) => h('button', { onclick: () => { off(); fn(); } }, label)));
  document.body.append(m);
  m.style.left = Math.max(8, Math.min(at.left, innerWidth - m.offsetWidth - 8)) + 'px'; m.style.top = Math.max(8, Math.min(at.bottom + 4, innerHeight - m.offsetHeight - 8)) + 'px';
  addEventListener('pointerdown', out, true); m.querySelector('button').focus();
}
function editIdentity(i) {
  form(i ? 'Edit business email' : 'New business email', [
    ['business', 'Business name', i?.business, 'Shown in your list on the left.'], ['name', 'Your name', i?.name, 'People see this as the sender.'],
    ['address', 'Email address', i?.address, i ? 'The address can’t be changed.' : 'Like hello@mybusiness.ca. It works inside Local Mail now. To use it with the outside world later, you need to own the part after the @.', i ? 'fixed' : ''],
    ['signature', 'Signature', i?.signature, 'Added to the end of new messages.', 'long']], i ? 'Save' : 'Create',
  async v => { const r = await api('save_identity', { ...v, id: i?.id }); if (!i) { state.identity = r.id; toast(v.address + ' is ready'); } },
  i && (close => h('button.danger', { type: 'button', style: 'margin-right:auto', onclick: () => { close(); form('Delete ' + i.address, [['confirm', 'Type the address to delete it', '', 'All mail in this address will be deleted for good.']], 'Delete', v => api('delete_identity', { id: i.id, confirm: v.confirm })); } }, 'Delete')));
}
const editLabel = l => form(l ? 'Edit label' : 'New label', [['name', 'Name', l?.name]], l ? 'Save' : 'Create', v => api('save_label', { name: v.name, id: l?.id }),
  l && (close => h('button.danger', { type: 'button', style: 'margin-right:auto', onclick: attempt(async () => { await api('delete_label', { id: l.id }); close(); go('mail', 'inbox'); }) }, 'Delete')));

addEventListener('hashchange', render);
(async () => { try { const s = await api('status'); s.signed_in ? render() : door(s.setup); } catch (e) { toast(e.message); } })();
