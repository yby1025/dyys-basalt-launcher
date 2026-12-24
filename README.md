# Basalt 便携版

给 Basalt 推理引擎配的 Windows 本地控制面板：启动器 + 引擎 + Python 运行时，一个文件夹拷走就能用，
目标机器**不需要装 Python，也不需要装 Basalt**。

界面与「[东岳游隼-Strata-快速启动器](https://github.com/yby1025/dyys-strata-launcher)」同一套骨架，
只是换成 Basalt 的模型格式与参数体系。

![启动器面板](docs/screenshots/panel.png)

## 下载

到 [Releases](../../releases) 拿 `DYYS-Basalt-Portable-v0.11.0.zip`（对应上游引擎 **Basalt v0.11.0**），解压到任意目录
（**别放 C 盘**，包内会写 `launcher\data\`、`runtime\`、`models\`），双击 `launcher\启动.vbs` 或桌面快捷方式就能开。

第一次打开会自己建模型目录、铺好 WebView2 数据目录，不往 `%APPDATA%` 里塞东西。
包里附了一份 [`README-便携版.md`](README-便携版.md)（目录结构、换机器、引擎更新），内容与本仓库同文件一致。

## 首次使用

1. 双击 `launcher\启动.vbs`（或带图标的快捷方式）。**没有向导**，窗口直接进「模型」页；
   `launcher\启动.bat` 是排错用的，会带一个控制台窗口，报错能直接看到。
2. 模型页顶上「添加模型」：点「选择目录…」挑放 `.basalt` 的目录 → 点「扫描」→ 点一个候选 → 「添加这个模型」。
   档案写进 `profiles\<名字>.json`，刷新后出现在模型卡列表里。
3. 到「显卡」页点选要用的卡（第一张是主卡），多卡可以选 `peer / split / tensor / pool` 模式和份额。
4. 「参数」页按模型家族只列合法项（上下文、KV 精度、显存/内存保留、专家缓存、spec 投机、drafter、ple-io、并发、视觉）。
5. 回模型页点「启动模型」。服务起来后 `http://127.0.0.1:<端口>/` 是聊天页，OpenAI 兼容接口在 `/v1/chat/completions`，
   Anthropic 兼容接口也在。启动器会自动切到「Basalt 面板」并内嵌这个页面。

模型卡右上角的 `×`：点一下变「确认删除」，4 秒内再点一次才真删 —— **只删档案，不动 `.basalt` 文件**；正在跑的那个会拒绝删除。

## 没有模型？在启动器里直接下

「添加模型」那行的「获取模型」，会列出引擎支持的模型（Qwen4-35B-A3B、Qwen3.8-Flash-Next、DeepSeek-V4.1-Flash、
Qwen3.8-27B、Hy4-flash、Inkling-2-Mini、Gemma 4、ERNIE-5.5-Flash、GLM-5.3-Flash 等），
每个模型下列出它 Hugging Face 仓库里的 `.basalt` 量化包和体积。

![获取模型](docs/screenshots/getmodel.png)

- **单个下**：点某一行右边的「下载」；**整包下**：点仓库标题右边的「整包下载」，排成队列顺序下完。
- **第一次下载弹系统对话框选保存目录**，选过的记进 `config.json` 的 `dl_dir`，下完点「扫描」就能建档。
- **断点续传**：取消或断网会留下 `.part`，同一个文件再点「下载」接着下，下完自动改成正式文件名。
- **取消**：正在下的行按钮变红色「取消」，点一下约 0.1 秒断开（不是等 30 秒超时）；排队中的行是「取消排队」；
  面板顶上的「取消下载」一次清掉当前任务和整个队列。已下的 `.part` 保留，随时能续。
- 站点默认 `huggingface.co`，连不上自动换 `hf-mirror.com`；也可以在 `config.json` 里写
  `"hf_endpoint": "https://hf-mirror.com"` 固定。

## 页面一览

| 页 | 功能 |
|---|---|
| 01 模型 | 选目录 → 扫描 `*.basalt` 单文件 → 一键建档；删档不删模型文件 |
| 02 显卡 | 点选/排序显卡（第一张是主卡）；`--gpu-mode`：peer / split / tensor / pool，份额 `--gpu-share` |
| 03 参数 | 按模型家族只列合法项；改动存浏览器，启动时折成 `runtime\config-<id>.json` |
| 04 预设 | 模型 + 显卡顺序/模式 + 全部参数 + 端口，一键复现；存 `presets.json` |
| 05 日志 | `basalt.exe serve` 的实时输出 |
| 07 Basalt 面板 | 内嵌 `http://127.0.0.1:<端口>/` 聊天页，就绪后自动切入 |

## 引擎更新

左下「检查更新」→ 读 `api.github.com/repos/jesdga95/basalt/releases/latest` → 比版本号 → 一键升级。

- **不自动安装**：每次打开静默检查一次，有新版本只在按钮上点亮小圆点（弹窗里能关掉静默检查）。
- **流程**：下载官方 `basalt-vX.Y.Z-windows-x64.zip` → 解到同级目录 → 把 `launcher/`（档案、预设、config.json、主题）
  迁过去 → 补齐运行库 → 试跑 `--version` → 改桌面快捷方式 → 点「重启启动器」切过去。
- **模型不动**，`.basalt` 文件独立于引擎包，不用重下。
- **失败不动现场**：新包引擎起不来就报错停下，旧包和快捷方式都不改；旧包原样留着，快捷方式指回去就能回滚。
- **镜像**：GitHub 直连慢就在弹窗里填前缀，例如 `https://gh-proxy.com/`。

实测（v0.7.1 → v0.7.2）：下载 76 MB 到完成约 20 秒。**v0.7.2 起官方包不再自带 CUDA 运行库**，
更新器会自动把旧包 `bin\` 里 `cudart / cuBLAS / nvrtc` 等 6 个 DLL 补进新包，
否则 `basalt.exe` 直接 `0xC0000135`（缺 DLL）起不来。换机器或旧包不在时，得自己装 CUDA 13 运行库并加进 PATH。

## 自己跑源码

启动器是纯标准库 + pywebview + Pillow，没有打包步骤：

```bash
pip install -r requirements.txt
python launcher.py            # 桌面窗口
python launcher.py --browser  # 浏览器模式，面板在 http://127.0.0.1:9101/
```

目录约定：`launcher.py` 旁边要能见到引擎包（`..\bin\basalt.exe`、`..\runtime\python`），
`data\`、`profiles\`、`runtime\`、`models\` 都是运行时生成、不进 git（见 `.gitignore`）。

## 与 Strata 版的差异

- 模型是 `.basalt` 单文件（引擎/词表/模板/草稿/视觉全在里面），没有 prepare/adapt/专家表环节。
- 参数不走命令行拼装，直接生成官方 `basalt_config.json`（version 2：models / engine / server 三块）。
- 多卡从 `--layer-split` 换成 `--gpu-mode` + `--gpu-share`。
- 没有签名 feed 一键更新（Basalt 无此机制，更新 = 换包）。
- 接管/防双开按 `/health` 的 `service=="basalt"` + `model==档案id` 验明正身，不会误认 Strata 的服务。

## 关于回收站里的缓存文件

早期版本会往回收站里丢大量 WebView2 缓存文件，越积越多；新版本已修复 —— 缓存改由启动器直接删除（不进回收站），
界面设置也存到固定目录，退出时还会把本包 `data\webview`、`data\temp` 下的回收站残留一并清掉，其它条目一概不碰。

## 说明

- 启动器代码（`launcher.py`、`splash.py`、`updater.py`、`web/` 里为它写的资源与文档）：
  PolyForm Noncommercial 1.0.0，见 [LICENSE](LICENSE)。
- 上游引擎 Basalt 是独立项目，MIT，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 便携包里带着引擎二进制和 Python 运行时，都是各自的许可证；分发时请保留随包的许可文件。
- 反馈/建议：12008446@qq.com