# 东岳游隼-Basalt 便携版

自包含的 Basalt 推理引擎 + 启动器，解压即用，不装 Python、不依赖系统环境。

- 引擎：Basalt v0.11.0（Windows x64，含 CUDA 13 运行库 DLL，无需另装 CUDA）
- 解释器：包内 `runtime\python`（Python 3.12.9，已装好 numpy / pywebview / pillow 等依赖）
- 启动器：`launcher\`（东岳游隼风格面板，端口 9101）
- 模型：**不随包**（单个 .basalt 动辄几十 GB），放 `models\` 或另指定目录

## 怎么启动

双击 `launcher\启动.vbs`（无命令窗口）。也可以用桌面快捷方式，或 `launcher\启动.bat`（排错时看控制台）。

## 目录

```
DYYS-Basalt-Portable\
  bin\           basalt.exe + CUDA 13 运行库 DLL（cublas / cublasLt / cudart / nvrtc）
  serve\         服务层（OpenAI 兼容 /v1、监控面板、日志）
  tools\ data\ docs\
  runtime\python\  内置 Python 3.12.9 + 依赖
  launcher\      启动器本体（面板、档案、预设、日志），启动入口 启动.vbs / 启动.bat
  models\        首次启动自动建，放 .basalt 的地方
```

## 模型

启动器「模型」页扫描的目录由 `launcher\config.json` 的 `models_dir` 决定，默认指向这台机器上已有的模型目录；目录不存在时自动回退到包内 `models\`。

换机器时两种做法：把 .basalt 拷进 `models\`，或在「模型」页点「添加模型」选目录建档。

## 换机器 / 拷 U 盘

整个文件夹拷过去就能用，路径变了不影响：interpreters、引擎、启动器全部走相对路径，模型路径按 `models\` 兜底解析。目标机要求：Windows 10/11 x64、NVIDIA 驱动（CUDA 12/13 级别）、WebView2 运行时（Win10 2004+ 与 Win11 自带，老系统装一次 Evergreen 运行时即可）。

## 更新引擎

侧栏「检查更新」→ 从 GitHub Release 下载官方 windows-x64 包 → 解压到同级目录 → 自动迁移 `launcher\` 和 `runtime\` → 补 CUDA DLL → 试跑 `basalt --version` 通过才切换，失败不动现场，旧包保留可回滚。

官方 0.7.2 起不再自带 CUDA 库，更新器会自动从上一个包把 6 个 DLL 补进新包的 `bin\`。

## 已验证

- 内置 Python 拉起 `basalt serve --python runtime\python\python.exe`，单卡 GPU0 / 128K / KV int8 加载 46 秒就绪，`/v1/chat/completions` 正常
- 退出后端口 8080 释放干净，不残留进程
## 获取模型（内置下载器）

模型页「扫描」旁边有「获取模型」：点开后列出 `docs\models\models.json` 里引擎支持的全部模型（Qwen3.8-Flash-Next、DeepSeek-V4.1-Flash、Qwen3.8-27B、Qwen4-35B-A3B、Hy4-flash、Inkling-2-Mini、Gemma 4、ERNIE 5.5、GLM-5.3-Flash 等），每个模型下列出它 Hugging Face 仓库里的所有 `.basalt` 量化包和体积。

点某个包的「下载」→ 选保存目录 → 后台下载，进度条显示百分比、已下/总大小和速度。下到一半想停就点那一行红色的「取消」（约 0.1 秒断开，不用等超时），已下的 `.part` 会留着，同一个文件再点下载从断点续传，下完自动改名成正式文件，然后点「扫描」就能建档。保存目录记在 `config.json` 的 `dl_dir`，下次默认用它。下载站点默认走 huggingface.co，不通会自动换 hf-mirror.com，也可以在 `config.json` 里加 `"hf_endpoint": "https://hf-mirror.com"` 固定。

## 常见问题

双击 `启动 Basalt.vbs` 弹「Windows Script Host 脚本错误 / 行 6 / 字符 46 / 无效字符 / 800A0408」：这是 v0.7.2 首批附件里的 `.vbs` 存成了 UTF-8 无 BOM，中文被系统按 GBK 读成乱码导致解析失败。2026-12-10 起附件已重新上传为 UTF-16 LE 编码，重新下载即可；已下载旧包的，直接双击 `launcher\启动.bat` 也能正常启动。
