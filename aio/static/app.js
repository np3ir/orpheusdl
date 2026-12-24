// Minimal page logic: forms -> JSON API; the downloads list refreshes every 2 s.
const T = JSON.parse(document.getElementById('texts').textContent);
const page = document.body.dataset.page;
const $ = (sel, root = document) => root.querySelector(sel);

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, opts);
  let data = {};
  try { data = await r.json(); } catch (e) {}
  return { ok: r.ok, status: r.status, data };
}
function say(el, text, kind) { el.textContent = text; el.className = 'msg' + (kind ? ' ' + kind : ''); }
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }

async function refreshAccounts() {
  const { data } = await api('GET', '/api/accounts');
  document.querySelectorAll('[data-status]').forEach(b => {
    const st = data[b.dataset.status] || 'missing';
    b.textContent = T['acc_' + st]; b.className = 'badge ' + st;
  });
}

if (page === 'inicio') {
  const form = $('#job-form'), msg = $('#job-msg');
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const r = await api('POST', '/api/jobs', { url: form.url.value.trim(), quality: form.quality.value });
    if (r.ok) { form.url.value = ''; say(msg, ''); refreshJobs(); } else say(msg, T.bad_link, 'bad');
  });
  async function refreshJobs() {
    const { data } = await api('GET', '/api/jobs');
    $('#preparing').hidden = !data.preparing;
    const list = $('#jobs');
    const jobs = (data.jobs || []).slice().reverse();
    const focused = document.activeElement?.dataset.id;   // the list is drawn again every 2 s
    list.replaceChildren(...(jobs.length ? jobs.map(j => {
      const li = el('li', j.state);
      li.append(el('div', 'state', T['st_' + j.state]), el('div', 'url', j.url));
      const text = j.state === 'running' ? j.progress : j.summary;
      if (text) li.append(el('pre', '', text));
      if (j.state === 'cancelled') li.append(el('div', 'small', T.cancelled_note));
      if (j.state === 'queued' || j.state === 'running') {
        const b = el('button', 'cancel', T.cancel_button);
        b.dataset.id = j.id;
        b.setAttribute('aria-label', `${T.cancel_button}: ${j.url}`);
        b.addEventListener('click', async () => { b.disabled = true; await api('POST', `/api/jobs/${j.id}/cancel`); refreshJobs(); });
        li.append(b);
      }
      return li;
    }) : [el('li', 'empty', T.queue_empty)]));
    if (focused) [...list.querySelectorAll('.cancel')].find(b => b.dataset.id === focused)?.focus();
  }
  refreshJobs(); setInterval(refreshJobs, 2000);
}

if (page === 'cuentas') {
  refreshAccounts();
  document.querySelectorAll('form.account').forEach(form => form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const msg = $('.msg', form), btn = $('button', form);
    btn.disabled = true; say(msg, T.saving);
    const body = Object.fromEntries(new FormData(form));
    const r = await api('POST', '/api/accounts/' + form.dataset.service, body);
    btn.disabled = false;
    form.querySelectorAll('input[type=password]').forEach(i => i.value = '');
    if (r.ok && r.data.state === 'ok') say(msg, T.saved_ok, 'good'); else say(msg, T.saved_error, 'bad');
    refreshAccounts();
  }));
  $('#qobuz-start').addEventListener('click', async ev => {
    const btn = ev.target, msg = $('[data-service=qobuz] .msg');
    btn.disabled = true; say(msg, T.saving);
    const r = await api('POST', '/api/accounts/qobuz/start');
    if (r.ok) { location.href = r.data.url; return; }
    btn.disabled = false; say(msg, T[r.data.detail] || T.saved_error, 'bad');
  });
  $('#tidal-start').addEventListener('click', async () => {
    const box = $('[data-service=tidal]'), msg = $('.msg', box);
    say(msg, T.saving);
    const r = await api('POST', '/api/accounts/tidal/start');
    if (!r.ok) { say(msg, T.saved_error, 'bad'); return; }
    say(msg, '');
    const a = $('#tidal-link'); a.href = r.data.url; a.textContent = r.data.url;
    $('#tidal-code').textContent = r.data.code; $('#tidal-box').hidden = false;
    const timer = setInterval(async () => {
      const p = await api('GET', '/api/accounts/tidal/poll');
      if (p.data.state === 'pending') return;
      clearInterval(timer); $('#tidal-box').hidden = true;
      say(msg, p.data.state === 'ok' ? T.saved_ok : T.saved_error, p.data.state === 'ok' ? 'good' : 'bad');
      refreshAccounts();
    }, 2000);
  });
}

if (page === 'apple') {
  const appleProblem = state => ({ busy: T.apple_busy, no_subscription: T.apple_no_subscription })[state] || T.login_error;
  async function refreshApple() {
    const { data } = await api('GET', '/api/apple');
    const b = $('#apple-status');
    b.textContent = T['apple_' + data.state] || data.state;
    b.className = 'badge ' + (data.state === 'logged_in' ? 'ok' : '');
  }
  refreshApple(); setInterval(refreshApple, 5000);
  $('#apple-login').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('.msg', form), btn = $('button', form);
    btn.disabled = true; say(msg, T.saving);
    const r = await api('POST', '/api/apple/login', Object.fromEntries(new FormData(form)));
    btn.disabled = false; form.password.value = '';
    if (r.data.state === 'challenge') { say(msg, ''); $('#apple-code').hidden = false; $('#apple-code input').focus(); }
    else if (r.data.state === 'ok') say(msg, T.saved_ok, 'good');
    else { say(msg, appleProblem(r.data.state), 'bad'); $('#apple-code').hidden = true; }
    refreshApple();
  });
  $('#apple-code').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('#apple-login .msg'), btn = $('button', form);
    btn.disabled = true; say(msg, T.saving);
    const r = await api('POST', '/api/apple/challenge', { code: form.code.value });
    btn.disabled = false; form.reset();
    if (r.data.state !== 'challenge') form.hidden = true;
    if (r.data.state === 'ok') say(msg, T.saved_ok, 'good');
    else if (r.data.state === 'challenge') say(msg, T.code_label);
    else say(msg, appleProblem(r.data.state), 'bad');
    refreshApple();
  });
}

if (page === 'ajustes') {
  $('#settings-form').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('.msg', form);
    const on = [...form.querySelectorAll('input[name=service]:checked')].map(i => i.value);
    const all = [...form.querySelectorAll('input[name=service]')].map(i => i.value);
    const r = await api('POST', '/api/settings', { quality: form.quality.value, disabled_services: all.filter(s => !on.includes(s)) });
    say(msg, r.ok ? T.settings_saved : T.saved_error, r.ok ? 'good' : 'bad');
  });

  const naming = $('#naming-form');
  for (const group of naming.querySelectorAll('.naming')) {
    const choice = $('select', group), text = $('input', group), pieces = [...group.querySelectorAll('[data-piece]')];
    const show = () => {
      $('.custom', group).hidden = choice.value !== 'custom';
      $('.result', group).textContent = pieces.reduce((out, b) => out.replaceAll(`{${b.dataset.piece}}`, b.dataset.sample), text.value);
    };
    // Custom starts from the format that was chosen, so there is something to change.
    choice.addEventListener('change', () => { if (choice.value !== 'custom') text.value = choice.value; show(); });
    text.addEventListener('input', show);
    pieces.forEach(b => b.addEventListener('click', () => {
      text.setRangeText(`{${b.dataset.piece}}`, text.selectionStart, text.selectionEnd, 'end');
      text.focus(); show();
    }));
    show();
  }
  naming.addEventListener('submit', async ev => {
    ev.preventDefault();
    const r = await api('POST', '/api/naming', { folders: naming.elements.folders.value, names: naming.elements.names.value });
    say($('.msg', naming), r.ok ? T.settings_saved : T[r.data.detail] || T.format_unknown, r.ok ? 'good' : 'bad');
  });
}
