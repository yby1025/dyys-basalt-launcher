// 模型页内联「添加模型」：选目录 -> 扫描 *.basalt -> 选中候选 -> 一键写档案。
// 「获取模型」：列出引擎支持的全部模型（docs/models/models.json），逐个 .basalt 可选目录下载。
(function () {
  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }

  ready(function () {
    const page = document.getElementById('page-model');
    const grid = document.getElementById('modelGrid');
    if (!page || !grid || document.getElementById('amPanel')) return;

    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.id = 'amPanel';
    panel.innerHTML = `
      <div class="panel-title">添加模型</div>
      <div class="am-row">
        <input id="amDir" type="text" readonly placeholder="点“选择目录…”挑模型根目录，例如 D:\AI\Models">
        <button class="ghost" id="amPick">选择目录…</button>
        <button class="ghost" id="amScan">扫描</button>
        <button class="ghost" id="amGet">获取模型</button>
        <button class="ghost" id="amCancel" style="display:none">取消</button>
      </div>
      <div class="am-msg" id="amMsg"></div>
      <div class="am-cat" id="amCat"></div>
      <div class="am-cands" id="amCands"></div>
      <div class="am-form" id="amForm">
        <div class="am-out" id="amPickInfo"></div>
        <div class="am-actions">
          <button class="primary" id="amMake">添加这个模型</button>
          <span class="am-out" id="amMakeMsg"></span>
        </div>
      </div>`;
    page.insertBefore(panel, grid);

    const $ = (id) => panel.querySelector('#' + id);
    let cand = null, job = null;

    // ---- 获取模型（目录 + 下载）状态 ----
    const cat = { open: false, loaded: false, jobId: null, items: [], dlDir: '', dl: null };
    const timers = { cat: null, dl: null };

    function setMsg(text, cls) {
      const m = $('amMsg');
      m.className = 'am-msg' + (cls ? ' ' + cls : '');
      m.textContent = text;
    }

    async function post(url, body) {
      const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                   body: JSON.stringify(body || {}) });
      return r.json();
    }

    const gb = (n) => (n ? (n / 1e9).toFixed(2) + ' GB' : '大小未知');
    const mbps = (n) => (n ? (n / 1048576).toFixed(1) + ' MB/s' : '');
    const ctx = (n) => (n ? Math.round(n / 1024) + 'K' : '');

    async function pick() {
      setMsg('等你选目录…（对话框会盖在启动器上面，没看到就点一下任务栏）');
      try {
        const j = await post('/api/setup/pick-dir', { initial: $('amDir').value });
        if (!j.ok) return setMsg(j.error || '打开对话框失败', 'warn');
        if (!j.path) return setMsg('取消了。');
        $('amDir').value = j.path;
        $('amCands').innerHTML = '';
        $('amForm').classList.remove('on');
        cand = null;
        setMsg('已选：' + j.path + '，点“扫描”看看里面有什么。');
      } catch (e) {
        setMsg('选目录失败：' + e, 'warn');
      }
    }

    function renderCands(list, note) {
      const box = $('amCands');
      box.innerHTML = '';
      if (!list.length) {
        setMsg(note === 'truncated'
          ? '扫到时间上限还没找到候选（目录太大），把模型放到更浅一层再扫。'
          : '这个目录下没找到 *.basalt 模型文件。换个目录，或先从 Hugging Face 下载 .basalt 包再扫。', 'warn');
        return;
      }
      setMsg('找到 ' + list.length + ' 个候选' +
             (note === 'truncated' ? '（扫到时间上限就停了，可能不全）' : '') + '，点一个加到下面。');
      list.forEach(c => {
        const el = document.createElement('div');
        el.className = 'am-cand';
        el.innerHTML = '<div><b>' + esc(c.name) + '</b><br><small>' + esc(c.path) + '</small></div>' +
                       '<div style="text-align:right"><b>' + esc(c.size_gb) +
                       ' GB</b><br><small>.basalt 单文件</small></div>';
        el.onclick = () => {
          box.querySelectorAll('.am-cand').forEach(x => x.classList.remove('sel'));
          el.classList.add('sel');
          cand = c;
          $('amPickInfo').textContent = '已选 ' + c.name + '（' + c.size_gb +
                                        ' GB）· 直接点「添加这个模型」就行，端口和参数都用默认，之后可在参数页调。';
          $('amForm').classList.add('on');
          $('amMakeMsg').textContent = '';
        };
        box.appendChild(el);
      });
    }

    async function scan() {
      const root = $('amDir').value.trim();
      const btn = $('amScan'), cancel = $('amCancel');
      if (!root) return setMsg('先点“选择目录…”挑一个目录。', 'warn');
      $('amCands').innerHTML = '';
      btn.disabled = true; btn.textContent = '扫描中';
      cancel.style.display = '';
      setMsg('扫描中…');
      const t0 = Date.now();
      try {
        const j = await post('/api/setup/scan', { models_dir: root });
        if (!j.job) return setMsg(j.error || '扫描没起来', 'warn');
        job = j.job;
        for (;;) {
          await new Promise(r => setTimeout(r, 400));
          let s;
          try {
            s = await (await fetch('/api/setup/scan?id=' + encodeURIComponent(job))).json();
          } catch (e) {
            return setMsg('读扫描进度失败：' + e, 'warn');
          }
          if (s.state === 'running') {
            setMsg('扫描中… 已看 ' + s.visited + ' 个目录，发现 ' + s.found + ' 个候选 · ' +
                   ((Date.now() - t0) / 1000).toFixed(0) + 's' + (s.at ? '\n' + s.at : ''));
            continue;
          }
          if (s.state !== 'done') return setMsg('扫描任务丢了（启动器重启过？）再点一次扫描。', 'warn');
          if (s.error) return setMsg(s.error, 'warn');
          renderCands(s.candidates || [], s.note);
          return;
        }
      } catch (e) {
        setMsg('扫描出错：' + e, 'warn');
      } finally {
        job = null;
        btn.disabled = false; btn.textContent = '扫描';
        cancel.style.display = 'none';
      }
    }

    async function cancelScan() {
      if (!job) return;
      try { await post('/api/setup/scan/cancel', { job: job }); } catch (e) {}
      setMsg('已取消，正在收尾…');
    }

    async function make() {
      if (!cand) return;
      const btn = $('amMake');
      btn.disabled = true;
      $('amMakeMsg').textContent = '写档案中…';
      try {
        const j = await post('/api/setup/profile', {
          path: cand.path,
          name: cand.name,
          port: 8080,
          gpus: [0],
        });
        if (!j.ok) { $('amMakeMsg').innerHTML = '<span class="warn">' + esc(j.error || '失败') + '</span>'; btn.disabled = false; return; }
        $('amMakeMsg').innerHTML = '<span class="ok">已添加 ' + esc(j.profile) + '，正在刷新…</span>';
        setTimeout(() => location.reload(), 800);
      } catch (e) {
        $('amMakeMsg').innerHTML = '<span class="warn">出错：' + esc(e) + '</span>';
        btn.disabled = false;
      }
    }

    // =============================================================== 获取模型
    function renderCat() {
      const box = $('amCat');
      if (!cat.open) { box.classList.remove('on'); box.innerHTML = ''; return; }
      box.classList.add('on');

      const head = document.createElement('div');
      head.className = 'am-cat-head';
      head.innerHTML = '<b>引擎支持的模型</b><span>' +
        (cat.loaded ? cat.items.length + ' 个' : '取目录中…') + '</span>' +
        '<span class="am-tag">保存到：' + esc(cat.dlDir || '（下载时选目录）') + '</span>' +
        '<button class="ghost" id="amDlDir" style="margin-left:auto">换保存目录</button>' +
        '<button class="ghost" id="amCatRefresh">刷新</button>';
      box.innerHTML = '';
      box.appendChild(head);
      head.querySelector('#amCatRefresh').onclick = () => loadCatalog(true);
      head.querySelector('#amDlDir').onclick = async () => {
        const p = await pickSaveDir('选择 .basalt 的默认保存目录');
        if (p) { cat.dlDir = p; renderCat(); }
      };

      if (!cat.items.length && !cat.loaded) {
        const wait = document.createElement('div');
        wait.className = 'am-msg';
        wait.textContent = '正在向 Hugging Face 取各模型的打包文件列表…';
        box.appendChild(wait);
        return;
      }

      cat.items.forEach((m, i) => {
        const row = document.createElement('div');
        row.className = 'am-mrow';

        const tags = [];
        if (m.type) tags.push('<span class="am-tag q">' + esc(m.type) + '</span>');
        if (m.max_context) tags.push('<span class="am-tag">' + ctx(m.max_context) + ' 上下文</span>');
        if (m.max_gpus) tags.push('<span class="am-tag">' + m.max_gpus + ' 卡</span>');
        (m.input || []).forEach(x => {
          if (x !== 'text') tags.push('<span class="am-tag">' + esc(x === 'image' ? '视觉' : x === 'video' ? '视频' : x) + '</span>');
        });
        if (m.experts_in_ram) tags.push('<span class="am-tag">专家进内存</span>');

        const head2 = document.createElement('div');
        head2.className = 'am-mhead';
        head2.innerHTML = '<b>' + esc(m.name) + '</b>' + tags.join('') +
          '<span class="am-repo">' + esc(m.repo || '—') + '</span>';
        row.appendChild(head2);

        if (m.error) {
          const e = document.createElement('div');
          e.className = 'am-err';
          e.textContent = m.error;
          row.appendChild(e);
        }

        if ((m.files || []).length) {
          const files = document.createElement('div');
          files.className = 'am-files';
          m.files.forEach((f, j) => {
            const line = document.createElement('div');
            line.className = 'am-file';
            line.dataset.key = i + ':' + j;
            line.innerHTML = '<span class="am-fname">' + esc(f.name) + '</span>' +
              '<small>' + gb(f.size) + '</small>' +
              (f.local ? '<span class="am-local">本机已有</span>' : '') +
              '<button class="ghost am-dl">' + (f.local ? '再下一份' : '下载') + '</button>';
            line.querySelector('.am-dl').onclick = () => startDownload(m, f, line);
            files.appendChild(line);
          });
          row.appendChild(files);
        }
        box.appendChild(row);
      });
    }

    async function loadCatalog(force) {
      if (cat.open && cat.loaded && !force) { renderCat(); return; }
      cat.open = true;
      cat.loaded = false;
      cat.items = [];
      renderCat();
      try {
        const j = await post('/api/catalog', {});
        if (!j.ok || !j.job) { setMsg(j.error || '取模型目录失败', 'warn'); cat.loaded = true; renderCat(); return; }
        cat.jobId = j.job;
        clearInterval(timers.cat);
        timers.cat = setInterval(async () => {
          let s;
          try { s = await (await fetch('/api/catalog?id=' + encodeURIComponent(cat.jobId))).json(); }
          catch (e) { return; }
          cat.items = s.items || [];
          if (s.state !== 'running') {
            clearInterval(timers.cat);
            cat.loaded = true;
            if (s.error) setMsg('取目录出错：' + s.error, 'warn');
          }
          renderCat();
        }, 800);
      } catch (e) {
        cat.loaded = true;
        setMsg('取模型目录失败：' + e, 'warn');
        renderCat();
      }
    }

    async function pickSaveDir(desc) {
      setMsg('选保存目录…（对话框可能盖在启动器上面，没看到就点一下任务栏）');
      try {
        const j = await post('/api/setup/pick-dir', { initial: cat.dlDir || '', desc: desc });
        if (!j.ok) { setMsg(j.error || '打开对话框失败', 'warn'); return ''; }
        if (!j.path) { setMsg('取消了。'); return ''; }
        cat.dlDir = j.path;
        return j.path;
      } catch (e) {
        setMsg('选目录失败：' + e, 'warn');
        return '';
      }
    }

    function paintProgress(line, s) {
      const btn = line.querySelector('.am-dl');
      if (btn) btn.remove();
      let bar = line.querySelector('.am-prog');
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'am-prog';
        bar.innerHTML = '<div class="am-bar"></div>';
        line.appendChild(bar);
      }
      const info = line.querySelector('.am-dose');
      const txt = s.state === 'running'
        ? (s.pct === null ? gb(s.got) : s.pct + '%') + ' · ' + gb(s.got) + (s.total ? ' / ' + gb(s.total) : '') +
          (s.speed ? ' · ' + mbps(s.speed) : '')
        : (s.state === 'done' ? '完成' : s.state === 'cancelled' ? '已取消' : '失败');
      if (!info) {
        const span = document.createElement('small');
        span.className = 'am-dose';
        span.textContent = txt;
        line.appendChild(span);
      } else {
        info.textContent = txt;
      }
      bar.querySelector('.am-bar').style.width = (s.pct === null ? 0 : Math.min(100, s.pct)) + '%';
      if (s.state === 'running' && !line.querySelector('.am-stop')) {
        const stop = document.createElement('button');
        stop.className = 'ghost am-stop';
        stop.textContent = '取消';
        stop.title = '停止这次下载；已经下好的部分会留着，下次点下载接着下';
        stop.onclick = async () => {
          if (!cat.dl) return;
          stop.disabled = true;
          stop.textContent = '取消中…';
          setMsg('取消中…');
          try {
            await post('/api/dl/cancel', { job: cat.dl.id });
          } catch (e) {
            stop.disabled = false;
            stop.textContent = '取消';
            setMsg('取消失败：' + e, 'warn');
          }
        };
        line.appendChild(stop);
      }
    }

    async function startDownload(m, f, line) {
      if (cat.dl && cat.dl.running) return setMsg('先等手上这个下完（或点它的「取消」）再开下一个。', 'warn');
      const dir = await pickSaveDir('选择「' + f.name + '」保存到哪个目录');
      if (!dir) return;
      setMsg('开始下载 ' + f.name + ' → ' + dir + '（大文件很慢，随时可以点「取消」，已下的部分会留着，下次接着下）');
      let j;
      try {
        j = await post('/api/dl', { repo: m.repo, file: f.name, size: f.size, dir: dir });
      } catch (e) {
        return setMsg('下载没起来：' + e, 'warn');
      }
      if (!j.ok) return setMsg(j.error || '下载没起来', 'warn');
      if (!j.job) {
        paintProgress(line, { state: 'done', pct: 100, got: f.size, total: f.size, speed: 0 });
        setMsg(j.note || '文件已经在目录里了。', 'ok');
        return;
      }
      cat.dl = { id: j.job, running: true };
      paintProgress(line, { state: 'running', pct: 0, got: 0, total: f.size, speed: 0 });
      clearInterval(timers.dl);
      timers.dl = setInterval(async () => {
        let s;
        try { s = await (await fetch('/api/dl?id=' + encodeURIComponent(cat.dl.id))).json(); }
        catch (e) { return; }
        paintProgress(line, s);
        if (s.state === 'running') return;
        clearInterval(timers.dl);
        cat.dl.running = false;
        const stop = line.querySelector('.am-stop');
        if (stop) stop.remove();
        if (s.state === 'done') {
          $('amDir').value = s.dir;
          setMsg('已保存到 ' + s.target + '。要现在用起来，点「扫描」或「选择目录…」再切到这个目录。', 'ok');
          f.local = true;
        } else if (s.state === 'cancelled') {
          setMsg((s.note || '已取消。') + '（再点这个文件的「下载」会接着下）', 'warn');
        } else {
          setMsg('下载失败：' + (s.error || '未知原因') + '（再点一次下载会续传）', 'warn');
        }
        renderCat();
      }, 800);
    }

    $('amPick').onclick = pick;
    $('amScan').onclick = scan;
    $('amCancel').onclick = cancelScan;
    $('amMake').onclick = make;
    $('amGet').onclick = () => {
      if (cat.open) {                       // 再点一次收起
        cat.open = false;
        clearInterval(timers.cat);
        renderCat();
        return;
      }
      loadCatalog(false);
    };

    // 上次的保存目录（config.json 里的 dl_dir）
    fetch('/api/state').then(r => r.json()).then(s => {
      if (s && s.dl_dir) cat.dlDir = s.dl_dir;
    }).catch(() => {});
  });
})();