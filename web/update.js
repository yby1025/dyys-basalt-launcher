// 引擎更新：读 GitHub Release → 比版本 → 一键下载解压 + 迁移 launcher/.venv。
(function () {
  const $ = (s) => document.querySelector(s);
  let polling = false;
  let autoTried = false;

  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }

  const fmtMB = (n) => (n ? (n / 1048576).toFixed(1) + ' MB' : '—');

  function openModal() {
    $('#updMask').classList.add('show');
    poll(true);
  }
  function closeModal() { $('#updMask').classList.remove('show'); }

  function setMsg(text, muted) {
    const m = $('#updMsg');
    m.className = 'upd-msg' + (muted ? ' muted' : '');
    m.textContent = text;
  }

  function ball(on) { $('#updBall').classList.toggle('on', !!on); }

  async function getJSON(url, opts) {
    const r = await fetch(url, opts);
    let j = null;
    try { j = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error((j && (j.error || j.note)) || ('HTTP ' + r.status));
    return j;
  }

  async function triggerCheck() {
    const mirror = $('#updMirror').value.trim();
    try {
      await getJSON('/api/upd/check', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mirror }),
      });
      setMsg('正在读取更新源…', true);
      $('#updRun').disabled = true;
      $('#updRestart').style.display = 'none';
      poll(true);
    } catch (e) {
      setMsg('检查失败：' + e.message);
    }
  }

  async function startUpdate() {
    const mirror = $('#updMirror').value.trim();
    $('#updRun').disabled = true;
    $('#updRun').textContent = '更新中…';
    setMsg('准备更新…');
    try {
      await getJSON('/api/upd/run', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mirror }),
      });
      poll(true);
    } catch (e) {
      setMsg('无法开始更新：' + e.message);
      $('#updRun').disabled = false;
      $('#updRun').textContent = '立即更新';
    }
  }

  async function restart() {
    setMsg('正在切换到新包…窗口会自己关掉再开起来，稍等一下。');
    try {
      await getJSON('/api/upd/restart', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    } catch (e) {}
    setTimeout(() => {
      // 桌面窗口里本进程会退出，这里只对浏览器模式兜底
      try { location.reload(); } catch (e) {}
    }, 4000);
  }

  async function poll(force) {
    if (polling && !force) return;
    polling = true;
    try {
      for (;;) {
        let s;
        try {
          s = await getJSON('/api/upd/status');
        } catch (e) {
          break;
        }
        const chk = s.check || {};
        const latest = s.latest || (chk.latest || null);

        if (document.activeElement !== $('#updMirror')) $('#updMirror').value = s.mirror || '';
        $('#updAuto').checked = s.auto !== false;

        if (s.state === 'running') {
          $('#updBarWrap').classList.add('on');
          $('#updBar').style.width = (s.percent || 0) + '%';
          $('#updLog').classList.add('on');
          $('#updLog').textContent = (s.lines || []).join('\n');
          $('#updLog').scrollTop = $('#updLog').scrollHeight;
          setMsg(s.message || '更新中…');
          $('#updRun').disabled = true;
          $('#updRun').textContent = '更新中…';
          await new Promise(r => setTimeout(r, 1200));
          continue;
        }

        if (s.state === 'done' && s.result) {
          const res = s.result;
          $('#updBarWrap').classList.add('on');
          $('#updBar').style.width = '100%';
          $('#updLog').classList.add('on');
          $('#updLog').textContent = (s.lines || []).join('\n');
          const rows = $('#updRows');
          rows.innerHTML = (res.rows || []).map(r => '<div>' + esc(r) + '</div>').join('');
          rows.classList.add('on');
          setMsg(res.ok ? '更新完成。点「重启启动器」直接切到新包；旧包没删，随时可回滚。' : '更新失败，旧包没动，可以继续用。');
          $('#updRun').disabled = true;
          $('#updRun').textContent = '立即更新';
          $('#updRestart').style.display = res.ok && res.new_launcher ? '' : 'none';
          break;
        }

        if (s.state === 'failed') {
          $('#updLog').classList.add('on');
          $('#updLog').textContent = (s.lines || []).join('\n');
          setMsg(s.message || '更新失败');
          $('#updRun').disabled = !(latest && latest.newer);
          $('#updRun').textContent = '立即更新';
          break;
        }

        // idle：看检查结果
        const cur = s.current || '';
        $('#updVer').textContent = cur ? '当前 v' + cur : '';
        if (chk.state === 'running') {
          setMsg('正在读取更新源…', true);
          await new Promise(r => setTimeout(r, 900));
          continue;
        }
        if (chk.state === 'error') {
          setMsg('检查失败：' + (chk.error || '未知错误') + '\n可以直接重试，或在下面填一个下载镜像前缀。');
          $('#updRun').disabled = true;
          ball(false);
          break;
        }
        if (latest) {
          $('#updNotes').textContent = latest.notes || '';
          $('#updNotes').classList.toggle('on', !!latest.notes);
          if (latest.newer) {
            ball(true);
            setMsg('发现新版本 v' + latest.latest + '（当前 v' + latest.current + '）\n' +
                   latest.asset + ' · ' + fmtMB(latest.size) + ' · ' + (latest.published || '') +
                   '\n下载后会自动解压到同级目录，并把启动器与 Python 环境迁过去；模型文件不动，不用重下。');
            $('#updRun').disabled = false;
            $('#updRun').textContent = '立即更新到 v' + latest.latest;
          } else {
            ball(false);
            setMsg('已是最新版本 v' + latest.current + '。上游每次发版都有 Windows x64 预编译包，不用自己编译。', true);
            $('#updRun').disabled = true;
            $('#updRun').textContent = '立即更新';
          }
        } else {
          setMsg('还没检查过。点左下「检查更新」读一次 GitHub Release。', true);
          $('#updRun').disabled = true;
        }
        break;
      }
    } finally {
      polling = false;
    }
  }

  ready(function () {
    const btn = $('#btnUpdate');
    if (!btn) return;
    btn.onclick = () => { openModal(); if (!$('#updNotes').textContent) triggerCheck(); };
    $('#updX').onclick = closeModal;
    $('#updMask').addEventListener('mousedown', (ev) => {
      if (ev.target === $('#updMask')) closeModal();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') closeModal();
    });
    $('#updCheck').onclick = triggerCheck;
    $('#updRun').onclick = startUpdate;
    $('#updRestart').onclick = restart;
    $('#updMirror').onchange = () => {
      const mirror = $('#updMirror').value.trim();
      fetch('/api/upd/check', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ mirror }) }).catch(() => {});
    };
    $('#updAuto').onchange = () => {
      fetch('/api/upd/auto', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                               body: JSON.stringify({ on: $('#updAuto').checked }) }).catch(() => {});
    };

    // 启动时静默检查一次：只在有新版本时点亮小红点，不弹窗
    setTimeout(async () => {
      if (autoTried) return;
      autoTried = true;
      try {
        const s = await getJSON('/api/upd/status');
        if (s.auto === false) return;
        if (s.state !== 'idle') { ball(true); return; }
        if (s.latest) { ball(!!s.latest.newer); return; }
        await getJSON('/api/upd/check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        for (let i = 0; i < 40; i++) {
          await new Promise(r => setTimeout(r, 1000));
          const st = await getJSON('/api/upd/status');
          if (st.check && st.check.state === 'done') { ball(!!(st.latest && st.latest.newer)); return; }
          if (st.check && st.check.state === 'error') return;
        }
      } catch (e) {}
    }, 2500);
  });
})();