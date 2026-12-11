# -*- coding: utf-8 -*-
"""Basalt 引擎更新：读 GitHub Release，比版本，一键下载解压 + 迁移启动器与 venv。

Basalt 本身没有更新器（basalt.exe 只有 serve/generate/--version），所以这里只做
"搬包"：下载官方预编译 zip → 解到同级目录 → 把 launcher/ 与 .venv 迁过去 →
改桌面快捷方式。旧包原样保留，随时可回滚。
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile

NO_WINDOW = 0x08000000
API = "https://api.github.com/repos/jesdga95/basalt/releases/latest"
UA = {"User-Agent": "DYYS-Basalt-Launcher", "Accept": "application/vnd.github+json"}

# 与启动器共享的运行期对象由调用方注入
CTX = {}          # base / pkg / log / is_busy
UPD = {"state": "idle", "percent": 0, "message": "", "lines": [], "result": None}
CHK = {"state": "idle", "error": "", "started": 0.0, "latest": None}
LOCK = threading.Lock()


def log(msg):
    CTX["log"](msg)


def _say(msg):
    UPD["message"] = msg
    UPD["lines"] = (UPD["lines"] + [msg])[-60:]


def _ver(text):
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def current_version(pkg):
    """先看目录名（basalt-v0.7.1-windows-x64），退回去问引擎自己。"""
    m = re.search(r"basalt-v(\d+\.\d+(?:\.\d+)?)", os.path.basename(pkg), re.I)
    if m:
        return m.group(1)
    exe = os.path.join(pkg, "bin", "basalt.exe")
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20,
                             creationflags=NO_WINDOW).stdout.strip()
        return out.split()[-1].lstrip("v") if out else ""
    except Exception:
        return ""


def _get_json(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def check(pkg):
    """读一次 GitHub Release。返回 dict；失败抛异常（带中文原因）。"""
    cur = current_version(pkg)
    try:
        rel = _get_json(API)
    except urllib.error.HTTPError as exc:
        raise RuntimeError("GitHub 返回 HTTP %s（超时、限流或代理没配好）" % exc.code)
    except Exception as exc:
        raise RuntimeError("连不上 api.github.com（%s）：检查网络或代理后重试" % type(exc).__name__)

    tag = (rel.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    asset = None
    for a in rel.get("assets") or []:
        name = (a.get("name") or "").lower()
        if "windows" in name and "x64" in name and name.endswith(".zip"):
            asset = a
            break
    if not asset:
        raise RuntimeError("这个 Release 里没有 windows-x64 的 zip 包（tag=%s）" % (tag or "?"))
    cv, lv = _ver(cur), _ver(latest)
    newer = bool(cv and lv and lv > cv)
    return {
        "current": cur,
        "latest": latest,
        "newer": newer,
        "published": (rel.get("published_at") or "")[:10],
        "tag": tag,
        "asset": asset.get("name"),
        "url": asset.get("browser_download_url"),
        "size": asset.get("size") or 0,
        "notes": (rel.get("body") or "")[:1200],
        "html": rel.get("html_url") or "",
    }


def check_async(pkg):
    with LOCK:
        if CHK["state"] == "running":
            return False
        CHK.update({"state": "running", "error": "", "started": time.time()})
    threading.Thread(target=_check_job, args=(pkg,), daemon=True).start()
    return True


def _check_job(pkg):
    try:
        rep = check(pkg)
        with LOCK:
            CHK["latest"] = rep
            CHK.update({"state": "done", "error": ""})
        log("update check: current=%s latest=%s newer=%s"
            % (rep["current"], rep["latest"], rep["newer"]))
    except Exception as exc:
        with LOCK:
            CHK.update({"state": "error", "error": str(exc)})
        log("update check failed: %r" % (exc,))


def _download(url, dest, mirror=""):
    full = (mirror.rstrip("/") + "/" + url) if mirror else url
    if mirror:
        _say("走镜像下载：%s" % full)
    req = urllib.request.Request(full, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        last = 0.0
        with open(dest, "wb") as f:
            while True:
                buf = r.read(1024 * 512)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                if total:
                    pct = int(done * 100 / total)
                    if pct != UPD["percent"]:
                        UPD["percent"] = pct
                    if time.time() - last > 3:
                        last = time.time()
                        _say("下载中 %d%%（%d / %d MB）" % (pct, done // 1000000, total // 1000000))
                else:
                    if time.time() - last > 3:
                        last = time.time()
                        _say("下载中已收 %d MB" % (done // 1000000,))
    if total and done < total:
        raise RuntimeError("下载不完整（%d / %d 字节）" % (done, total))
    return dest


def _extract(zip_path, parent):
    """解压到 parent；返回 zip 里的顶层目录（新包根）。"""
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        tops = {n.split("/")[0] for n in names if n.strip()}
        tops = {t for t in tops if t and not t.startswith("__MACOSX")}
        z.extractall(parent)
    if len(tops) == 1:
        return os.path.join(parent, tops.pop())
    # 没有统一顶层目录：退回去按 tag 找
    for name in sorted(os.listdir(parent)):
        p = os.path.join(parent, name)
        if os.path.isdir(p) and re.match(r"basalt-v[\d.]+", name, re.I):
            if os.path.isfile(os.path.join(p, "bin", "basalt.exe")):
                return p
    raise RuntimeError("解压后没找到包根目录（bin\\basalt.exe）")


SKIP = {"webview", "temp"}          # WebView2 用户数据、临时目录：不迁


def _copy_launcher(old_base, new_base):
    """launcher/ 整体搬到新包：档案、预设、config.json、runtime/ui.json 全带上。"""
    os.makedirs(new_base, exist_ok=True)
    for name in os.listdir(old_base):
        src = os.path.join(old_base, name)
        dst = os.path.join(new_base, name)
        if name == "runtime":
            os.makedirs(dst, exist_ok=True)
            for sub in os.listdir(src):
                if sub in ("current.log", "launcher.log") or sub.endswith(".log"):
                    continue
                s, d = os.path.join(src, sub), os.path.join(dst, sub)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)
            continue
        if name == "data":
            os.makedirs(dst, exist_ok=True)
            for sub in os.listdir(src):
                if sub in SKIP:
                    continue
                s, d = os.path.join(src, sub), os.path.join(dst, sub)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)
            continue
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)


def _pyw(pkg):
    p = os.path.join(pkg, "runtime", "python", "pythonw.exe")
    return p if os.path.isfile(p) else os.path.join(pkg, ".venv", "Scripts", "pythonw.exe")


def _py(pkg):
    p = os.path.join(pkg, "runtime", "python", "python.exe")
    return p if os.path.isfile(p) else os.path.join(pkg, ".venv", "Scripts", "python.exe")


IMPORTS = "import numpy, jinja2, markupsafe, yaml, tqdm, PIL, pypdf, psutil, regex"


def _venv_ok(pkg):
    try:
        r = subprocess.run([_py(pkg), "-c", IMPORTS], capture_output=True, text=True,
                           timeout=120, creationflags=NO_WINDOW)
        return r.returncode == 0, (r.stderr or "").strip()
    except Exception as exc:
        return False, str(exc)


def _base_python(old_pkg):
    """旧 venv 的基底解释器（pyvenv.cfg 的 home）；没了就找本机 Python。"""
    try:
        with open(os.path.join(old_pkg, ".venv", "pyvenv.cfg"), encoding="utf-8") as f:
            for line in f:
                if line.lower().startswith("home"):
                    home = line.split("=", 1)[1].strip()
                    p = os.path.join(home, "python.exe")
                    if os.path.isfile(p):
                        return p
    except Exception:
        pass
    for cand in (shutil.which("python"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""),
                              "Programs", "Python", "Python313", "python.exe"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""),
                              "Programs", "Python", "Python312", "python.exe")):
        if cand and os.path.isfile(cand):
            return cand
    return None


def _migrate_python(old_pkg, new_pkg):
    """便携版：整个 runtime\\ 搬过去（内置解释器 + 依赖）；开发包：迁 .venv 或按需重建。"""
    old_rt = os.path.join(old_pkg, "runtime")
    new_rt = os.path.join(new_pkg, "runtime")
    if os.path.isdir(old_rt):
        _say("拷贝内置 Python（runtime\\，约 200 MB）…")
        shutil.copytree(old_rt, new_rt, dirs_exist_ok=True)
        ok, err = _venv_ok(new_pkg)
        if not ok:
            raise RuntimeError("内置 Python 自检没过：%s" % (err[:200] or "导入失败"))
        _say("内置 Python 自检通过")
        return "拷贝内置 Python（runtime\\python）"

    old_venv = os.path.join(old_pkg, ".venv")
    new_venv = os.path.join(new_pkg, ".venv")
    if os.path.isdir(new_venv):
        ok, err = _venv_ok(new_pkg)
        if ok:
            _say("新包自带可用的 .venv，跳过迁移")
            return "沿用新包 .venv"
        shutil.rmtree(new_venv, ignore_errors=True)
    if os.path.isdir(old_venv):
        _say("拷贝 .venv（约 0.7 GB，同盘复制）…")
        shutil.copytree(old_venv, new_venv)
        ok, err = _venv_ok(new_pkg)
        if ok:
            _say(".venv 拷贝完成，依赖自检通过")
            return "拷贝旧 .venv（依赖版本照旧）"
        _say("拷贝的 .venv 不可用（%s），改为重建" % (err[:160] or "导入失败"))

    base = _base_python(old_pkg)
    if not base:
        raise RuntimeError("找不到可用于建 venv 的 Python（旧 venv 的基底解释器也没了）")
    _say("用 %s 建新 venv…" % base)
    shutil.rmtree(new_venv, ignore_errors=True)
    r = subprocess.run([base, "-m", "venv", new_venv], capture_output=True, text=True,
                       timeout=600, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("建 venv 失败：%s" % (r.stderr or "")[-300:])
    req = os.path.join(new_pkg, "requirements.txt")
    steps = [[_py(new_pkg), "-m", "pip", "install", "--disable-pip-version-check", "-r", req],
             [_py(new_pkg), "-m", "pip", "install", "--disable-pip-version-check", "pywebview"]]
    for cmd in steps:
        _say("pip install %s" % " ".join(cmd[3:]))
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace", creationflags=NO_WINDOW)
        tail = []
        for line in p.stdout:
            line = line.rstrip()
            if line:
                tail = (tail + [line])[-3:]
        p.wait()
        if p.returncode != 0:
            raise RuntimeError("pip 失败：%s" % " / ".join(tail))
    ok, err = _venv_ok(new_pkg)
    if not ok:
        raise RuntimeError("新 venv 依赖自检没过：%s" % (err[:200] or "导入失败"))
    return "按 requirements.txt 重建 venv"


def _ensure_runtime_dlls(old_pkg, new_pkg):
    """0.7.2 起官方包不再自带 CUDA 运行库（cudart/cuBLAS）；旧包装好的直接补进新包 bin。"""
    old_bin = os.path.join(old_pkg, "bin")
    new_bin = os.path.join(new_pkg, "bin")
    if not os.path.isdir(old_bin) or not os.path.isdir(new_bin):
        return []
    have = {n.lower() for n in os.listdir(new_bin)}
    copied = []
    for name in os.listdir(old_bin):
        if not name.lower().endswith(".dll") or name.lower() in have:
            continue
        try:
            shutil.copy2(os.path.join(old_bin, name), os.path.join(new_bin, name))
            copied.append(name)
        except OSError as exc:
            log("copy dll %s failed: %r" % (name, exc))
    if copied:
        _say("补入 %d 个 CUDA 运行库（官方包 0.7.2 起不再自带）：%s"
             % (len(copied), "、".join(copied[:4]) + ("…" if len(copied) > 4 else "")))
    return copied


def _engine_check(pkg):
    """真跑一次 --version：缺 DLL 会返回 0xC0000135，靠它尽早发现问题。"""
    exe = os.path.join(pkg, "bin", "basalt.exe")
    if not os.path.isfile(exe):
        return False, "bin\\basalt.exe 不存在"
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60,
                           creationflags=NO_WINDOW)
    except Exception as exc:
        return False, "%s" % exc
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode == 0:
        return True, out or "无输出"
    code = r.returncode & 0xFFFFFFFF
    if code == 0xC0000135:
        return False, "缺依赖 DLL（0xC0000135）：新包不自带 CUDA 运行库，旧包 bin 里也没有"
    return False, "退出码 0x%08X %s" % (code, out[:160])


def _repoint_shortcut(old_pkg, new_pkg):
    """桌面/包内 .lnk 还指着旧包就改指新包（文件不动，只改目标）。"""
    desk = os.path.join(os.path.expanduser("~"), "Desktop")
    cands = [os.path.join(desk, "DYYS Basalt.lnk")]
    for extra in (os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
                  os.path.join(os.path.expanduser("~"), "桌面")):
        cands.append(os.path.join(extra, "DYYS Basalt.lnk"))
    done = []
    try:
        import base64
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            return done
        old_leaf = os.path.basename(old_pkg).replace("'", "''")
        new_pyw = _pyw(new_pkg)          # runtime\python 优先，便携包没有 .venv（写死 .venv 更新后快捷方式必坏）
        new_wd = os.path.join(new_pkg, "launcher")
        new_ico = os.path.join(new_wd, "icon.ico")
        for lnk in cands:
            if not os.path.isfile(lnk):
                continue
            script = (
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
                "if (($s.TargetPath + $s.Arguments + $s.WorkingDirectory) -like '*%s*') {"
                "$s.TargetPath='%s';$s.Arguments='launcher.py';$s.WorkingDirectory='%s';"
                "$s.IconLocation='%s,0';$s.Save();'changed'} else {'skip'}"
                % (lnk, old_leaf, new_pyw, new_wd, new_ico)
            )
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-EncodedCommand",
                                base64.b64encode(script.encode("utf-16-le")).decode()],
                               capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
            if "changed" in (r.stdout or ""):
                done.append(lnk)
    except Exception as exc:
        log("shortcut repoint failed: %r" % (exc,))
    return done


def _flow(pkg, base, mirror, keep_launcher_dir):
    staging = os.path.join(os.path.dirname(pkg), ".upd")
    os.makedirs(staging, exist_ok=True)
    with LOCK:
        UPD.update({"state": "running", "percent": 0, "message": "读取更新源…",
                    "lines": [], "result": None})
    rows = []
    try:
        _say("读取 GitHub Release…")
        rep = check(pkg)
        with LOCK:
            CHK["latest"] = rep
            CHK.update({"state": "done", "error": ""})
        if not rep["newer"]:
            _say("已是最新（%s）" % rep["current"])
            UPD.update({"state": "done", "message": "已是最新", "percent": 100,
                        "result": {"ok": True, "rows": ["当前 %s，最新 %s，无需更新"
                                                        % (rep["current"], rep["latest"])]}})
            return

        _say("发现新版 %s（当前 %s），开始下载 %s" % (rep["latest"], rep["current"], rep["asset"]))
        parent = os.path.dirname(pkg)
        free = shutil.disk_usage(parent).free
        need = rep["size"] * 2 + 3 * 1024 ** 3
        if free < need:
            raise RuntimeError("磁盘空间不够：约需 %.1f GB，%s 只剩 %.1f GB"
                               % (need / 1e9, os.path.splitdrive(parent)[0], free / 1e9))
        zip_path = os.path.join(staging, rep["asset"])
        if os.path.isfile(zip_path) and os.path.getsize(zip_path) == rep["size"]:
            _say("已有同名安装包，跳过下载")
        else:
            _download(rep["url"], zip_path, mirror)
        _say("下载完成（%d MB），解压中…" % (os.path.getsize(zip_path) // 1000000))

        new_pkg = _extract(zip_path, parent)
        if os.path.normcase(os.path.abspath(new_pkg)) == os.path.normcase(os.path.abspath(pkg)):
            raise RuntimeError("解压目标就是当前包（不会覆盖自己），请手动确认")
        nv = current_version(new_pkg)
        rows.append("引擎：%s → %s（%s）" % (rep["current"], nv or rep["latest"], new_pkg))
        _say("新包就位：%s" % new_pkg)

        new_launcher = os.path.join(new_pkg, "launcher")
        _say("迁移启动器（档案/预设/配置/主题）…")
        _copy_launcher(base, new_launcher)
        rows.append("启动器：launcher/ 已迁到新包（档案、预设、config.json 全带上）")

        _say("处理 Python 环境…")
        rows.append("Python：%s" % _migrate_python(pkg, new_pkg))

        _say("补齐运行库并试启动引擎…")
        dlls = _ensure_runtime_dlls(pkg, new_pkg)
        if dlls:
            rows.append("运行库：从旧包补入 %d 个 DLL（%s）" % (len(dlls), "、".join(dlls[:3]) + "…"))
        ok, info = _engine_check(new_pkg)
        if not ok:
            raise RuntimeError("新包引擎起不来：%s（已停在 %s，旧包仍可用）" % (info, new_pkg))
        rows.append("引擎试启动：%s" % info)

        done = _repoint_shortcut(pkg, new_pkg)
        if done:
            rows.append("快捷方式：已指向新包（%s）" % os.path.basename(done[0]))
        else:
            rows.append("快捷方式：没找到桌面 DYYS Basalt.lnk，手动指向新包 launcher\\启动.bat")

        rows.append("旧包保留在原处，可随时回滚")
        _say("全部完成")
        UPD.update({"state": "done", "percent": 100, "message": "更新完成",
                    "result": {"ok": True, "rows": rows, "new_pkg": new_pkg,
                               "new_launcher": new_launcher}})
        log("update finished: %s" % " / ".join(rows))
    except Exception as exc:
        UPD.update({"state": "failed", "message": "更新失败：%s" % exc,
                    "result": {"ok": False, "rows": rows + [str(exc)]}})
        log("update failed: %r" % (exc,))


def run_async(pkg, base, mirror=""):
    with LOCK:
        if UPD["state"] == "running":
            return False, "已经在更新了"
        if CTX.get("is_busy") and CTX["is_busy"]():
            return False, "模型正在运行，先停止再更新引擎"
    threading.Thread(target=_flow, args=(pkg, base, mirror, True), daemon=True).start()
    return True, ""


def status(pkg):
    with LOCK:
        snap = dict(UPD)
        snap["check"] = dict(CHK)
        snap["check"]["elapsed"] = int(time.time() - CHK["started"]) if CHK["started"] else 0
        snap["current"] = current_version(pkg)
        snap["latest"] = CHK.get("latest")
    return snap


def restart_into(new_launcher):
    """用新包的 venv 拉起新启动器，然后让本进程退出。

    旧进程的 9101 端口要等 os._exit 才释放，所以子进程隔两秒再起，并带上
    BASALT_LAUNCHER_RETRY —— 它会等端口空出来再 bind，不会误判成"已有实例"直接退出。
    """
    new_pkg = os.path.dirname(os.path.abspath(new_launcher))
    pyw = _pyw(new_pkg)
    if not os.path.isfile(pyw):
        pyw = _py(new_pkg)
    if not os.path.isfile(pyw):
        return False
    env = dict(os.environ, BASALT_LAUNCHER_RETRY="1")
    subprocess.Popen([pyw, "launcher.py"], cwd=new_launcher, env=env,
                     creationflags=0x00000008, close_fds=True)   # DETACHED：无控制台、不随本进程退出
    return True