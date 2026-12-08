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
    list.replaceChildren(...(jobs.length ? jobs.map(j => {
      const li = el('li', j.state);
      li.append(el('div', 'state', T['st_' + j.state]), el('div', 'url', j.url));
      const text = j.state === 'running' ? j.progress : j.summary;
      if (text) li.append(el('pre', '', text));
      return li;
    }) : [el('li', 'empty', T.queue_empty)]));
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
  async function refreshApple() {
    const { data } = await api('GET', '/api/apple');
    const b = $('#apple-status');
    b.textContent = T['apple_' + data.state] || data.state;
    b.className = 'badge ' + (data.state === 'logged_in' ? 'ok' : data.state === 'error' ? 'error' : '');
  }
  refreshApple(); setInterval(refreshApple, 5000);
  $('#apk-form').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('.msg', form), btn = $('button', form);
    btn.disabled = true; say(msg, T.uploading);
    const r = await api('POST', '/api/apple/apk', new FormData(form));
    btn.disabled = false; form.reset();
    say(msg, r.ok ? T.apple_ready : T.apple_wrong_version, r.ok ? 'good' : 'bad');
    refreshApple();
  });
  $('#apple-login').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('.msg', form), btn = $('button', form);
    btn.disabled = true; say(msg, T.saving);
    const r = await api('POST', '/api/apple/login', Object.fromEntries(new FormData(form)));
    btn.disabled = false; form.password.value = '';
    if (r.data.state === 'challenge') { say(msg, ''); $('#apple-code').hidden = false; $('#apple-code input').focus(); }
    else if (r.data.state === 'ok') say(msg, T.saved_ok, 'good');
    else say(msg, T.login_error, 'bad');
    refreshApple();
  });
  $('#apple-code').addEventListener('submit', async ev => {
    ev.preventDefault();
    const form = ev.target, msg = $('.msg', form);
    const r = await api('POST', '/api/apple/challenge', { code: form.code.value });
    form.reset();
    if (r.data.state === 'ok') { say(msg, T.saved_ok, 'good'); form.hidden = true; }
    else if (r.data.state === 'challenge') say(msg, T.code_label);
    else say(msg, T.login_error, 'bad');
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
}
