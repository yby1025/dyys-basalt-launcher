'use strict';

const $ = (s) => document.querySelector(s);

// 所有进 innerHTML 的动态值一律转义（含引号），目录名、档案字段都可能带注入串。
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const LS = {
  profile: 'basalt.profile',
  autoBasalt: 'basalt.autoBasalt',
  theme: 'basalt.theme',
};
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};

let APP = { profiles: [], gpus: [], status: {}, paths: {} };
let selected = store.get(LS.profile, null);
let logOffset = 0;
let lastState = null;
let lastOk = Date.now();
let failStreak = 0;
let tick = 0;
let framePort = null;

/* ---------------- theme ---------------- */
function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
}

function applyTheme(t, persist) {
  const theme = t === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', theme);
  if (persist !== false) store.set(LS.theme, theme);
  const label = $('#themeLabel');
  if (label) label.textContent = theme === 'light' ? '夜间' : '白天';
  const btn = $('#btnTheme');
  if (btn) btn.title = theme === 'light' ? '切到夜间模式' : '切到白天模式';
  api('/api/theme?t=' + theme).catch(() => {});
}

function toggleTheme() {
  applyTheme(currentTheme() === 'light' ? 'dark' : 'light', true);
}

/* ---------------- data ---------------- */
async function api(path, opts) {
  const r = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}));
  let j = null;
  try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error((j && (j.error || j.note)) || ('HTTP ' + r.status));
  return j;
}

function profileById(id) { return APP.profiles.find(p => p.id === id); }
function currentProfile() { return profileById(selected) || APP.profiles[0] || null; }

function knobsOf(id) {
  return store.get('basalt.knobs.' + id, {});
}
function setKnob(id, key, val) {
  const k = knobsOf(id); k[key] = val; store.set('basalt.knobs.' + id, k);
}
function gpusOf(id) {
  const p = profileById(id);
  const saved = store.get('basalt.gpus.' + id, null);
  return saved && saved.length ? saved : (p ? p.gpu_default.slice() : []);
}
function setGpus(id, list) { store.set('basalt.gpus.' + id, list); }
function portOf(id) {
  const p = profileById(id);
  return store.get('basalt.port.' + id, (p && p.port) || 8080);
}
function gpuModeOf(id) {
  const p = profileById(id);
  return store.get('basalt.gpumode.' + id, (p && p.gpu_mode_default) || 'peer');
}
function gpuShareOf(id) {
  return store.get('basalt.gpushare.' + id, '');
}

/* ---------------- 输入校验 ---------------- */
function setFieldValidity(input, err) {
  input.classList.toggle('bad', !!err);
  let m = input.parentElement.querySelector('.valid-msg');
  if (!m) {
    m = document.createElement('span');
    m.className = 'valid-msg';
    input.parentElement.appendChild(m);
  }
  m.textContent = err || '';
  m.style.display = err ? '' : 'none';
}
function shareError(gpus, text) {
  if (gpus.length <= 1) return '';         // 单卡不写 gpu-share，字段不生效，不做要求
  const s = (text || '').trim();
  if (!s) return '';                       // 留空 = 按模式自动
  const parts = s.split(',').map(x => x.trim());
  if (parts.some(x => !/^\d+(\.\d+)?$/.test(x) || parseFloat(x) <= 0))
    return '须为英文逗号分隔的正数，例如 3,1';
  if (parts.length !== gpus.length)
    return '每卡一个份额：当前选 ' + gpus.length + ' 张卡，应填 ' + gpus.length + ' 个数';
  return '';
}
function validateShare() {
  const input = $('#gpuShare');
  const err = shareError(gpusOf(selected), input.value);
  setFieldValidity(input, err);
  return err;
}

/* ---------------- bootstrap ---------------- */
async function boot() {
  bindUI();
  applyTheme(currentTheme(), false);
  await refreshState(true);
  startPolling();
  const h = (location.hash || '').replace('#', '');
  if (h && document.querySelector('#page-' + h)) switchPage(h);
}

async function refreshState(first) {
  try {
    const s = await api('/api/state');
    APP = s;
    const _fp = document.getElementById('footPath');
    if (_fp && s.paths && s.paths.launcher) _fp.textContent = s.paths.launcher;
    if (first) {
      const local = store.get(LS.theme, null);
      if (s.theme && (local === null || local === undefined)) applyTheme(s.theme, false);
    }
    if (!selected && APP.profiles.length) {
      selected = store.get(LS.profile, APP.profiles[0].id);
    }
    if (first && s.status && s.status.state === 'running' && profileById(s.status.profile_id)) {
      selected = s.status.profile_id;
    }
    if (!profileById(selected) && APP.profiles.length) selected = APP.profiles[0].id;
    store.set(LS.profile, selected);
    renderModels();
    renderGpus();
    renderParams();
    renderPresets();
    renderStatus();
    if (s.status && s.status.state === 'running' && !framePort) {
      onReady(s.status.port);
      if (store.get(LS.autoBasalt, true)) switchPage('basalt');
    }
  } catch (e) {
    setStatus('error', '启动器未连接');
  }
}

function startPolling() {
  setInterval(async () => {
    try {
      const s = await api('/api/status');
      APP.status = s;
      APP.gpus = s.gpus || APP.gpus;
      renderStatus();
      renderGpuMeters(s.gpus);
      if (s.state === 'running' && lastState !== 'running') {
        onReady(s.port);
        if (store.get(LS.autoBasalt, true)) switchPage('basalt');
      }
      if (s.state !== 'running' && lastState === 'running') onDown();
      lastState = s.state;
      lastOk = Date.now(); failStreak = 0;
      if (++tick % 7 === 0) refreshState(false).catch(() => {});
    } catch (e) {
      failStreak++;
      if (failStreak >= 3 && Date.now() - lastOk > 8000) location.reload();
    }
  }, 1500);
  setInterval(() => {
    if (document.visibilityState === 'visible' && Date.now() - lastOk > 8000) {
      refreshState(false).then(() => { lastOk = Date.now(); }).catch(() => location.reload());
    }
  }, 5000);
  setInterval(pollLog, 1200);
}

/* ---------------- status ---------------- */
function setStatus(kind, text) {
  const pill = $('#statusPill');
  pill.className = 'status ' + kind;
  $('#statusText').textContent = text;
}

function renderStatus() {
  const s = APP.status || {};
  const map = {
    idle: ['', s.message || '未运行'],
    starting: ['busy', s.message || '加载模型中'],
    running: ['running', '运行中'],
    stopping: ['busy', '停止中'],
  };
  const m = map[s.state] || ['', '未运行'];
  setStatus(m[0], m[1]);
  const busy = s.state !== 'idle';
  $('#btnStart').disabled = busy;
  $('#btnStop').disabled = !busy;
  $('#btnStart').textContent = s.state === 'idle' ? '启动模型' : '运行中…';
  const p = currentProfile();
  const live = (s.state === 'running' || s.state === 'starting') && s.profile_id
    ? profileById(s.profile_id) : null;
  $('#modelChip').textContent = live
    ? (live.name + ' ' + (live.quant || ''))
    : (p ? (p.name + ' ' + (p.quant || '')) : '未选择模型');
  $('#portChip').textContent = '端口 ' + (live ? (s.port || '—') : (portOf(selected) || '—'));
}

/* ---------------- models ---------------- */
/* 模型文件搬走了：选一个新的 .basalt 接回这条档案，参数与预设都不用重配 */
async function relocate(p, el) {
  const label = el.textContent;
  const call = async (url, body) => {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(body || {}) });
    return r.json();
  };
  el.textContent = '选文件…';
  try {
    const j = await call('/api/setup/pick-file', { initial: '', desc: '选择 ' + p.name + ' 的 .basalt 文件' });
    if (!j.ok) { el.textContent = label; return alert(j.error || '打开对话框失败'); }
    if (!j.path) { el.textContent = label; return; }
    el.textContent = '写入中…';
    const j2 = await call('/api/profile/relocate', { id: p.id, path: j.path });
    if (!j2.ok) { el.textContent = label; return alert(j2.error || '接不上'); }
    location.reload();
  } catch (e) {
    el.textContent = label;
    alert('出错：' + e);
  }
}

function renderModels() {
  const wrap = $('#modelGrid');
  wrap.innerHTML = '';
  APP.profiles.forEach(p => {
    const el = document.createElement('div');
    el.className = 'model-card' + (p.id === selected ? ' sel' : '');
    const missing = p.model_exists === false
      ? '<span class="tag tag-fix" title="模型文件搬走了？点这里选新的 .basalt 接上这条档案">文件缺失 · 重新定位</span>'
      : '';
    el.innerHTML = `
      <div class="mc-main">
        <div class="mc-top"><div class="mc-name">${esc(p.name)}</div><div class="mc-quant">${esc(p.quant || '')}</div></div>
        <div class="mc-note">${esc(p.note || '')}</div>
        <div class="mc-tags">${(p.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}${missing}</div>
      </div>
      <div class="mc-size">${p.size_gb ? esc(p.size_gb) + ' GB' : ''}</div>
      <button class="am-del" title="删除这个模型档案（不删模型文件）">×</button>`;
    const fix = el.querySelector('.tag-fix');
    if (fix) fix.onclick = (ev) => { ev.stopPropagation(); relocate(p, fix); };
    el.onclick = () => {
      selected = p.id;
      store.set(LS.profile, p.id);
      renderModels(); renderGpus(); renderParams(); renderPresets(); renderStatus();
    };
    const del = el.querySelector('.am-del');
    let armed = 0;
    del.onclick = (ev) => {
      ev.stopPropagation();
      if (!armed) {
        armed = setTimeout(() => {
          armed = 0; del.textContent = '×'; del.classList.remove('armed');
        }, 4000);
        del.textContent = '确认删除'; del.classList.add('armed');
        return;
      }
      clearTimeout(armed); armed = 0;
      del.disabled = true; del.textContent = '删除中…';
      fetch('/api/profile/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                     body: JSON.stringify({ id: p.id }) })
        .then(r => r.json())
        .then(j => {
          if (j.ok) { location.reload(); return; }
          del.textContent = '×'; del.classList.remove('armed'); del.disabled = false;
          const m = document.getElementById('amMsg');
          if (m) { m.className = 'am-msg warn'; m.textContent = j.error || '删除失败'; }
        })
        .catch(() => { del.textContent = '×'; del.disabled = false; });
    };
    wrap.appendChild(el);
  });
  if (!APP.profiles.length) {
    wrap.innerHTML = '<div class="panel">还没有模型档案。用上面「添加模型」扫描 .basalt 文件加进来。</div>';
  }
}

/* ---------------- gpus ---------------- */
function renderGpus() {
  const list = gpusOf(selected);
  const box = $('#gpuList');
  box.innerHTML = '';
  if (!APP.gpus.length) {
    box.innerHTML = '<div class="panel">nvidia-smi 没返回显卡。</div>';
    return;
  }
  APP.gpus.forEach(g => {
    const pos = list.indexOf(g.index);
    const on = pos >= 0;
    const el = document.createElement('div');
    el.className = 'gpu-row' + (on ? ' on' : '');
    const pct = g.mem_total ? Math.min(100, g.mem_used / g.mem_total * 100) : 0;
    el.innerHTML = `
      <div class="order">${on ? (pos + 1) : '–'}</div>
      <div class="gpu-main">
        <div class="gpu-name">${esc(g.name)}<span>GPU ${g.index} · PCIe x${esc(g.link_width)}</span>
          ${on && pos === 0 && list.length > 1 ? '<span class="role-hint">main</span>' : ''}</div>
        <div class="gpu-bars">
          <div class="bar"><i style="width:${pct}%"></i></div>
          <div class="gpu-vram" data-vram="${g.index}">${(g.mem_used / 1024).toFixed(1)} / ${(g.mem_total / 1024).toFixed(1)} GB</div>
        </div>
      </div>
      <div class="gpu-ctrls">
        ${on ? `<button class="mini" data-up="${g.index}">上移</button>
                <button class="mini" data-down="${g.index}">下移</button>` : ''}
      </div>`;
    el.onclick = (ev) => {
      if (ev.target.closest('button')) return;
      const l = gpusOf(selected); const i = l.indexOf(g.index);
      if (i >= 0) { if (l.length <= 1) return; l.splice(i, 1); } else l.push(g.index);
      setGpus(selected, l); renderGpus(); renderPresets(); renderStatus();
    };
    box.appendChild(el);
  });
  box.querySelectorAll('[data-up]').forEach(b => b.onclick = () => {
    const l = gpusOf(selected); const i = l.indexOf(+b.dataset.up);
    if (i > 0) { [l[i - 1], l[i]] = [l[i], l[i - 1]]; setGpus(selected, l); renderGpus(); renderPresets(); }
  });
  box.querySelectorAll('[data-down]').forEach(b => b.onclick = () => {
    const l = gpusOf(selected); const i = l.indexOf(+b.dataset.down);
    if (i >= 0 && i < l.length - 1) { [l[i + 1], l[i]] = [l[i], l[i + 1]]; setGpus(selected, l); renderGpus(); renderPresets(); }
  });

  const mode = $('#gpuMode');
  mode.value = gpuModeOf(selected);
  mode.onchange = () => { store.set('basalt.gpumode.' + selected, mode.value); renderPresets(); };
  const share = $('#gpuShare');
  share.value = gpuShareOf(selected);
  share.oninput = () => { store.set('basalt.gpushare.' + selected, share.value); validateShare(); renderPresets(); };
  validateShare();
}

function renderGpuMeters(gpus) {
  if (!gpus) return;
  gpus.forEach(g => {
    const el = document.querySelector('[data-vram="' + g.index + '"]');
    if (el) el.textContent = (g.mem_used / 1024).toFixed(1) + ' / ' + (g.mem_total / 1024).toFixed(1) + ' GB';
    const bar = el && el.parentElement.querySelector('.bar i');
    if (bar) bar.style.width = Math.min(100, g.mem_used / g.mem_total * 100) + '%';
  });
}

/* ---------------- params ---------------- */
function renderParams() {
  const p = currentProfile();
  const box = $('#paramGroups');
  box.innerHTML = '';
  if (!p) return;
  const saved = knobsOf(p.id);
  const groups = {};
  (p.knobs || []).forEach(k => {
    (groups[k.group] || (groups[k.group] = [])).push(k);
  });
  Object.keys(groups).forEach(gname => {
    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.innerHTML = `<div class="panel-title">${esc(gname)}</div><div class="grid2"></div>`;
    const grid = panel.querySelector('.grid2');
    groups[gname].forEach(k => {
      const v = (k.key in saved) ? saved[k.key] : k.value;
      const f = document.createElement('label');
      f.className = 'field';
      let input;
      if (k.kind === 'choice') {
        input = document.createElement('select');
        (k.choices || []).forEach(c => {
          const o = document.createElement('option');
          o.value = c; o.textContent = c;
          if (String(c) === String(v)) o.selected = true;
          input.appendChild(o);
        });
      } else {
        input = document.createElement('input');
        input.type = (k.kind === 'int' || k.kind === 'float') ? 'number' : 'text';
        if (k.kind === 'float') input.step = '0.01';
        if (k.kind === 'int') input.step = '1';
        input.value = v;
        input.spellcheck = false;
      }
      input.oninput = input.onchange = () => {
        const val = (k.kind === 'int') ? parseInt(input.value, 10)
                  : (k.kind === 'float') ? parseFloat(input.value)
                  : input.value;
        setKnob(p.id, k.key, (k.kind === 'int' || k.kind === 'float') && isNaN(val) ? null : val); renderPresets();
      };
      const lm = /^(.*?)\s*\((--[\w-]+)\)\s*$/.exec(k.label || "");
      const title = document.createElement('span');
      title.textContent = lm ? lm[1] : k.label;
      let flag = null;
      if (lm) {
        flag = document.createElement('code');
        flag.className = 'flagline';
        flag.textContent = lm[2];
      }
      f.appendChild(title);
      if (flag) f.appendChild(flag);
      f.appendChild(input);
      if (k.hint) {
        const h = document.createElement('p');
        h.className = 'hint'; h.textContent = k.hint;
        f.appendChild(h);
      }
      if (k.presets) {
        const pr = document.createElement('div');
        pr.className = 'presets';
        k.presets.forEach(n => {
          const b = document.createElement('button');
          b.className = 'preset';
          const lab = document.createElement('span');
          lab.textContent = n >= 1048576 ? (Math.round(n / 1048576) + 'M')
                        : n >= 1024 ? (Math.round(n / 1024) + 'K')
                        : String(n);
          b.appendChild(lab);
          b.onclick = () => { input.value = n; setKnob(p.id, k.key, n); renderPresets(); };
          pr.appendChild(b);
        });
        f.appendChild(pr);
      }
      grid.appendChild(f);
    });
    box.appendChild(panel);
  });

  // 模型文件信息
  const mp = document.createElement('div');
  mp.className = 'panel';
  mp.innerHTML = '<div class="panel-title">模型文件</div>';
  const md = document.createElement('p');
  md.className = 'hint';
  md.style.wordBreak = 'break-all';
  md.textContent = (p.model || '') + (p.model_exists === false ? '（文件不存在：搬走了？重新扫描添加即可）' : '');
  mp.appendChild(md);
  box.appendChild(mp);

  const portInput = $('#portInput');
  portInput.value = portOf(p.id);
  portInput.oninput = () => {
    const v = parseInt(portInput.value, 10);
    if (v > 1024 && v < 65536) { store.set('basalt.port.' + p.id, v); renderPresets(); renderStatus(); }
  };
  $('#btnResetParams').onclick = () => {
    localStorage.removeItem('basalt.knobs.' + p.id);
    localStorage.removeItem('basalt.port.' + p.id);
    localStorage.removeItem('basalt.gpumode.' + p.id);
    localStorage.removeItem('basalt.gpushare.' + p.id);
    renderParams(); renderGpus(); renderPresets(); renderStatus();
  };
}

/* ---------------- presets ---------------- */
function ctxLabel(n) {
  if (!n) return '';
  return n >= 1048576 ? (n / 1048576) + 'M' : (n / 1024) + 'K';
}

function presetSummary(pr) {
  const p = profileById(pr.profile_id);
  const bits = [];
  if (p) bits.push(p.name + ' ' + (p.quant || ''));
  bits.push('GPU ' + (pr.gpus || []).join(' → '));
  if ((pr.gpus || []).length > 1) bits.push('模式 ' + (pr.gpu_mode || 'peer'));
  bits.push('端口 ' + pr.port);
  const ctx = (pr.knobs || {}).max_context;
  if (ctx) bits.push('上下文 ' + ctxLabel(ctx));
  return bits.join(' · ');
}

function presetMatches(pr) {
  if (!pr || pr.profile_id !== selected) return false;
  const g = gpusOf(selected);
  if ((pr.gpus || []).join(',') !== g.join(',')) return false;
  if (Number(portOf(selected)) !== Number(pr.port)) return false;
  const p = profileById(selected);
  if (!p) return false;
  if (g.length > 1) {
    if ((pr.gpu_mode || 'peer') !== (gpuModeOf(selected) || 'peer')) return false;
    if ((pr.gpu_share || '') !== (gpuShareOf(selected) || '')) return false;
  }
  const saved = knobsOf(selected);
  return (p.knobs || []).every(k => {
    const want = (k.key in (pr.knobs || {})) ? pr.knobs[k.key] : k.value;
    const have = (k.key in saved) ? saved[k.key] : k.value;
    return String(want) === String(have);
  });
}

function renderPresets() {
  const wrap = $('#presetList');
  if (!wrap) return;
  const list = APP.presets || [];
  wrap.innerHTML = '';
  if (!list.length) {
    wrap.innerHTML = '<div class="panel">还没有预设。到上面把当前配置存一个。</div>';
    return;
  }
  list.forEach(pr => {
    const on = presetMatches(pr);
    const el = document.createElement('div');
    el.className = 'model-card' + (on ? ' sel' : '');
    const tags = [];
    const k = pr.knobs || {};
    if (k.kv) tags.push('KV ' + k.kv);
    if (k.spec) tags.push('spec ' + k.spec);
    if (k.drafter) tags.push('草稿 ' + k.drafter);
    if (k.vision && k.vision !== 'off') tags.push('视觉 ' + k.vision);
    if ((pr.gpus || []).length > 1) tags.push(pr.gpu_mode || 'peer');
    if (pr.saved_at) tags.push(pr.saved_at);
    el.innerHTML = `
      <div class="mc-top"><div class="mc-name">${esc(pr.name)}</div></div>
      ${on ? '<span class="on-badge">当前</span>' : ''}
      <div class="mc-note">${esc(presetSummary(pr))}</div>
      <div class="mc-tags">${tags.map(t => `<span class="tag">${esc(t)}</span>`).join('')}</div>
      ${pr.note ? `<div class="mc-note" style="margin-top:8px">${esc(pr.note)}</div>` : ''}
      <div class="pc-actions">
        <button class="primary mini" data-run="${esc(pr.id)}">启动</button>
        <button class="mini" data-apply="${esc(pr.id)}"${on ? ' disabled' : ''}>${on ? '已应用' : '应用'}</button>
        <button class="mini" data-del="${esc(pr.id)}">删除</button>
      </div>`;
    el.onclick = (ev) => {
      if (ev.target.closest('button')) return;   // 启动/应用/删除按钮各自的动作优先
      applyPreset(pr);                           // 点卡片=应用该预设：高亮与"当前"徽标随之生效
    };
    wrap.appendChild(el);
  });

  const find = id => (APP.presets || []).find(x => x.id === id);

  wrap.querySelectorAll('[data-apply]').forEach(b => b.onclick = () => {
    applyPreset(find(b.dataset.apply));
    switchPage('params');
  });
  wrap.querySelectorAll('[data-run]').forEach(b => b.onclick = () => {
    if (!applyPreset(find(b.dataset.run))) return;
    startModel();
  });
  wrap.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
    const pr = find(b.dataset.del);
    if (!pr) return;
    if (!confirm('删除预设「' + pr.name + '」？')) return;
    try {
      const r = await api('/api/presets', { method: 'POST', body: JSON.stringify({ action: 'delete', id: pr.id }) });
      APP.presets = r.presets || [];
      renderPresets();
    } catch (e) { alert('删除失败：' + e.message); }
  });
}

function applyPreset(pr) {
  if (!pr) return false;
  if (!profileById(pr.profile_id)) {
    alert('这个预设指向的模型配置已经不存在了：' + pr.profile_id);
    return false;
  }
  selected = pr.profile_id;
  store.set(LS.profile, selected);
  store.set('basalt.gpus.' + selected, (pr.gpus || []).slice());
  store.set('basalt.port.' + selected, pr.port);
  store.set('basalt.gpumode.' + selected, pr.gpu_mode || 'peer');
  store.set('basalt.gpushare.' + selected, pr.gpu_share || '');
  store.set('basalt.knobs.' + selected, Object.assign({}, pr.knobs || {}));
  renderModels(); renderGpus(); renderParams(); renderStatus(); renderPresets();
  return true;
}

async function savePreset() {
  const p = currentProfile();
  if (!p) return;
  const name = ($('#presetName').value || '').trim();
  if (!name) { alert('先给预设起个名字'); return; }
  const shareErr = validateShare();
  if (shareErr) { alert('显存份额：' + shareErr); return; }
  const knobs = {};
  (p.knobs || []).forEach(k => {
    const saved = knobsOf(p.id);
    knobs[k.key] = (k.key in saved) ? saved[k.key] : k.value;
  });
  try {
    const r = await api('/api/presets', {
      method: 'POST',
      body: JSON.stringify({
        action: 'save', name, profile_id: p.id,
        gpus: gpusOf(p.id), port: portOf(p.id),
        knobs, gpu_mode: gpuModeOf(p.id), gpu_share: gpuShareOf(p.id),
      }),
    });
    APP.presets = r.presets || [];
    $('#presetName').value = '';
    renderPresets();
  } catch (e) { alert('保存失败：' + e.message); }
}

/* ---------------- start / stop ---------------- */
async function startModel() {
  const p = currentProfile();
  if (!p) return;
  const shareErr = validateShare();
  if (shareErr) { alert('显存份额：' + shareErr); return; }
  const knobs = {};
  (p.knobs || []).forEach(k => {
    const saved = knobsOf(p.id);
    knobs[k.key] = (k.key in saved) ? saved[k.key] : k.value;
  });
  const payload = {
    profile_id: p.id,
    gpus: gpusOf(p.id),
    port: portOf(p.id),
    knobs,
    gpu_mode: gpuModeOf(p.id),
    gpu_share: gpuShareOf(p.id),
  };
  try {
    await api('/api/start', { method: 'POST', body: JSON.stringify(payload) });
    logOffset = 0;
    $('#logBox').textContent = '';
    switchPage('log');
    refreshSoon();
  } catch (e) {
    alert('启动失败：' + e.message);
  }
}

async function stopModel() {
  try {
    await api('/api/stop', { method: 'POST', body: '{}' });
    refreshSoon();
  } catch (e) { alert('停止失败：' + e.message); }
}

function refreshSoon() { setTimeout(() => refreshState(false).catch(() => {}), 300); }

/* ---------------- log ---------------- */
async function pollLog() {
  if (!$('#page-log').classList.contains('active') && !$('#page-basalt').classList.contains('active')) return;
  try {
    const r = await api('/api/log?offset=' + logOffset);
    if (r.text) {
      const box = $('#logBox');
      box.textContent += r.text;
      if ($('#autoScroll').checked) box.scrollTop = box.scrollHeight;
    }
    logOffset = r.offset;
  } catch (e) {}
}

/* ---------------- basalt iframe ---------------- */
function onReady(port) {
  framePort = port;
  const url = 'http://127.0.0.1:' + port + '/';
  $('#frameUrl').value = url;
  const f = $('#basaltFrame');
  f.src = url;
  f.classList.add('on');
  $('#frameEmpty').classList.add('hide');
}

function onDown() {
  $('#frameUrl').value = '';
  const f = $('#basaltFrame');
  f.classList.remove('on');
  f.src = 'about:blank';
  $('#frameEmpty').classList.remove('hide');
  framePort = null;
}

/* ---------------- ui wiring ---------------- */
function switchPage(name) {
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.page === name));
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + name));
  if (name === 'log') pollLog();
  if (name === 'basalt' && framePort) {
    $('#basaltFrame').src = 'http://127.0.0.1:' + framePort + '/';
  }
}

function bindUI() {
  document.querySelectorAll('.nav-btn').forEach(b => b.onclick = () => switchPage(b.dataset.page));
  $('#btnStart').onclick = startModel;
  $('#btnStop').onclick = stopModel;
  $('#btnTheme').onclick = toggleTheme;
  $('#btnClearLog').onclick = async () => {
    await api('/api/clear-log', { method: 'POST', body: '{}' });
    $('#logBox').textContent = ''; logOffset = 0;
  };
  $('#btnOpenLogDir').onclick = async () => {
    try { await api('/api/open-log', { method: 'POST', body: '{}' }); } catch (e) { alert(e.message); }
  };
  $('#btnReloadFrame').onclick = () => {
    if (!framePort) return;
    const f = $('#basaltFrame');
    f.src = 'http://127.0.0.1:' + framePort + '/?t=' + Date.now();
  };
  $('#btnOpenFrame').onclick = () => {
    if (framePort) window.open('http://127.0.0.1:' + framePort + '/', '_blank');
  };
  $('#btnSavePreset').onclick = savePreset;
}

boot();