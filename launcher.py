#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Basalt Launcher - a local control panel for the prebuilt Basalt package.

参照东岳游隼-Strata-快速启动器改写：模型(.basalt 单文件)、显卡(多卡模式)、
参数(写 basalt_config.json)、预设、日志，以及内嵌的 Basalt 网页面板。

Standard library only (desktop window uses pywebview from the package venv).
Serves on http://127.0.0.1:9101.
"""

import atexit
import base64
import json
import updater
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote
import urllib.parse

UI = {}          # 桌面窗口句柄等运行期对象（"选择目录"要拿它弹原生对话框）

BASE = os.path.dirname(os.path.abspath(__file__))          # launcher\
# 解释器收尾阶段 __main__ 的全局会被清掉，派补扫助手要用的路径先抓在模块常量里
_SELF = os.path.abspath(__file__)
_PYEXE = sys.executable
PKG = os.path.dirname(BASE)                                # basalt-vX.Y.Z-windows-x64\
WEB = os.path.join(BASE, "web")
PROFILES = os.path.join(BASE, "profiles")
RUNTIME = os.path.join(BASE, "runtime")
CFG_PATH = os.path.join(BASE, "config.json")
PRESETS = os.path.join(BASE, "presets.json")

TITLE = "东岳游隼-Basalt-快速启动器"
PORT = int(os.environ.get("BASALT_LAUNCHER_PORT", "9101"))
URL = "http://127.0.0.1:%d/" % PORT
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
PID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
WIN_W, WIN_H = 1920, 1680
NO_WINDOW = 0x08000000
RUN_LOG = os.path.join(RUNTIME, "current.log")
LAUNCH_LOG = os.path.join(RUNTIME, "launcher.log")
SRV = None

os.makedirs(RUNTIME, exist_ok=True)

# 写盘全部留在 launcher 目录里（C 盘不落东西），也让快捷方式能直接拉 pythonw，不经过 cmd
DATA = os.path.join(BASE, "data")
for _sub in ("webview", "temp"):
    os.makedirs(os.path.join(DATA, _sub), exist_ok=True)
# 直接赋值而不是 setdefault：系统几乎必然已有 TEMP/TMP，setdefault 等于没设，
# 临时文件还是会落到 C:\Users\...\AppData\Local\Temp。
for _k, _v in (("WEBVIEW2_USER_DATA_FOLDER", os.path.join(DATA, "webview")),
               ("TEMP", os.path.join(DATA, "temp")),
               ("TMP", os.path.join(DATA, "temp"))):
    os.environ[_k] = _v


def _log(msg):
    line = time.strftime("[%H:%M:%S] ") + msg
    with open(LAUNCH_LOG, "a", encoding="utf-8", errors="replace") as f:
        f.write(line + "\n")


log = _log
updater.CTX["base"] = BASE
updater.CTX["pkg"] = PKG
updater.CTX["log"] = log
updater.CTX["is_busy"] = lambda: S.state != "idle"


def load_cfg():
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(cfg):
    try:
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CFG_PATH)      # 原子替换：写一半被杀也留不下半个 config.json
    except OSError as exc:
        log("config.json write failed: %r" % (exc,))


CFG = load_cfg()


def pkg_rel(p):
    """绝对路径 → 相对 launcher 根（同盘符时；整包连同模型目录搬走不失效）。"""
    if not isinstance(p, str) or not p or not os.path.isabs(p):
        return p
    try:
        return os.path.relpath(p, BASE)
    except ValueError:                      # 跨盘符
        return p


def pkg_abs(p):
    """相对路径 → launcher 根；绝对路径失效时按包内锚点试着搬回。"""
    if not isinstance(p, str) or not p:
        return p
    if not os.path.isabs(p):
        return os.path.normpath(os.path.join(BASE, p))
    if os.path.exists(p):
        return p
    low = p.replace("/", "\\").lower()
    for anchor in ("\\bin\\", "\\models\\", "\\serve\\", "\\data\\"):
        pos = low.rfind(anchor)
        if pos >= 0:
            cand = os.path.join(PKG, p[pos + 1:])
            if os.path.exists(cand):
                return cand
    return p


BASALT_EXE = os.path.join(PKG, "bin", "basalt.exe")


def engine_python():
    """跑 serve/ 的解释器：便携版用内置 runtime\\python，开发包退回 .venv。"""
    for rel in (("runtime", "python", "python.exe"), (".venv", "Scripts", "python.exe")):
        p = os.path.join(PKG, *rel)
        if os.path.isfile(p):
            return p
    return None
MODELS = pkg_abs(CFG.get("models_dir") or os.path.join(PKG, "models"))
if not os.path.isdir(MODELS):
    _fallback_models = os.path.join(PKG, "models")
    if os.path.isdir(_fallback_models):
        MODELS = _fallback_models


def gpu_list():
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=index,name,memory.total,memory.used,pcie.link.width.current,pcie.link.gen.max",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
        cards = []
        for line in out.stdout.strip().splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) < 6:
                continue
            cards.append({
                "index": int(p[0]),
                "name": p[1],
                "mem_total": int(float(p[2])),
                "mem_used": int(float(p[3])),
                "link_width": p[4],
                "gen": p[5],
            })
        return cards
    except Exception as exc:
        log("nvidia-smi failed: %r" % (exc,))
        return []


# ---------------------------------------------------------------- 模型家族与参数表
# kv 合法值按官方 docs/configuration/index.md；引擎会拒绝不属于该家族的值。
FAMILIES = {
    "qwen4":     {"match": ("qwen4",), "kv": ["int8", "fp16", "nvfp4", "q4_0", "k8v4", "k8v5"],
                  "kv_default": "int8", "spec": 8, "vision": True, "drafter": True, "ple": True,
                  "kv_resident": True},
    "fn":        {"match": ("flash-next", "flashnext", "-fn-", "fn-nvfp4", "qwen3.8-fn"),
                  "kv": ["fp16", "int8", "nvfp4", "q4_0", "k8v4", "k8v5"],
                  "kv_default": "fp16", "spec": 8, "vision": True, "resident": True, "prefill": True,
                  "kv_resident": True},
    "deepseek":  {"match": ("deepseek",), "kv": ["fp8", "fp16"], "kv_default": "fp8",
                  "spec": 6, "vision": True, "ple": True},
    "qwen38-27b": {"match": ("qwen3.8-27b", "qwen38-27b"), "kv": ["fp16", "int8", "nvfp4", "k8v5"],
                  "kv_default": "fp16", "spec": 16, "vision": True, "kv_resident": True},
    "qwen36":    {"match": ("qwen3.6", "qwen36"), "kv": ["fp16", "int8", "nvfp4", "k8v5"],
                  "kv_default": "fp16", "spec": 8, "vision": True},
    "hy4":       {"match": ("hy4",), "kv": ["fp16", "fp8"], "kv_default": "fp16",
                  "spec": 6, "vision": True, "ple": True},
    "inkling":   {"match": ("inkling",), "kv": ["fp16", "fp8", "int8", "nvfp4"],
                  "kv_default": "fp16", "spec": 8, "vision": True},
    "ernie":     {"match": ("ernie",), "kv": ["fp8", "fp16"], "kv_default": "fp8",
                  "spec": 8, "vision": False},
    "gemma":     {"match": ("gemma",), "kv": ["fp16", "int8", "fp8"], "kv_default": "fp16",
                  "spec": 0, "vision": True},
    "glm":       {"match": ("glm",), "kv": ["fp16", "int8", "fp8"], "kv_default": "fp16",
                  "spec": 0, "vision": False},
    "museglimmer": {"match": ("muse-glimmer", "muse glimmer", "glimmer"),
                  "kv": ["fp16", "int8", "fp8", "nvfp4"], "kv_default": "nvfp4",
                  "spec": 16, "vision": True, "drafter": True, "gpu_mode": "split"},
    "mistral":   {"match": ("mistral",), "kv": ["fp8", "int8"], "kv_default": "fp8",
                  "spec": 4, "vision": True, "vision_choices": ["off", "dynamic"]},
}
GENERIC_FAMILY = {"kv": ["fp16", "int8", "fp8"], "kv_default": "fp16", "spec": 0, "vision": True}


def family_of(name):
    low = name.lower()
    for fid, fam in FAMILIES.items():
        if any(m in low for m in fam["match"]):
            return fid, fam
    return "generic", GENERIC_FAMILY


def knobs_for(fid, fam, ctx, kv):
    """一份档案的可调项：target 指到 basalt_config.json 的 engine/models/server 块。"""
    ks = [
        {"group": "上下文与缓存", "key": "max_context", "label": "上下文长度",
         "flag": "max-context", "target": "engine", "kind": "int", "value": ctx,
         "presets": [32768, 65536, 131072, 262144, 524288, 1048576],
         "hint": "每个槽位都能达到这个长度；KV 缓存随之增长"},
        {"group": "上下文与缓存", "key": "kv", "label": "KV 精度", "flag": "kv",
         "target": "engine", "kind": "choice", "choices": fam["kv"], "value": kv,
         "hint": "只列该模型家族支持的值；int8 约为 fp16 的一半显存"},
        {"group": "上下文与缓存", "key": "conversation_cache_mib", "label": "会话缓存 (MiB)",
         "flag": "conversation-cache-mib", "target": "engine", "kind": "int", "value": 0,
         "hint": "停靠会话的 RAM 预算；0 = 关"},
        {"group": "显存与内存", "key": "vram_reserve_mib", "label": "显存保留 (MiB)",
         "flag": "vram-reserve-mib", "target": "engine", "kind": "int", "value": 1024,
         "hint": "主卡为图、临时缓冲和 head 留出的显存"},
        {"group": "显存与内存", "key": "ram_reserve_mib", "label": "内存保留 (MiB)",
         "flag": "ram-reserve-mib", "target": "engine", "kind": "int", "value": 4096,
         "hint": "给系统其余部分留出的 RAM；0 = 不保留并关闭内存守卫"},
        {"group": "显存与内存", "key": "expert_cache", "label": "专家缓存槽位",
         "flag": "expert-cache", "target": "engine", "kind": "text", "value": "auto",
         "hint": "auto = 权重、会话与保留之后能放多少放多少；填数字则严格照办"},
        {"group": "显存与内存", "key": "peer_reserve_mib", "label": "Peer 卡显存保留 (MiB)",
         "flag": "peer-reserve-mib", "target": "engine", "kind": "int", "value": 600,
         "hint": "仅 peer 多卡时生效；peer 分到专家与 prompt 缓冲后保留的显存，低于 128 无效"},
        {"group": "解码", "key": "spec", "label": "投机验证窗口 (--spec)",
         "flag": "spec", "target": "engine", "kind": "int", "value": fam.get("spec", 0),
         "hint": "草稿模型一次验证的最多 token 数；0 或 1 = 关闭投机解码"},
        {"group": "并发与视觉", "key": "max_running", "label": "并发请求数 (--max-running)",
         "flag": "max-running", "target": "model", "kind": "int", "value": 8,
         "hint": "同时运行的请求上限 1..64，其余排队；KV 池按会话增长分配"},
        {"group": "并发与视觉", "key": "vision", "label": "图像输入 (--vision)",
         "flag": "vision", "target": "model", "kind": "choice",
         "choices": fam.get("vision_choices", ["off", "dynamic", "cpu"]),
         "value": "dynamic" if fam.get("vision") else "off",
         "hint": "dynamic = 读图时临时借用主卡专家缓存，不常驻显存；cpu 慢但不占显存"},
    ]
    if fam.get("kv_resident"):
        ks.insert(2, {"group": "上下文与缓存", "key": "kv_resident", "label": "KV 驻留单元格 (--kv-resident)",
                      "flag": "kv-resident", "target": "engine", "kind": "int", "value": 0,
                      "hint": "0 = 关；N 个 KV 单元格留显存、其余走锁页 RAM，突破单卡显存上限（Qwen4/Flash-Next 最低 20480）"})
    if fid != "glm":
        ks.append({"group": "解码", "key": "suffix_draft", "label": "Prompt 查找填充 (--suffix-draft)",
                   "flag": "suffix-draft", "target": "engine", "kind": "int", "value": 3,
                   "hint": "0 = 仅草稿模型；填入窗口前从更早重复的至少 N 个 token 填充"})
    ks.append({"group": "服务", "key": "idle_unload", "label": "空闲卸载 (秒) (--idle-unload)",
               "flag": "idle-unload", "target": "engine", "kind": "int", "value": 0,
               "hint": "0 = 关；空闲这么久自动卸载模型释放显存"})
    if fam.get("drafter"):
        ks.append({"group": "解码", "key": "drafter", "label": "草稿模型 (--drafter)",
                   "flag": "drafter", "target": "engine", "kind": "choice",
                   "choices": ["dflash2", "mtp"], "value": "dflash2",
                   "hint": "Qwen4 双草稿：单卡 dflash2 更快；split 分片只能用 mtp"})
    if fam.get("ple"):
        ks.append({"group": "显存与内存", "key": "ple_io", "label": "n-gram 表读取 (--ple-io)",
                   "flag": "ple-io", "target": "engine", "kind": "choice",
                   "choices": ["ram", "direct"], "value": "ram",
                   "hint": "ram = 启动时整表锁进内存，读取快；direct = 按需读 SSD，不占内存"})
    if fam.get("resident"):
        ks.append({"group": "显存与内存", "key": "resident_budget_gib", "label": "常驻内存上限 (GiB)",
                   "flag": "resident-budget-gib", "target": "engine", "kind": "float", "value": 0,
                   "hint": "RAM 里常驻专家的上限；0 = 交给引擎自动"})
    if fam.get("prefill"):
        ks.append({"group": "解码", "key": "prefill", "label": "预填块大小 (--prefill)",
                   "flag": "prefill", "target": "engine", "kind": "text", "value": "auto",
                   "hint": "auto / auto:8192 / auto:16384 / auto:32768 或具体 token 数"})
    return ks


# ---------------------------------------------------------------- 档案与预设
def load_profiles():
    profiles = []
    if not os.path.isdir(PROFILES):
        return profiles
    for name in sorted(os.listdir(PROFILES)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(PROFILES, name), encoding="utf-8") as f:
                prof = json.load(f)
            if prof.get("model"):
                mpath = pkg_abs(prof["model"])
                if not os.path.isfile(mpath) and MODELS:
                    alt = os.path.join(MODELS, os.path.basename(mpath))
                    if os.path.isfile(alt):
                        mpath = alt
                prof["model"] = mpath
            profiles.append(prof)
        except Exception as exc:
            log("bad profile %s: %r" % (name, exc))
    return profiles


def load_presets():
    if not os.path.exists(PRESETS):
        save_presets([])
        return []
    try:
        with open(PRESETS, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("presets") if isinstance(data, dict) else data
        return list(items or [])
    except Exception as exc:
        log("bad presets.json: %r" % (exc,))
        return []


def save_presets(presets):
    tmp = PRESETS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"presets": presets}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PRESETS)


def build_config(profile, gpus, knobs, gpu_mode, gpu_share, port):
    """把档案 + 界面改动折成 basalt_config.json（version 2）。"""
    entry = {"model": profile["model"], "alias": profile["id"],
             "gpu": ",".join(str(g) for g in gpus)}
    if len(gpus) > 1:
        entry["gpu-mode"] = gpu_mode or "peer"
        if (gpu_share or "").strip():
            entry["gpu-share"] = gpu_share.strip()
    engine, server = {}, {"host": "127.0.0.1", "port": int(port)}
    for knob in profile.get("knobs", []):
        key = knob["key"]
        if knob.get("flag") == "peer-reserve-mib" and len(gpus) <= 1:
            continue  # 单卡没有 peer，不写，避免引擎拒收无意义的保留值
        value = knobs.get(key, knob.get("value"))
        if value is None or value == "":
            continue
        flag = knob.get("flag") or key.replace("_", "-")
        kind = knob.get("kind")
        if kind == "int":
            try:
                value = int(value)
            except (TypeError, ValueError):
                continue
            if value == 0 and flag in ("spec", "conversation-cache-mib", "resident-budget-gib"):
                pass  # 0 是有效值（关闭），照写
        elif kind == "float":
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if value == 0 and flag == "resident-budget-gib":
                continue  # 0 = 交给引擎自动，不写
        else:
            value = str(value)
            if flag == "vision" and value == "off":
                continue
        target = knob.get("target") or "engine"
        if target == "model":
            entry[flag] = value
        elif target == "server":
            server[flag] = value
        else:
            engine[flag] = value
    return {"version": 2, "models": [entry], "engine": engine, "server": server}


def http_ok(port, path="/health", timeout=1.5):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def health(port, timeout=1.5):
    """/health 的 JSON；拿不到返回 None。basalt 自报 service="basalt"。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=timeout) as r:
            if r.status != 200:
                return None
            return json.loads(r.read().decode("utf-8", "replace")) or {}
    except Exception:
        return None


def _loopback_origin(value):
    try:
        u = urlparse(value)
        return (u.scheme in ("http", "https")
                and (u.hostname or "").lower() in LOOPBACK_HOSTS
                and (u.port or PORT) == PORT)
    except ValueError:
        return False


def port_busy(port):
    s = socket.socket()
    s.settimeout(0.1)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def _listening_map():
    try:
        raw = subprocess.run(["netstat", "-ano", "-p", "TCP"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=15,
                             creationflags=NO_WINDOW).stdout or b""
        out = raw.decode("mbcs", "replace")
    except Exception:
        return {}
    m = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP" or parts[3].upper() != "LISTENING":
            continue
        try:
            m[int(parts[1].rsplit(":", 1)[1])] = int(parts[-1])
        except (ValueError, IndexError):
            continue
    return m


def listening_pid(port):
    return _listening_map().get(port)


class State:
    def __init__(self):
        self.lock = threading.RLock()
        self.state = "idle"          # idle | starting | running | stopping
        self.pid = None
        self.port = None
        self.profile_id = None
        self.model_name = None
        self.started_at = None
        self.message = "未运行"
        self.proc = None
        self.log_offset = 0

    def snapshot(self):
        with self.lock:
            return {
                "state": self.state,
                "pid": self.pid,
                "port": self.port,
                "profile_id": self.profile_id,
                "model_name": self.model_name,
                "started_at": self.started_at,
                "uptime": (time.time() - self.started_at) if self.started_at else 0,
                "message": self.message,
                "log_offset": self.log_offset,
            }


S = State()


def _is_ours(port, want_alias):
    """端口上的服务必须是 basalt 且自报模型名对得上，才认作这份档案。"""
    h = health(port, timeout=1.0)
    return bool(h and h.get("service") == "basalt" and h.get("model") == want_alias)


def adopt_running():
    """启动器重启后，接管已经在监听的 basalt 服务。"""
    lm = _listening_map()
    if not lm:
        return False
    for prof in load_profiles():
        port = int(prof.get("port") or 0)
        if not port or port not in lm:
            continue
        if not _is_ours(port, prof.get("id")):
            continue
        pid = lm[port]
        with S.lock:
            S.state = "running"
            S.port = port
            S.pid = pid
            S.profile_id = prof.get("id")
            S.model_name = "%s %s" % (prof.get("name"), prof.get("quant", ""))
            S.started_at = time.time()
            S.message = "运行中"
        log("adopted an already running basalt: %s on port %d (pid %s)"
            % (prof.get("id"), port, pid))
        return True
    return False


def start_flow(cfg_path, port):
    with S.lock:
        S.state = "starting"
        S.message = "加载模型"

    log("---- starting basalt serve  port=%d  config=%s ----" % (port, cfg_path))
    out = open(RUN_LOG, "a", encoding="utf-8", errors="replace")
    cmd = [BASALT_EXE, "serve", "--config", cfg_path]
    py = engine_python()
    if py:
        cmd += ["--python", py]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=PKG,
            env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
            stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW | 0x00000200)
    except Exception as exc:
        out.close()
        with S.lock:
            S.state = "idle"
            S.message = "启动失败：%s" % exc
            S.pid = None
            S.proc = None
            S.started_at = None
        log("basalt spawn failed: %r" % (exc,))
        return
    finally:
        try:
            out.close()
        except Exception:
            pass

    with S.lock:
        S.proc = proc
        S.pid = proc.pid
        S.port = port
        S.started_at = time.time()

    deadline = time.time() + 900
    while time.time() < deadline:
        if proc.poll() is not None:
            with S.lock:
                S.state = "idle"
                S.message = "进程退出 (code %s)" % proc.returncode
                S.pid = None
                S.proc = None
                S.started_at = None
            log("basalt exited with code %s" % proc.returncode)
            return
        h = health(port)
        if h:
            if h.get("loaded"):
                with S.lock:
                    S.state = "running"
                    S.message = "运行中"
                log("---- basalt ready on http://127.0.0.1:%d ----" % port)
                return
            pct = h.get("percent")
            with S.lock:
                S.message = "加载模型 %d%%" % pct if pct is not None else "加载模型"
        time.sleep(2)

    log("start timed out after 900s; killing pid %s" % proc.pid)
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=NO_WINDOW, timeout=30)
    except Exception as exc:
        log("timeout kill failed: %r" % (exc,))
    try:
        proc.wait(timeout=10)
    except Exception:
        pass
    with S.lock:
        S.state = "idle"
        S.message = "启动超时（加载进程已终止）"
        S.pid = None
        S.proc = None
        S.port = None
        S.started_at = None


def do_stop():
    with S.lock:
        proc, pid = S.proc, S.pid
        S.state = "stopping"
        S.message = "停止中"
    if pid:
        log("---- stopping pid %s ----" % pid)
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, creationflags=NO_WINDOW, timeout=30)
        except Exception as exc:
            log("taskkill failed: %r" % (exc,))
    if proc:
        try:
            proc.wait(timeout=20)
        except Exception:
            pass
    time.sleep(1)
    with S.lock:
        S.state = "idle"
        S.pid = None
        S.proc = None
        S.port = None
        S.started_at = None
        S.message = "未运行"
    log("---- stopped ----")


# ---------------------------------------------------------------- 模型扫描与档案生成
SCAN_JOBS = {}
SCAN_SECONDS = 120
SCAN_DIRS = 40000
SCAN_DEPTH = 3
SCAN_SKIP = {"$recycle.bin", "system volume information", "windows", "node_modules",
             ".git", "__pycache__", "appdata", "temp", ".venv", "site-packages"}


def is_link(path):
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400) or os.path.islink(path)


def scan_models(root, job=None):
    """找 *.basalt 单文件模型：引擎、tokenizer、模板、草稿、视觉都在一个文件里。"""
    out = []
    root = os.path.abspath(os.path.expandvars(os.path.expanduser(root or "")))
    if not root or not os.path.isdir(root):
        return out, "notdir"
    stack, visited, t0 = [(root, 0)], 0, time.time()
    note = None
    while stack:
        if job is not None and job.get("cancel"):
            note = "cancelled"
            break
        if time.time() - t0 > SCAN_SECONDS or visited > SCAN_DIRS:
            note = "truncated"
            break
        dirpath, depth = stack.pop()
        visited += 1
        try:
            with os.scandir(dirpath) as it:
                entries = list(it)
        except OSError:
            continue
        subdirs = []
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    subdirs.append(e)
                elif e.name.lower().endswith(".basalt"):
                    size = e.stat(follow_symlinks=False).st_size
                    out.append({
                        "path": e.path,
                        "name": os.path.splitext(e.name)[0],
                        "size_gb": round(size / 1e9, 2),
                    })
            except OSError:
                continue
        if depth < SCAN_DEPTH:
            for e in subdirs:
                if e.name.lower() in SCAN_SKIP or is_link(e.path):
                    continue
                stack.append((e.path, depth + 1))
        if job is not None:
            job["visited"] = visited
            job["found"] = len(out)
            job["at"] = dirpath
    out.sort(key=lambda x: -x["size_gb"])
    return out, note


def scan_start(root):
    job = {"id": "%d" % int(time.time() * 1000), "root": root, "state": "running",
           "visited": 0, "found": 0, "at": "", "cancel": False,
           "candidates": [], "note": None, "error": None,
           "t0": time.time(), "elapsed": 0.0}
    SCAN_JOBS[job["id"]] = job
    for old_id in [k for k, v in SCAN_JOBS.items() if v["state"] == "done"][:-5]:
        SCAN_JOBS.pop(old_id, None)

    def run():
        try:
            cands, note = scan_models(root, job)
            job["candidates"] = cands
            job["note"] = note
            if note == "notdir":
                job["error"] = "这个路径不存在，或者不是目录：%s" % (root or "(空)")
        except Exception as exc:
            job["error"] = "%s: %s" % (type(exc).__name__, exc)
            log("setup: scan crashed: %r" % (exc,))
        finally:
            job["state"] = "done"
            job["elapsed"] = round(time.time() - job["t0"], 1)
            log("setup: scan %s done in %ss, %d dirs, %d candidate(s), note=%s"
                % (job["id"], job["elapsed"], job["visited"], len(job["candidates"]), job["note"]))

    threading.Thread(target=run, daemon=True).start()
    return job


def scan_snapshot(job):
    snap = {"state": job["state"], "visited": job["visited"], "found": job["found"],
            "at": job["at"], "elapsed": round(time.time() - job["t0"], 1),
            "error": job["error"], "note": job["note"], "root": job["root"]}
    if job["state"] == "done":
        snap["candidates"] = job["candidates"]
        snap["elapsed"] = job["elapsed"]
    return snap


# ---------------------------------------------------------------- 获取模型（目录 + 下载）
CATALOG_JOBS = {}
DL_JOBS = {}
_MODELS_JSON_PKG = os.path.join(PKG, "docs", "models", "models.json")
_MODELS_JSON_BUNDLED = os.path.join(BASE, "docs", "models", "models.json")
MODELS_JSON = _MODELS_JSON_BUNDLED if os.path.isfile(_MODELS_JSON_BUNDLED) else _MODELS_JSON_PKG
HF_HOSTS = ["https://huggingface.co", "https://hf-mirror.com"]
UA = "DYYS-Basalt-Launcher"
REPO_RE = re.compile(r"^[\w.\-]+/[\w.\-]+$")


class _Cancelled(Exception):
    pass


def hf_hosts():
    """下载站点顺序：config.json 里的 hf_endpoint 优先，然后官方站、镜像站。"""
    cfg = load_cfg()
    ep = (cfg.get("hf_endpoint") or "").strip().rstrip("/")
    out = []
    for h in ([ep] if ep else []) + HF_HOSTS:
        if h and h not in out:
            out.append(h)
    return out


def _brief(exc, limit=140):
    s = "%s: %s" % (type(exc).__name__, exc)
    return s if len(s) <= limit else s[:limit] + "…"


def hf_json(path, timeout=8):
    """按顺序试各个站点，返回 (json, base)。"""
    last = None
    for base in hf_hosts():
        try:
            req = urllib.request.Request(base + path, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace")), base
        except Exception as exc:
            last = exc
    raise last or RuntimeError("没有可用的下载站点")


def catalog_entries():
    """引擎自带的模型清单：docs/models/models.json（每个模型的 .basalt 打包仓库）。"""
    try:
        with open(MODELS_JSON, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as exc:
        log("catalog: models.json unreadable: %r" % (exc,))
        return []
    return raw.get("models") or []


def catalog_start():
    job = {"id": "%d" % int(time.time() * 1000), "state": "running", "items": [],
           "total": 0, "done": 0, "cancel": False, "error": None, "t0": time.time()}
    CATALOG_JOBS[job["id"]] = job
    for old_id in [k for k, v in CATALOG_JOBS.items() if v["state"] == "done"][:-5]:
        CATALOG_JOBS.pop(old_id, None)

    def run():
        try:
            entries = catalog_entries()
            job["total"] = len(entries)
            if not entries:
                job["error"] = "读不到引擎模型清单（docs\\models\\models.json）"
                return
            for m in entries:
                if job.get("cancel"):
                    break
                item = {
                    "id": m.get("id") or "",
                    "name": m.get("name") or m.get("id") or "?",
                    "type": m.get("type") or "",
                    "max_context": m.get("maxContext") or 0,
                    "input": m.get("input") or [],
                    "max_gpus": m.get("maxGpus") or 0,
                    "experts_in_ram": bool(m.get("expertsInRam")),
                    "guide": m.get("guide") or "",
                    "pack": m.get("pack") or "",
                    "repo": "", "endpoint": "", "files": [], "error": None,
                }
                mm = re.match(r"https?://[^/]+/(.+?)(?:/tree/.*|/blob/.*)?$", item["pack"])
                if mm:
                    item["repo"] = mm.group(1).strip("/")
                if not item["repo"] or not REPO_RE.match(item["repo"]):
                    item["error"] = "官方还没发布 .basalt 打包文件"
                    job["items"].append(item)
                    job["done"] += 1
                    continue
                try:
                    info, base = hf_json("/api/models/%s?blobs=true" % item["repo"])
                    item["endpoint"] = base
                    for s in info.get("siblings") or []:
                        fname = s.get("rfilename") or ""
                        if not fname.lower().endswith(".basalt"):
                            continue
                        size = s.get("size") or ((s.get("lfs") or {}).get("size")) or 0
                        item["files"].append({
                            "name": fname,
                            "size": int(size or 0),
                            "local": os.path.isfile(os.path.join(MODELS, fname)),
                        })
                    item["files"].sort(key=lambda x: -x["size"])
                    if not item["files"]:
                        item["error"] = "仓库里没找到 .basalt 文件"
                except Exception as exc:
                    item["error"] = "取不到文件列表（%s）" % _brief(exc, 90)
                    log("catalog: %s failed: %r" % (item["repo"], exc))
                job["items"].append(item)
                job["done"] += 1
        except Exception as exc:
            job["error"] = _brief(exc)
            log("catalog: crashed: %r" % (exc,))
        finally:
            job["state"] = "done"
            job["elapsed"] = round(time.time() - job["t0"], 1)
            log("catalog: %s done in %ss, %d/%d model(s)"
                % (job["id"], job["elapsed"], job["done"], job["total"]))

    threading.Thread(target=run, daemon=True).start()
    return job


def catalog_snapshot(job):
    return {"state": job["state"], "items": job["items"], "total": job["total"],
            "done": job["done"], "error": job["error"],
            "elapsed": round(time.time() - job["t0"], 1)}


def _fetch_into(url, part, job):
    """把 url 续传进 part，边写边更新 job 的进度。"""
    got = os.path.getsize(part) if os.path.isfile(part) else 0
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if got:
        headers["Range"] = "bytes=%d-" % got
    req = urllib.request.Request(url, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=30)
    except Exception as exc:
        # 416 = .part 已经比服务器上的文件还长（上次 rename 前被杀）。当它下完了，
        # 交给上层 os.replace，不然会一直"下载失败"、只能手删 .part。
        if got and getattr(exc, "code", None) == 416:
            job["got"] = got
            log("dl: %s 416 - .part 已是全量，按完成处理" % os.path.basename(part))
            return
        raise
    with r:
        job["resp"] = r          # 取消时从别的线程 close() 打断阻塞的 read
        status = getattr(r, "status", None) or r.getcode() or 200
        mode = "wb"
        if got and status == 206:
            mode = "ab"
        elif got and status == 200:            # 站点不认 Range：从头写
            got = 0
            job["got"] = 0
        if job["total"] <= 0:
            try:
                job["total"] = int(r.headers.get("Content-Length") or 0) + (got if mode == "ab" else 0)
            except (TypeError, ValueError):
                job["total"] = 0
        mark, last = got, time.time()
        with open(part, mode) as f:
            while True:
                if job.get("cancel"):
                    raise _Cancelled()
                try:
                    buf = r.read(256 * 1024)
                except Exception:
                    if job.get("cancel"):        # 取消时 socket 被关掉，别当成网络错误
                        raise _Cancelled()
                    raise
                if not buf:
                    break
                f.write(buf)
                got += len(buf)
                job["got"] = got
                now = time.time()
                if now - last >= 0.5:
                    job["speed"] = (got - mark) / max(now - last, 1e-6)
                    mark, last = got, now
    job["got"] = got
    return got


def dl_start(req):
    """后台下载一个 .basalt 到指定目录，支持断点续传与取消。"""
    repo = str(req.get("repo") or "").strip()
    name = str(req.get("file") or "").strip()
    dest = str(req.get("dir") or "").strip()
    total = int(req.get("size") or 0)
    if not REPO_RE.match(repo):
        raise ValueError("仓库名不合法")
    if not name.lower().endswith(".basalt") or "/" in name or "\\" in name or ".." in name:
        raise ValueError("文件名不合法")
    if not dest:
        raise ValueError("先选一个保存目录")
    dest = os.path.abspath(os.path.expandvars(os.path.expanduser(dest)))
    os.makedirs(dest, exist_ok=True)
    target = os.path.join(dest, name)
    part = target + ".part"
    cfg = load_cfg()
    cfg["dl_dir"] = dest
    save_cfg(cfg)

    job = {"id": "%d" % int(time.time() * 1000), "state": "running", "repo": repo, "file": name,
           "dest": dest, "target": target, "total": total,
           "got": os.path.getsize(part) if os.path.isfile(part) else 0,
           "speed": 0.0, "error": None, "note": None, "cancel": False, "t0": time.time()}
    if os.path.isfile(target) and (not total or os.path.getsize(target) >= total):
        job["got"] = job["total"] = os.path.getsize(target)
        job["state"] = "done"
        job["note"] = "这个文件已经在目录里了，没再下一遍"
        return job
    DL_JOBS[job["id"]] = job
    for old_id in [k for k, v in DL_JOBS.items() if v["state"] in ("done", "error", "cancelled")][:-5]:
        DL_JOBS.pop(old_id, None)

    def run():
        try:
            for base in hf_hosts():
                url = "%s/%s/resolve/main/%s?download=true" % (base, repo, quote(name))
                try:
                    _fetch_into(url, part, job)
                    job["error"] = None
                    break
                except _Cancelled:
                    job["state"] = "cancelled"
                    job["note"] = "已取消，已下的部分留在 .part 里，再点下载会接着下"
                    log("dl: %s cancelled at %d bytes" % (name, job["got"]))
                    return
                except Exception as exc:
                    if job.get("cancel"):          # 关 socket 引起的异常 = 取消
                        job["state"] = "cancelled"
                        job["note"] = "已取消，已下的部分留在 .part 里，再点下载会接着下"
                        job["got"] = os.path.getsize(part) if os.path.isfile(part) else 0
                        log("dl: %s cancelled at %d bytes" % (name, job["got"]))
                        return
                    job["error"] = "%s 下载失败：%s" % (base.split("//")[-1], _brief(exc, 90))
                    job["got"] = os.path.getsize(part) if os.path.isfile(part) else 0
                    log("dl: %s failed on %s: %r" % (name, base, exc))
            else:
                job["state"] = "error"
                return
            size = os.path.getsize(part)
            if job["total"] and size < job["total"]:
                job["state"] = "error"
                job["error"] = "下载不完整（%d / %d 字节），再点一次可续传" % (size, job["total"])
                return
            os.replace(part, target)
            job["got"] = job["total"] = size
            job["state"] = "done"
            job["note"] = "已保存到 %s" % target
            log("dl: %s done (%d bytes) -> %s" % (name, size, target))
        except Exception as exc:
            job["state"] = "error"
            job["error"] = _brief(exc)
            log("dl: %s crashed: %r" % (name, exc))
        finally:
            job["speed"] = 0.0
            job["elapsed"] = round(time.time() - job["t0"], 1)

    threading.Thread(target=run, daemon=True).start()
    return job


def dl_snapshot(job):
    pct = round(job["got"] * 100.0 / job["total"], 1) if job["total"] else None
    return {"state": job["state"], "repo": job["repo"], "file": job["file"],
            "dir": job["dest"], "target": job["target"], "got": job["got"],
            "total": job["total"], "pct": pct, "speed": round(job["speed"] or 0, 1),
            "error": job["error"], "note": job["note"],
            "elapsed": round(time.time() - job["t0"], 1)}


def make_profile(req):
    """按 .basalt 文件生成一份档案：家族按文件名识别，参数表随家族。"""
    path = (req.get("path") or "").strip()
    if not path or not os.path.isfile(path) or not path.lower().endswith(".basalt"):
        raise ValueError("模型文件不存在（要 .basalt 单文件）：%s" % (path or "(空)"))
    name = (req.get("name") or os.path.splitext(os.path.basename(path))[0]).strip()
    pid = (req.get("id") or "").strip()
    if pid and not PID_RE.fullmatch(pid):
        raise ValueError("档案 id 只能用小写字母、数字和连字符")
    if not pid:
        base = "".join(ch.lower() if ch.isalnum() and ch.isascii() else "-" for ch in name)
        pid = "-".join(p for p in base.split("-") if p) or ("model-" + time.strftime("%H%M%S"))

    want = os.path.normcase(os.path.abspath(path))

    def _model_of(pid_):
        try:
            with open(os.path.join(PROFILES, pid_ + ".json"), encoding="utf-8") as f:
                return os.path.normcase(os.path.abspath(pkg_abs(json.load(f).get("model") or "")))
        except Exception:
            return None

    if os.path.exists(os.path.join(PROFILES, pid + ".json")) and _model_of(pid) != want:
        n = 2
        while True:
            cand = "%s-%d" % (pid, n)
            if not os.path.exists(os.path.join(PROFILES, cand + ".json")) or _model_of(cand) == want:
                pid = cand
                break
            n += 1

    port = int(req.get("port") or 8080)
    gpus = [int(g) for g in (req.get("gpus") or [])] or [0]
    ctx = int(req.get("max_context") or 131072)
    fid, fam = family_of(os.path.basename(path))
    kv = req.get("kv") if req.get("kv") in fam["kv"] else fam["kv_default"]
    quant = ""
    m = re.search(r"(NVFP4[-A-Z0-9_]*|UD-[A-Z0-9_]+|Q\d[_A-Z0-9]*|IQ\d[_A-Z0-9]*|DQ\d[_A-Z0-9]*)",
                  os.path.basename(path), re.I)
    if m:
        quant = m.group(1)
    prof = {
        "id": pid,
        "name": name,
        "quant": quant,
        "family": fid,
        "note": "由模型页添加；.basalt 单文件自带引擎所需的一切，参数在「参数」页调整。",
        "size_gb": round(os.path.getsize(path) / 1e9, 2),
        "tags": ["模型页添加", fid] + (["MoE"] if fid in ("qwen4", "qwen36", "deepseek", "hy4", "inkling", "fn") else []),
        "model": pkg_rel(path),
        "port": port,
        "gpu_default": gpus,
        "gpu_mode_default": (fam.get("gpu_mode", "peer") if len(gpus) > 1 else ""),
        "knobs": knobs_for(fid, fam, ctx, kv),
    }
    os.makedirs(PROFILES, exist_ok=True)
    ppath = os.path.join(PROFILES, pid + ".json")
    with open(ppath, "w", encoding="utf-8") as f:
        json.dump(prof, f, ensure_ascii=False, indent=1)
    cfg = load_cfg()
    cfg["done"] = True
    cfg["models_dir"] = pkg_rel(os.path.dirname(path))
    save_cfg(cfg)
    log("setup: wrote profile %s (family=%s)" % (pid, fid))
    return {"id": pid, "path": ppath}


def pick_dir(initial=None, desc=None):
    initial = initial or MODELS
    win = UI.get("win")
    if win is not None:
        try:
            import webview
            try:
                # 这一版 pywebview 的 create_file_dialog 没有 dialog_title 参数（传了必抛
                # TypeError 再走回退），所以干脆不传，标题交给后面的 PowerShell 回退。
                res = win.create_file_dialog(webview.FOLDER_DIALOG, directory=initial,
                                             allow_multiple=False)
            except TypeError:
                res = win.create_file_dialog(webview.FOLDER_DIALOG, directory=initial, allow_multiple=False)
            if res is None:
                return ""
            if isinstance(res, (list, tuple)):
                return res[0] if res else ""
            return str(res)
        except Exception as exc:
            log("setup: pywebview dialog failed (%r), falling back to powershell" % (exc,))
    return pick_dir_powershell(initial, desc)


def pick_dir_powershell(initial, desc=None):
    desc = (desc or "选择模型目录").replace("'", "''")
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms | Out-Null;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description = '%s';"
        "$d.ShowNewFolderButton = $true;"
        "if (Test-Path -LiteralPath '%s') { $d.SelectedPath = '%s' };"
        "$f = New-Object System.Windows.Forms.Form;"
        "$f.TopMost = $true; $f.ShowInTaskbar = $false;"
        "$f.StartPosition = 'Manual'; $f.Location = New-Object System.Drawing.Point(-2000, -2000);"
        "$f.Size = New-Object System.Drawing.Size(1, 1);"
        "try { $f.Show() } catch {};"
        "if ($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath };"
        "$f.Dispose()"
    ) % (desc, initial.replace("'", "''"), initial.replace("'", "''"))
    exe = (shutil.which("powershell")
           or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))
    try:
        r = subprocess.run([exe, "-NoProfile", "-STA", "-Command", ps],
                           capture_output=True, timeout=600, creationflags=NO_WINDOW)
        out = (r.stdout or b"").decode("mbcs", "replace").strip().splitlines()
        return out[-1].strip() if out else ""
    except Exception as exc:
        log("setup: powershell dialog failed: %r" % (exc,))
        return ""


def pick_file(initial=None, desc=None):
    """选一个 .basalt 文件；返回路径，取消返回空串。"""
    initial = initial or os.path.join(MODELS, "")
    win = UI.get("win")
    if win is not None:
        try:
            import webview
            try:
                # 同上：这一版 pywebview 没有 dialog_title，传了必抛 TypeError
                res = win.create_file_dialog(webview.OPEN_DIALOG, directory=initial,
                                             allow_multiple=False,
                                             file_types=("Basalt 模型 (*.basalt)", "所有文件 (*.*)"))
            except TypeError:
                res = win.create_file_dialog(webview.OPEN_DIALOG, directory=initial,
                                             allow_multiple=False)
            if res is None:
                return ""
            if isinstance(res, (list, tuple)):
                return res[0] if res else ""
            return str(res)
        except Exception as exc:
            log("setup: pywebview file dialog failed (%r), falling back to powershell" % (exc,))
    return pick_file_powershell(initial, desc)


def pick_file_powershell(initial, desc=None):
    desc = (desc or "选择模型文件").replace("'", "''")
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms | Out-Null;"
        "$d = New-Object System.Windows.Forms.OpenFileDialog;"
        "$d.Title = '%s';"
        "$d.Filter = 'Basalt 模型 (*.basalt)|*.basalt|所有文件 (*.*)|*.*';"
        "if (Test-Path -LiteralPath '%s') { $d.InitialDirectory = '%s' };"
        "$f = New-Object System.Windows.Forms.Form;"
        "$f.TopMost = $true; $f.ShowInTaskbar = $false;"
        "$f.StartPosition = 'Manual'; $f.Location = New-Object System.Drawing.Point(-2000, -2000);"
        "$f.Size = New-Object System.Drawing.Size(1, 1);"
        "try { $f.Show() } catch {};"
        "if ($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.FileName };"
        "$f.Dispose()"
    ) % (desc, initial.replace("'", "''"), initial.replace("'", "''"))
    exe = (shutil.which("powershell")
           or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))
    try:
        r = subprocess.run([exe, "-NoProfile", "-STA", "-Command", ps],
                           capture_output=True, timeout=600, creationflags=NO_WINDOW)
        out = (r.stdout or b"").decode("mbcs", "replace").strip().splitlines()
        return out[-1].strip() if out else ""
    except Exception as exc:
        log("setup: powershell file dialog failed: %r" % (exc,))
        return ""


def relocate_profile(pid, path):
    """把一条档案指到新的 .basalt 文件上（模型搬家、重新下载后）。"""
    if not pid or not PID_RE.fullmatch(pid):
        raise ValueError("档案 id 不合法")
    path = os.path.abspath(os.path.expandvars(os.path.expanduser(path or "")))
    if not os.path.isfile(path):
        raise ValueError("这个文件不存在：%s" % path)
    if not path.lower().endswith(".basalt"):
        raise ValueError("不是 .basalt 模型文件")
    ppath = os.path.join(PROFILES, pid + ".json")
    if not os.path.isfile(ppath):
        raise ValueError("找不到这条档案：%s" % pid)
    with open(ppath, encoding="utf-8") as f:
        prof = json.load(f)
    prof["model"] = pkg_rel(path)
    prof["size_gb"] = round(os.path.getsize(path) / 1e9, 2)
    with open(ppath, "w", encoding="utf-8") as f:
        json.dump(prof, f, ensure_ascii=False, indent=1)
    log("profile relocated: %s -> %s" % (pid, path))
    return {"id": pid, "model": path, "size_gb": prof["size_gb"]}


def setup_state():
    cfg = load_cfg()
    return {
        "done": bool(cfg.get("done")),
        "models_dir": MODELS,
        "engine_ok": os.path.exists(BASALT_EXE),
        "port": PORT,
    }


# ---------------------------------------------------------------- HTTP 服务
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def guard(self, api=False):
        host = (self.headers.get("Host") or "").strip()
        if host:
            try:
                u = urlparse("http://" + host)
                hn, hp = (u.hostname or "").lower(), u.port
            except ValueError:
                hn, hp = "", None
            if hn not in LOOPBACK_HOSTS or (hp is not None and hp != PORT):
                return False
        if api:
            src = self.headers.get("Origin") or self.headers.get("Referer")
            if src and not _loopback_origin(src):
                return False
            ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
                return False
        return True

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if not self.guard(api=p.startswith("/api/")):
            return self.send_json({"ok": False, "error": "拒绝访问：来源不是本机启动器"}, 403)
        if p in ("/", "/index.html"):
            try:
                with open(os.path.join(WEB, "index.html"), "r", encoding="utf-8") as f:
                    page = f.read()
                page = page.replace('<html lang="zh-CN">',
                                    '<html lang="zh-CN" data-theme="%s">' % ui_get_theme(), 1)
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(body)
                return
            except OSError:
                return self.send_file(os.path.join(WEB, "index.html"), "text/html; charset=utf-8")
        if p == "/app.css":
            return self.send_file(os.path.join(WEB, "app.css"), "text/css; charset=utf-8")
        if p == "/app.js":
            return self.send_file(os.path.join(WEB, "app.js"), "application/javascript; charset=utf-8")
        if p == "/addmodel.js":
            return self.send_file(os.path.join(WEB, "addmodel.js"), "application/javascript; charset=utf-8")
        if p == "/update.js":
            return self.send_file(os.path.join(WEB, "update.js"), "application/javascript; charset=utf-8")
        if p == "/author.png":
            return self.send_file(os.path.join(WEB, "author.png"), "image/png")
        if p == "/icon.png":
            return self.send_file(os.path.join(WEB, "icon.png"), "image/png")
        if p == "/api/setup/scan":
            qs = parse_qs(u.query or "")
            job = SCAN_JOBS.get((qs.get("id") or [""])[0])
            if job is None:
                return self.send_json({"state": "gone"}, 404)
            return self.send_json(scan_snapshot(job))
        if p == "/api/catalog":
            qs = parse_qs(u.query or "")
            job = CATALOG_JOBS.get((qs.get("id") or [""])[0])
            if job is None:
                return self.send_json({"state": "gone"}, 404)
            return self.send_json(catalog_snapshot(job))
        if p == "/api/dl":
            qs = parse_qs(u.query or "")
            job = DL_JOBS.get((qs.get("id") or [""])[0])
            if job is None:
                return self.send_json({"state": "gone"}, 404)
            return self.send_json(dl_snapshot(job))
        if p == "/api/state":
            profiles = []
            for pr in load_profiles():
                item = {k: pr.get(k) for k in
                        ("id", "name", "quant", "family", "note", "size_gb", "tags",
                         "gpu_default", "gpu_mode_default", "knobs", "model")}
                item["port"] = pr.get("port")
                item["model_exists"] = os.path.isfile(pr.get("model") or "")
                profiles.append(item)
            return self.send_json({
                "profiles": profiles,
                "presets": load_presets(),
                "gpus": gpu_list(),
                "status": S.snapshot(),
                "theme": ui_get_theme(),
                "setup": setup_state(),
                "paths": {"basalt": PKG, "launcher": BASE, "engine": BASALT_EXE, "models": MODELS},
                "dl_dir": load_cfg().get("dl_dir") or "",
            })
        if p == "/api/theme":
            q = parse_qs(u.query)
            theme = ui_set_theme((q.get("t") or ["dark"])[0])
            log("theme: %s" % theme)
            return self.send_json({"ok": True, "theme": theme})
        if p == "/api/status":
            snap = S.snapshot()
            snap["gpus"] = gpu_list()
            snap["health"] = bool(snap["port"]) and http_ok(snap["port"])
            return self.send_json(snap)
        if p == "/api/upd/status":
            snap = updater.status(PKG)
            snap["mirror"] = load_cfg().get("upd_mirror") or ""
            snap["auto"] = load_cfg().get("upd_auto", True)
            return self.send_json(snap)
        if p == "/api/log":
            q = parse_qs(u.query)
            off = int((q.get("offset") or ["0"])[0] or 0)
            try:
                size = os.path.getsize(RUN_LOG)
                if off > size:
                    off = 0
                with open(RUN_LOG, "rb") as f:
                    f.seek(off)
                    data = f.read(400000)
                with S.lock:
                    S.log_offset = off + len(data)
                return self.send_json({"text": data.decode("utf-8", "replace"),
                                       "offset": off + len(data), "size": size})
            except OSError:
                return self.send_json({"text": "", "offset": 0, "size": 0})
        self.send_error(404)

    def do_POST(self):
        if not self.guard(api=True):
            return self.send_json({"ok": False, "error": "拒绝访问：来源不是本机启动器"}, 403)
        u = urlparse(self.path)
        p = u.path
        req = self.body()          # 请求体只读一次
        req_mirror = req.get('mirror') if isinstance(req, dict) else None
        if p == "/api/setup/scan":
            root = (req.get("models_dir") or MODELS or "").strip()
            job = scan_start(root)
            log("setup: scan job %s started on %s" % (job["id"], root))
            return self.send_json({"ok": True, "job": job["id"], "root": root})

        if p == "/api/setup/scan/cancel":
            job = SCAN_JOBS.get(str(req.get("job") or ""))
            if job:
                job["cancel"] = True
            return self.send_json({"ok": True})

        if p == "/api/catalog":
            job = catalog_start()
            log("catalog: job %s started" % job["id"])
            return self.send_json({"ok": True, "job": job["id"]})

        if p == "/api/dl":
            try:
                job = dl_start(req)
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                log("dl: start failed: %r" % (exc,))
                return self.send_json({"ok": False, "error": "下载没起来：%s" % exc}, 500)
            if job["state"] == "done":
                return self.send_json({"ok": True, "job": "", "state": "done", "note": job["note"]})
            log("dl: job %s started %s -> %s" % (job["id"], job["file"], job["dest"]))
            return self.send_json({"ok": True, "job": job["id"]})

        if p == "/api/dl/cancel":
            job = DL_JOBS.get(str(req.get("job") or ""))
            if job:
                job["cancel"] = True
                resp = job.get("resp")
                if resp is not None:
                    try:
                        resp.close()          # 立刻把阻塞中的 read 打断
                    except Exception:
                        pass
            return self.send_json({"ok": True})

        if p == "/api/setup/pick-dir":
            try:
                path = pick_dir((req.get("initial") or "").strip() or MODELS,
                                (req.get("desc") or "").strip() or None)
            except Exception as exc:
                log("setup: pick-dir failed: %r" % (exc,))
                return self.send_json({"ok": False, "error": "打开选目录对话框失败：%s" % exc}, 500)
            log("setup: pick-dir -> %r" % (path,))
            return self.send_json({"ok": True, "path": path or ""})

        if p == "/api/setup/pick-file":
            try:
                path = pick_file((req.get("initial") or "").strip() or MODELS,
                                 (req.get("desc") or "").strip() or None)
            except Exception as exc:
                log("setup: pick-file failed: %r" % (exc,))
                return self.send_json({"ok": False, "error": "打开选文件对话框失败：%s" % exc}, 500)
            log("setup: pick-file -> %r" % (path,))
            return self.send_json({"ok": True, "path": path or ""})

        if p == "/api/profile/relocate":
            try:
                info = relocate_profile(str(req.get("id") or ""), str(req.get("path") or ""))
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            except Exception as exc:
                log("profile relocate failed: %r" % (exc,))
                return self.send_json({"ok": False, "error": "改不动档案：%s" % exc}, 500)
            return self.send_json({"ok": True, "profile": info})

        if p == "/api/setup/profile":
            try:
                prof = make_profile(req)
            except Exception as exc:
                log("setup: profile failed: %r" % (exc,))
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            return self.send_json({"ok": True, "profile": prof["id"], "path": prof["path"]})

        if p == "/api/profile/delete":
            pid = str(req.get("id") or "").strip()
            if not pid or not PID_RE.fullmatch(pid):
                return self.send_json({"ok": False, "error": "档案 id 不合法"}, 400)
            with S.lock:
                busy = S.state != "idle" and S.profile_id == pid
                now = S.state
            if busy:
                return self.send_json({"ok": False, "error": "这个模型正在运行（%s），先点停止再删" % now}, 409)
            path = os.path.join(PROFILES, pid + ".json")
            if not os.path.exists(path):
                return self.send_json({"ok": False, "error": "找不到档案文件：%s" % pid}, 404)
            try:
                os.remove(path)
            except OSError as exc:
                return self.send_json({"ok": False, "error": "删不掉：%s" % exc}, 500)
            log("profile deleted: %s" % pid)
            return self.send_json({"ok": True, "id": pid})

        if p == "/api/start":
            if not os.path.exists(BASALT_EXE):
                return self.send_json({"ok": False, "error": "找不到引擎：%s" % BASALT_EXE}, 500)
            # 先在锁里占坑再往下做校验：两个请求同时进来时只有一个能继续，
            # 否则 ThreadingHTTPServer 下会拉起两个 basalt。占坑失败要在 finally 里退回 idle。
            with S.lock:
                st = S.state
                claimed = st == "idle"
                if claimed:
                    S.state = "starting"
                    S.message = "准备启动"
            done = False
            try:
                if not claimed:
                    if st not in ("running", "starting"):
                        return self.send_json({"ok": False, "error": "正在切换状态，稍等一下"}, 409)
                    log("---- switching model: stopping the running one first ----")
                    do_stop()
                    for _ in range(120):
                        with S.lock:
                            if S.state == "idle":
                                break
                        time.sleep(0.5)
                    else:
                        return self.send_json({"ok": False, "error": "旧模型没能停掉"}, 500)
                    with S.lock:                    # 停完重新占坑，别让中间的 idle 被别人抢走
                        if S.state != "idle":
                            return self.send_json({"ok": False, "error": "别的请求正在启动，稍等一下"}, 409)
                        S.state = "starting"
                        S.message = "准备启动"
                pid_ = req.get("profile_id")
                profile = next((x for x in load_profiles() if x.get("id") == pid_), None)
                if not profile:
                    return self.send_json({"ok": False, "error": "未知模型配置"}, 400)
                if not os.path.isfile(profile.get("model") or ""):
                    return self.send_json({"ok": False, "error": "模型文件不存在（搬走了？）：%s" % profile.get("model")}, 400)
                try:
                    gpus = [int(g) for g in (req.get("gpus") or profile.get("gpu_default") or [])]
                    port = int(req.get("port") or profile.get("port") or 8080)
                except (TypeError, ValueError):
                    return self.send_json({"ok": False, "error": "显卡序号或端口不对"}, 400)
                if not gpus:
                    return self.send_json({"ok": False, "error": "至少选一张显卡"}, 400)
                gpu_mode = (req.get("gpu_mode") or profile.get("gpu_mode_default") or "peer").strip()
                if len(gpus) > 1 and gpu_mode not in ("peer", "split", "tensor", "pool"):
                    return self.send_json({"ok": False, "error": "多卡模式只能是 peer / split / tensor / pool"}, 400)
                if port_busy(port):
                    if _is_ours(port, profile["id"]):
                        lpid = listening_pid(port)
                        with S.lock:
                            S.state = "running"
                            S.port = port
                            S.pid = lpid
                            S.profile_id = profile["id"]
                            S.model_name = "%s %s" % (profile["name"], profile.get("quant", ""))
                            S.started_at = time.time()
                            S.message = "运行中"
                        log("port %d already serving %s (pid %s) - adopted" % (port, profile["id"], lpid))
                        done = True
                        return self.send_json({"ok": True, "port": port, "adopted": True})
                    return self.send_json({"ok": False, "error": "端口 %d 已被别的程序占用（不是这份档案的 basalt）" % port}, 409)

                cfg = build_config(profile, gpus, req.get("knobs") or {},
                                   gpu_mode, req.get("gpu_share") or "", port)
                cfg_path = os.path.join(RUNTIME, "config-%s.json" % profile["id"])
                with open(cfg_path, "w", encoding="utf-8") as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=1)

                with open(RUN_LOG, "w", encoding="utf-8") as f:
                    f.write("")
                with S.lock:
                    S.log_offset = 0
                    S.profile_id = profile["id"]
                    S.model_name = "%s %s" % (profile["name"], profile.get("quant", ""))
                    S.port = port
                    S.state = "starting"
                    S.message = "准备启动"
                threading.Thread(target=start_flow, daemon=True, args=(cfg_path, port)).start()
                done = True
                return self.send_json({"ok": True, "port": port, "config": cfg_path})
            finally:
                if not done:                        # 中途任何早退都把占坑退回去
                    with S.lock:
                        if S.state == "starting" and S.pid is None:
                            S.state = "idle"
                            S.message = "未运行"

        if p == "/api/presets":
            action = (req.get("action") or "save").lower()
            items = load_presets()
            if action == "delete":
                pid = req.get("id")
                if not pid:
                    return self.send_json({"ok": False, "error": "缺少 id"}, 400)
                items = [x for x in items if x.get("id") != pid]
                save_presets(items)
                log("preset deleted: %s" % pid)
                return self.send_json({"ok": True, "presets": items})
            if action != "save":
                return self.send_json({"ok": False, "error": "未知操作"}, 400)
            name = (req.get("name") or "").strip()
            if not name:
                return self.send_json({"ok": False, "error": "预设需要一个名字"}, 400)
            profile_id = req.get("profile_id")
            profile = next((x for x in load_profiles() if x.get("id") == profile_id), None)
            if not profile:
                return self.send_json({"ok": False, "error": "未知模型配置"}, 400)
            gpus = [int(g) for g in (req.get("gpus") or [])]
            if not gpus:
                return self.send_json({"ok": False, "error": "预设至少要有一张显卡"}, 400)
            try:
                port = int(req.get("port") or profile.get("port") or 8080)
            except (TypeError, ValueError):
                return self.send_json({"ok": False, "error": "端口不对"}, 400)
            item = {
                "id": req.get("id") or ("preset-%s" % time.strftime("%Y%m%d%H%M%S")),
                "name": name,
                "profile_id": profile_id,
                "gpus": gpus,
                "port": port,
                "gpu_mode": req.get("gpu_mode") or "",
                "gpu_share": req.get("gpu_share") or "",
                "knobs": req.get("knobs") or {},
                "note": (req.get("note") or "").strip(),
                "saved_at": time.strftime("%Y-%m-%d %H:%M"),
            }
            items = [x for x in items if x.get("id") != item["id"]] + [item]
            save_presets(items)
            log("preset saved: %s (%s)" % (name, item["id"]))
            return self.send_json({"ok": True, "presets": items, "preset": item})

        if p == "/api/upd/check":
            cfg = load_cfg()
            if req_mirror is not None:
                cfg["upd_mirror"] = req_mirror
            save_cfg(cfg)
            started = updater.check_async(PKG)
            return self.send_json({"ok": True, "started": started})

        if p == "/api/upd/run":
            cfg = load_cfg()
            if req_mirror is not None:
                cfg["upd_mirror"] = req_mirror
            save_cfg(cfg)
            with S.lock:
                busy = S.state != "idle"
            if busy:
                return self.send_json({"ok": False, "error": "模型正在运行，先点停止再更新引擎"}, 409)
            ok, err = updater.run_async(PKG, BASE, cfg.get("upd_mirror") or "")
            if not ok:
                return self.send_json({"ok": False, "error": err}, 409)
            return self.send_json({"ok": True})

        if p == "/api/upd/auto":
            cfg = load_cfg()
            cfg["upd_auto"] = bool(req.get("on", True))
            save_cfg(cfg)
            return self.send_json({"ok": True, "auto": cfg["upd_auto"]})

        if p == "/api/upd/restart":
            res = (updater.UPD.get("result") or {})
            target = res.get("new_launcher")
            if not target or not os.path.isdir(target):
                return self.send_json({"ok": False, "error": "还没更新过，没有可切换的新包"}, 400)
            if not updater.restart_into(target):
                return self.send_json({"ok": False, "error": "新包里找不到 Python，无法自动重启"}, 500)
            log("restarting into %s" % target)

            def _restart_now():
                try:
                    cleanup_on_exit()      # os._exit 不触发 atexit：这里手动补跑缓存清扫 + 回收站清理
                finally:
                    os._exit(0)
            threading.Timer(0.8, _restart_now).start()
            return self.send_json({"ok": True, "target": target})

        if p == "/api/stop":
            with S.lock:
                running = S.state != "idle"
            if not running:
                return self.send_json({"ok": True, "note": "本来就没有运行"})
            threading.Thread(target=do_stop, daemon=True).start()
            return self.send_json({"ok": True})
        if p == "/api/clear-log":
            with S.lock:
                running = S.state != "idle"
                if running:
                    # 子进程还握着写句柄：在位截断后它仍按旧偏移写，文件中部会留一片 NUL。
                    # 运行中只把读取游标推到末尾（等于清屏），文件本身不动。
                    S.log_offset = os.path.getsize(RUN_LOG) if os.path.isfile(RUN_LOG) else 0
            if running:
                return self.send_json({"ok": True,
                                       "note": "模型在运行：已清屏，日志文件仍在追加（没有截断，避免写坏）"})
            try:
                with open(RUN_LOG, "w", encoding="utf-8") as f:
                    f.truncate(0)
            except OSError as exc:
                return self.send_json({"ok": False, "error": "清空日志失败：%s" % exc}, 500)
            with S.lock:
                S.log_offset = 0
            return self.send_json({"ok": True})
        if p == "/api/open-log":
            try:
                os.startfile(RUNTIME)
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 500)
            return self.send_json({"ok": True})
        self.send_error(404)


# ---------------------------------------------------------------- 桌面窗口
def _confirm(text, title=TITLE):
    try:
        import ctypes
        MB_YESNO, MB_ICONQUESTION, MB_TOPMOST = 0x04, 0x20, 0x40000
        return ctypes.windll.user32.MessageBoxW(
            None, text, title, MB_YESNO | MB_ICONQUESTION | MB_TOPMOST) == 6
    except Exception as exc:
        log("confirm dialog failed (%r); treating as not confirmed" % (exc,))
        return False


def _work_area():
    try:
        import ctypes
        u = ctypes.windll.user32
        aw, ah = int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
        try:
            hdc = u.GetDC(0)
            dpi = int(ctypes.windll.gdi32.GetDeviceCaps(hdc, 88))
            u.ReleaseDC(0, hdc)
        except Exception:
            dpi = 96
        if dpi in (0, 96):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Control Panel\Desktop\WindowMetrics") as k:
                    dpi = int(winreg.QueryValueEx(k, "AppliedDPI")[0])
            except Exception:
                pass
        scale = dpi / 96.0 if dpi else 1.0
        if scale <= 0:
            scale = 1.0
        return aw, ah, scale
    except Exception:
        return 1920, 1080, 1.0


def _set_titlebar_dark(dark):
    try:
        import ctypes
        u = ctypes.windll.user32
        dwm = ctypes.windll.dwmapi
        hwnd = u.FindWindowW(None, TITLE)
        if not hwnd:
            return False
        val = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
        return True
    except Exception:
        return False


def ui_set_theme(theme):
    theme = "light" if theme == "light" else "dark"
    try:
        with open(os.path.join(RUNTIME, "ui.json"), "w", encoding="utf-8") as f:
            json.dump({"theme": theme}, f)
    except OSError:
        pass
    _set_titlebar_dark(theme != "light")
    return theme


def ui_get_theme():
    try:
        with open(os.path.join(RUNTIME, "ui.json"), "r", encoding="utf-8") as f:
            return "light" if json.load(f).get("theme") == "light" else "dark"
    except Exception:
        return "dark"


def _decorate_window(title, icon_path):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    for _ in range(120):
        found = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp, _found=found):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                _found.append(hwnd)
            return True

        u.EnumWindows(WNDENUMPROC(cb), 0)
        if found:
            hwnd = found[0]
            try:
                on = ctypes.c_int(1 if ui_get_theme() != "light" else 0)
                dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
            except Exception:
                pass
            try:
                IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
                hicon = u.LoadImageW(None, icon_path, IMAGE_ICON, 0, 0,
                                     LR_LOADFROMFILE | LR_DEFAULTSIZE)
                if hicon:
                    u.SendMessageW(hwnd, 0x0080, 1, hicon)
                    u.SendMessageW(hwnd, 0x0080, 0, hicon)
            except Exception:
                pass
            return
        time.sleep(0.1)


def _focus_existing():
    try:
        import ctypes
        u = ctypes.windll.user32
        hwnd = u.FindWindowW(None, TITLE)
        if hwnd:
            u.ShowWindow(hwnd, 9)
            u.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def _set_dpi_aware():
    import ctypes
    u = ctypes.windll.user32
    names = []
    try:
        if u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            names.append("per-monitor-v2")
    except Exception:
        pass
    if not names:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            names.append("per-monitor")
        except Exception:
            pass
    if not names:
        try:
            if u.SetProcessDPIAware():
                names.append("system")
        except Exception:
            pass
    return names[0] if names else "none"


def desktop():
    global SRV
    aware = _set_dpi_aware()
    import webview
    _patch_webview_cache_flags()
    log("dpi awareness: %s" % aware)

    # 更新后自动重启时，旧进程还没退干净：给端口几秒时间释放，别误判成"已经有一个在跑"
    if os.environ.get("BASALT_LAUNCHER_RETRY"):
        for _ in range(30):
            if not port_busy(PORT):
                break
            time.sleep(0.5)
        log("port %d free after %s" % (PORT, "retry" if not port_busy(PORT) else "timeout"))

    busy = port_busy(PORT)
    if busy and not _focus_existing():
        # 占着端口却找不到窗口：通常是上一个实例还在 atexit 清扫（缓存+回收站，可达十几秒）。
        # 等它让出端口再正常启动，别开一个指向垂死服务的浏览器页然后自己退出。
        for _ in range(40):
            time.sleep(0.5)
            if not port_busy(PORT):
                break
        busy = port_busy(PORT)
    if not busy:
        try:
            subprocess.Popen([sys.executable, os.path.join(BASE, "splash.py")],
                             cwd=BASE, env=dict(os.environ),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            log("splash spawn failed: %r" % (exc,))

    if not busy:
        try:
            SRV = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        except OSError as exc:
            log("bind %d failed: %r" % (PORT, exc))
            busy = True
        else:
            threading.Thread(target=SRV.serve_forever, daemon=True).start()
            log("launcher up on %s (desktop window)" % URL)
    if busy and _focus_existing():
        return
    elif busy:
        log("port %d busy and the other launcher window was not found; opening it in the browser" % PORT)
        webbrowser.open(URL)
        return

    w, h, scale = _work_area()
    screen_w, screen_h = int(w), int(h)
    if aware == "none":
        screen_w, screen_h = int(w * scale), int(h * scale)
    margin = 40
    fit_w = min(WIN_W, max(720, screen_w - margin))
    fit_h = min(WIN_H, max(440, screen_h - margin))
    width, height = int(round(fit_w / scale)), int(round(fit_h / scale))
    x = max(0, int((screen_w - fit_w) / 2 / scale))
    y = max(0, int((screen_h - fit_h) / 2 / scale))
    log("window: fit %dx%d px at (%s,%s)  [screen %dx%d, scale %.2f]"
        % (fit_w, fit_h, x, y, screen_w, screen_h, scale))

    win = webview.create_window(
        TITLE, "http://127.0.0.1:%d/?desk=1" % PORT,
        width=width, height=height, x=x, y=y, min_size=(700, 420),
        background_color=("#f4f6f9" if ui_get_theme() == "light" else "#0a0e13"))
    UI["win"] = win

    def on_closing():
        with S.lock:
            busy = S.state != "idle"
        if not busy:
            return True
        if _confirm("模型还在运行。关闭启动器会同时结束它，继续吗？"):
            do_stop()
            return True
        return False

    win.events.closing += on_closing
    threading.Thread(target=_decorate_window, daemon=True,
                     args=(TITLE, os.path.join(BASE, "icon.ico"))).start()
    threading.Thread(target=adopt_running, daemon=True).start()
    webview.start(debug=False, private_mode=False,
                  storage_path=os.path.join(DATA, "webview"))


def browser():
    global SRV
    if SRV is not None:
        log("desktop window failed; keeping the bound server alive and opening %s" % URL)
        webbrowser.open(URL)
        threading.Event().wait()
    if port_busy(PORT):
        webbrowser.open(URL)
        return
    SRV = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    log("launcher up on %s" % URL)
    threading.Timer(0.6, lambda: webbrowser.open(URL)).start()
    try:
        SRV.serve_forever()
    except KeyboardInterrupt:
        pass


# ------------------------------------------------------------- webview 缓存卫生
# WebView2（Chromium 内核）清理自己的缓存时走的是 Windows 外壳接口，结果是 Code Cache、
# GPUCache、BrowserMetrics 和成堆的 GUID.tmp 全被扔进回收站，而不是直接抹掉。
# 这里在启动前和退出后各扫一次：目录内的残留直接永久删除（不进回收站），已经进了
# 回收站的条目按原路径精准捞出来删掉——只碰 webview 缓存，其它误删文件一律不动。

WEBVIEW_ROOT = os.path.join(DATA, "webview")
_DATA_TEMP = os.path.join(DATA, "temp")
_LOOSE_CACHE_DIRS = ("Code Cache", "GPUCache", "ShaderCache", "GrShaderCache",
                     "GraphiteDawnCache", "DawnCache", "DawnGraphiteCache",
                     "BrowserMetrics", "Crashpad", "Cache", "cache")
_GUID_DIR_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


# Chromium 缓存封顶：面板只加载 127.0.0.1 的本地页面，网络缓存留 32MB 足够，
# 压住 Default\Cache 的无限膨胀；媒体缓存同理给 8MB。
CACHE_FLAGS = "--disk-cache-size=33554432 --media-cache-size=8388608"


def _patch_webview_cache_flags():
    """pywebview 把 AdditionalBrowserArguments 写死、没有透传口；给 EdgeChrome 的
    初始化打补丁追加封顶参数。只影响本包内嵌的 runtime，不动 site-packages 文件。"""
    try:
        from webview.platforms import edgechromium as ec
    except Exception:
        return
    if getattr(ec.EdgeChrome, "_dyys_patched", False):
        return
    orig_init = ec.EdgeChrome.__init__

    def patched_init(self, form, window, cache_dir):
        orig_init(self, form, window, cache_dir)
        try:
            props = self.webview.CreationProperties
            props.AdditionalBrowserArguments = (
                (props.AdditionalBrowserArguments or "") + " " + CACHE_FLAGS).strip()
        except Exception as exc:
            log("webview cache flag patch failed: %r" % (exc,))

    ec.EdgeChrome.__init__ = patched_init
    ec.EdgeChrome._dyys_patched = True
    log("webview cache flags on: %s" % CACHE_FLAGS)


def _lp(path):
    """长路径前缀：EBWebView 里的路径很容易撑破 260。"""
    if os.name != "nt":
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\" + path


def _rm(path):
    """永久删除一个文件或目录树；删不掉就老实返回 False（回收站里的条目常被占用/被 ACL 挡）。"""
    p = _lp(path)
    try:
        if os.path.isdir(p) and not os.path.islink(path):
            shutil.rmtree(p, ignore_errors=True)
        else:
            os.remove(p)
    except OSError:
        pass
    return not os.path.exists(p)


def sweep_webview_cache(tag="startup"):
    """清掉 EBWebView 下遗留的缓存目录和 *.tmp，永久删除，绝不进回收站。"""
    root = os.path.join(WEBVIEW_ROOT, "EBWebView")
    if not os.path.isdir(root):
        return 0
    cutoff = time.time() - 180        # 放过刚写出来的，免得跟正在跑的 webview 抢文件
    gone = 0
    for dirpath, dirnames, filenames in os.walk(root):
        # Local Storage 是界面设置的持久化数据库（leveldb 的 *.log 是数据库日志，不是缓存垃圾），整棵跳过
        if "Local Storage" in dirnames:
            dirnames.remove("Local Storage")
        for d in list(dirnames):
            full = os.path.join(dirpath, d)
            if d in _LOOSE_CACHE_DIRS:
                dirnames.remove(d)
                gone += 1 if _rm(full) else 0
            elif _GUID_DIR_RE.match(d.lower()):
                try:
                    if os.path.getmtime(_lp(full)) < cutoff and not os.listdir(_lp(full)):
                        dirnames.remove(d)
                        gone += 1 if _rm(full) else 0
                except OSError:
                    pass
        for f in filenames:
            if not f.lower().endswith((".tmp", ".log")):
                continue
            full = os.path.join(dirpath, f)
            try:
                if os.path.getmtime(_lp(full)) > cutoff:
                    continue
            except OSError:
                continue
            gone += 1 if _rm(full) else 0
    if gone:
        log("webview cache swept (%s): %d items" % (tag, gone))
    return gone


def _recycle_original(meta_path):
    """读 $I 元数据里的原始路径（v2 有 16 字节头 + 路径长度，老格式直接是 UTF-16 尾巴）。"""
    try:
        with open(_lp(meta_path), "rb") as f:
            b = f.read()
    except OSError:
        return ""
    if len(b) < 28:
        return ""
    try:
        if int.from_bytes(b[:8], "little") == 2:
            n = int.from_bytes(b[24:28], "little", signed=True)
            raw = b[28:28 + n * 2]
        else:
            raw = b[24:]
        return raw.decode("utf-16-le", "ignore").rstrip("\x00")
    except ValueError:
        return ""


def purge_recycled(prefixes, tag="exit"):
    """把回收站里原路径落在 prefixes 底下的条目删掉；别的条目一条都不碰。"""
    if os.name != "nt":
        return 0
    want = [os.path.abspath(p).lower().rstrip("\\") + "\\" for p in prefixes]
    gone = 0
    denied = 0
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        binroot = "%s:\\$Recycle.Bin" % letter
        try:
            sids = os.listdir(_lp(binroot))
        except OSError:
            continue                                   # 这个盘没有回收站 / 没权限
        for sid in sids:
            if not sid.startswith("S-"):
                continue
            folder = os.path.join(binroot, sid)
            try:
                names = os.listdir(_lp(folder))
            except OSError:
                continue
            for n in names:
                if not n.startswith("$I"):
                    continue
                meta = os.path.join(folder, n)
                orig = _recycle_original(meta).lower()
                if not orig or not any(orig.startswith(w) for w in want):
                    continue
                if "\\local storage\\" in orig:
                    continue        # 设置数据库的条目不清
                ok = _rm(os.path.join(folder, "$R" + n[2:]))
                gone += 1 if ok else 0
                denied += 0 if ok else 1          # 被拒的记个数，便于事后判断到底清没清
                _rm(meta)
    if gone or denied:
        log("recycle bin purged (%s): %d removed, %d denied" % (tag, gone, denied))
    return gone


def purge_later(delay=20.0):
    """独立小助手：等 WebView2 子进程把自己那批缓存删完（它走 Shell 删除，会落到回收站）再补扫一遍。"""
    log("late purge start (+%ds)" % int(delay))
    time.sleep(delay)
    n = purge_recycled([WEBVIEW_ROOT, _DATA_TEMP], "exit+%ds" % int(delay))
    log("late purge done: %d purged" % n)


def spawn_purge_helper(delay=20.0):
    """派出脱离本进程的 pythow 小助手；本进程可以马上退，不必为了多等 20 秒拖着端口。"""
    try:
        flags = 0x00000008 | 0x08000000          # DETACHED_PROCESS | CREATE_NO_WINDOW
        subprocess.Popen([_PYEXE, _SELF, "--purge-later", str(delay)],
                         cwd=BASE, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("purge helper scheduled (+%.0fs)" % delay)
    except Exception as exc:
        log("purge helper failed: %r" % (exc,))


def cleanup_on_exit():
    """收窗后 webview 子进程还会再抖一两秒，等它收干净先扫两遍；末尾再派个 20 秒后的补扫。"""
    spawn_purge_helper(20.0)
    for delay in (1.0, 2.5):
        time.sleep(delay)
        sweep_webview_cache("exit")
        purge_recycled([WEBVIEW_ROOT, _DATA_TEMP], "exit")


def main():
    if "--purge-later" in sys.argv:                 # 关窗 20 秒后的补扫，独立进程跑完就退
        try:
            purge_later(float(sys.argv[sys.argv.index("--purge-later") + 1]))
        except Exception as exc:
            log("late purge failed: %r" % (exc,))
        return
    # webview 缓存：开窗前扫一遍免得上轮垃圾被 Chromium 再翻一遍，收窗后再扫一遍并清回收站。
    sweep_webview_cache("startup")
    atexit.register(cleanup_on_exit)
    if "--browser" in sys.argv:
        browser()
    else:
        try:
            desktop()
        except Exception as exc:
            log("desktop window failed (%r) - falling back to the browser" % (exc,))
            browser()


if __name__ == "__main__":
    main()