# HANDOFF — Osmo 360 (OQ101) 纯净 Root / ADB 持久化工具

更新时间：2026-12-30（Asia/Shanghai）
当前版本：`1.2.0`
工作区根目录（含空格与中文，命令请加引号）：

```text
/Users/thregren/Library/Mobile Documents/com~apple~CloudDocs/归档/开发/OSMO 360 固件
```

**注意：当前工作区不是 git 仓库**（`git rev-parse` 返回 not a repo）。交接时请整体复制目录或自行 `git init`；不要只复制单个 Python 文件，CLI 还依赖 `tools/osmo_usb_root.py`、`tools/device_deploy.py`、`third_party/osmo360_driver/`。

> ⚠ **设备占用提醒（用户 2026-12-30 20:55 指示）**：相机现在由其它会话使用。除非用户明确允许，**不要运行任何会访问设备的命令**（D1/`osmo_usb_root.py`、`adb`、`status`/`verify`/`install`/`uninstall`、真机拍照测试）。只做本地文件/文档/打包工作。

---

## 1. 产物总览

| 路径（相对工作区根） | 说明 |
|---|---|
| `tools/osmo_adb_persist/osmo_adb_persist.py` | 主机 CLI：`check / status / install / verify / uninstall`，v1.2.0（读取 `VERSION`） |
| `tools/osmo_adb_persist/device/osmo_adb_enable.sh` | 设备端开机自动启用 ADB 脚本；动态选择 USB `fN` 槽位，不硬编码 `f6`；3187 字节，SHA-256 `d75e4d16224d1267ed44e7f2dcedd908a4062899845e2369ce3813905a6fca2c` |
| `tools/osmo_adb_persist/osmo_adb_persist_gui.py` | Codex 更新版 Tkinter GUI（本地化日志、自绘图标按钮）；macOS 打包用，Windows 仅留作源码参考 |
| `tools/osmo_adb_persist/OsmoADBGUI.command` | macOS 源码双击启动器（开发用） |
| `tools/osmo_adb_persist/OsmoADBGUI_windows.bat` | Windows 源码启动器（仅留作开发参考，不打包交付） |
| `tools/osmo_adb_persist/README.md` | 完整文档：原理、设备改动、安装/验证/卸载、审计（第 11 节）、GUI/双端（第 12 节） |
| `tools/osmo_adb_persist/VERSION` | `1.2.0` |
| `dist/OsmoADBPersist.app/` | **已打包的独立 macOS arm64 App**（PyInstaller onefile GUI + 内置 `osmo-adb-cli` + `adb` 37.0.3 + `libusb-1.0.dylib` 1.0.30；不再依赖系统 Python） |
| `dist/OsmoADBPersist-macos-arm64-1.2.0.zip` | 可分发的 macOS App 压缩包（clean copy，ad-hoc 签名有效） |
| `dist/OsmoADBPersist-wrapper-shell.app/` | 旧轻量 `.app` 外壳，仅作历史参考 |
| `tools/osmo_adb_persist/packaging/build_macos_app.sh` | 重建 macOS 独立 App 的脚本（PyInstaller） |
| `work/build/packaging/venv/` + `work/build/packaging/vendor/macos/` | macOS 打包用 PyInstaller venv 与 vendored `adb`/libusb/许可证 |
| `work/build/screenshots/osmo_adb_gui_macos.png` | GUI 界面预览图（1960×1496；因屏幕录制权限被拒，按实际 Tk 布局 + 真实 `status` 输出渲染，不是 OS 原始截图） |
| `work/build/osmo_adb_persist_verify.txt` | 最近一次安装后重启的 `verify` 证据（Linux 设备侧日志 + `uid=0`） |
| `work/build/adb_persist_verify.txt` | 早期手工持久化验证记录（历史） |
| `work/build/screenshots/gui_preview.html` | 生成预览图所用的 HTML 复刻源 |

仓库内依赖（不可漏）：

```text
tools/osmo_usb_root.py           # D1 root 连接 / put / cmd；新增了 Windows libusb DLL 查找分支
tools/device_deploy.py           # osmo_usb_root 导入依赖
third_party/osmo360_driver/      # MIT SDK 固定提交 d5347e2d18c1e953eacdfe8285a4ff68b8f78abf
```

---

## 2. 当前真机状态（交接时实测）

- 相机：DJI Osmo 360 一代（OQ101），原厂 `V01.03.0870 / 10.00.25.29`，USB 连接 macOS 主机。
- 工具已安装并持久化：`tools/osmo_adb_persist/osmo_adb_persist.py verify --wait 10` 返回 `RESULT: PASS`（exit 0）。
- `adb devices -l`：`123456789ABCDEF device usb:... product:qcs8550_oq101 transport_id:...`
- `adb shell id`：`uid=0(root) ...`。
- D1 root 同时可用：`[ok] D1 diagnostic command runs as uid 0`。
- 设备持久文件：
  - `/data/osmo_adb_persist/osmo_adb_enable.sh`（hash 同上）
  - `/data/osmo_adb_persist/backup/init.post_boot_product_post.sh.before`（首次安装前钩子备份）
  - `/data/osmo_adb_persist/adb_autostart.log`、`adbd_stdout.log`
- `/etc/init.post_boot_product_post.sh` 末尾为：

```sh
# osmo_dual_mod_autostart
/bin/sh /data/osmo_dual_mod/prepare.sh restart >/dev/kmsg 2>&1 &

# osmo_adb_persist_autostart
/bin/sh /data/osmo_adb_persist/osmo_adb_enable.sh >/dev/null 2>&1 &
```

（本机同时装有双路 JPEG overlay；ADB 工具本身不依赖它，且卸载时只删除自己的两行，保留其它已有钩子。）

- 设备开机后约 9–10 秒脚本运行：等待配置字符串 `BULK`，解绑 UDC，查找/创建 `ffs.adb` 链接（本机 `f6`），启动 `/sbin/adbd`，重新绑定 UDC；宿主 ADB 约 16–20 秒恢复。
- **不要开启 CPU7**：本机实测 open CPU7 出现掉核并随后重启；该结论与工具无关，但相机有偶发重启现象，ADB 重启后应自动恢复。

---

## 3. 已实现功能

CLI：

- `check`：13 项预检（D1 uid 0、`dji_sys` 哈希、`adbd`/FunctionFS/configfs/8008 脚本/钩子、设备工具 `python3/readlink/pidof/pkill/sha256sum`）。
- `install`：上传 helper、备份钩子、幂等追加、实时激活（可用 `--no-activate`）；`--force` 仅用于显式调试。
- `status`：8 项持久化状态检查（helper/hash/marker/hook 命令行/BULK config/ffs.adb/adbd/UDC）。
- `verify --wait N [--serial S]`：等待 ADB 上线、按 `product:qcs8550_oq101` 自动选设备（多设备歧义时要求 `--serial`）、`adb shell id` 必须为 `uid=0(root)`、再跑 D1 侧 8 项检查；PASS 输出 `RESULT: PASS`。
- `uninstall`：只删自己的两行钩子 + helper/logs（保留 backup 目录），重启生效。
- 环境变量：`OSMO_REPO_ROOT`（找不到依赖时的仓库根覆盖）、`OSMO_ADB_BIN`（host adb 路径）、`OSMO_PYTHON`（GUI 启动器用）。

GUI（v1.2.0）：

- 直接调用上述 CLI，不重写设备逻辑；按钮：`检查环境`、`查看状态`、`安装持久化`、`验证 ADB`（`verify --wait 45`）、`卸载`、`清空日志`。
- 深色日志区按 PASS/FAIL/info/ok 着色；进度条、状态栏退出码；安装/卸载二次确认；关闭时若子进程在跑会确认并终止。
- 启动器：macOS `.command` / `.app`；Windows `.bat`（CRLF），按 `OSMO_PYTHON` → `pyw -3.12/3.13/3.11/3.10` → `pythonw/python` 实际检测 `tkinter` 与版本。
- Windows 分支代码：`osmo_usb_root.py` 查找 `OSMO_LIBUSB`/仓库根/`third_party/osmo360_driver`/`tools`/Python 目录等处的 `libusb-1.0.dll` 并 `os.add_dll_directory`；CLI 查找 Windows adb 常见路径；GUI 在 Windows 用 `Microsoft YaHei UI`/`Consolas`、UTF-8 子进程、`CREATE_NO_WINDOW`。

---

## 4. 已验证 / 未验证

已验证（macOS 主机 + 真机 OQ101）：

- `check` 13/13 PASS；`install` → ADB root 上线；`verify` 8/8 PASS；`adb reboot` 后自动恢复、`verify --wait 90` = `RESULT: PASS`。
- `uninstall` → 重启后 ADB 消失、D1 root 仍可用、无关钩子保留；重装 → 重启后 `verify` 再次 PASS（v1.1.0 审计改动后也重新做过完整循环）。
- GUI：`--smoke-test`、`.command`、`.app` 烟测 exit 0；`OSMO_GUI_SMOKE_RUN=check/status/verify` 真实调用 CLI 全部 exit 0。
- 动态 USB 槽位在本机仍选到 `f6`；脚本能识别已有 `ffs.adb` 链接并跳过重复创建。

**未验证 / 需要 Codex 接着做**：

1. **Windows 仅保留 CLI，不再打包 GUI/exe（项目决定）**：Windows CLI 代码路径（adb 查找、libusb DLL 查找/目录注册）已实现并做静态校验，但尚未在真实 Windows 10/11 + 相机上实机跑通。Windows 首次使用先跑 CLI `check`；不要继续做 Windows exe/GUI 打包（已按用户要求停止）。
2. **Windows WinUSB 驱动绑定还没有自动化**。现状与发现：
   - 原厂 8008 组合明确 `rm os_desc/c*`，实测 gadget `os_desc/use=0`、`qw_sign` 为空；FFS function（`ffs.adb`、`ffs.bulk*`）没有 configfs `os_desc` 子目录。因此相机侧不带 MS OS WinUSB 兼容 ID，Windows 不会自动为这些 vendor-specific 接口加载 WinUSB。
   - Windows 上首次使用大概率需要给相机的 BULK/D1 接口（以及 ADB 接口）绑定 WinUSB/libusbK 类驱动；否则 `osmo_usb_root.py` 的 `claim_interface(4)` 会失败，`adb devices` 也可能看不到设备。
   - 自动化方向：用 libwdi 的 `wdi-simple.exe`（需按接口 ID 传 `-i/--iid`、`-t/--type`，管理员权限）或自带签名的 INF + `pnputil`；libwdi 官方**不发布** wdi-simple.exe 二进制，需要从源码用 VS2022/MSBuild 或 mingw 构建并自签/信任证书，或在文档中引导安装 Zadig 后调用其驱动。也可以在相机侧探索修改 gadget OS 描述符，但当前 FFS configfs 不支持 interface compatible_id，且 Windows 未实测，不建议先走。
   - 这部分用户已明确关注，README 12.4 目前只写了手动前提，尚未实现自动安装脚本。
3. macOS `.app` 未能 ad-hoc 签名：工作区在 iCloud 同步目录，`.app` 目录带 `com.apple.FinderInfo`/`com.apple.fileprovider.*`，`codesign` 报 `resource fork, Finder information, or similar detritus not allowed`。本地 `open`/直接可执行已成功；若需分发到别的 Mac，把 `.app` 拷到非 iCloud 路径、`xattr -cr` 后再 `codesign --force --deep --sign -`，或在发布时用 Developer ID 签名/公证。
4. GUI 的真机视觉截图受 TCC 屏幕录制权限阻止；现有 PNG 是 HTML 复刻预览（参数真实）。若需要真实截图，在授予屏幕录制权限的终端里运行 GUI 后用 `screencapture -l <windowid>` 或人工截图替换。
5. 可选改进：GUI 的 `verify --wait 45` 可调到输入框可配置；GUI 安装后自动提示重启（目前提示用户手动重启）；macOS 打包已做（见下节），Windows only CLI。

---

## 5. 快速自检命令（给下一位开发者）

```sh
cd "/Users/thregren/Library/Mobile Documents/com~apple~CloudDocs/归档/开发/OSMO 360 固件"
PY=/Users/thregren/.local/bin/python3.12
TOOL=tools/osmo_adb_persist/osmo_adb_persist.py

$PY $TOOL --version                 # 1.2.0
$PY $TOOL check                     # 13 项预检
$PY $TOOL status                    # 8 项持久化状态
$PY $TOOL verify --wait 20          # 端到端，期望 RESULT: PASS
$PY $TOOL install --no-activate     # 只写文件/钩子，不立刻切 USB
$PY $TOOL uninstall                 # 重启后生效；勿在未确认连接时误跑
```

GUI 自检（不弹窗交互，流程结束自动退出）：

```sh
OSMO_GUI_SMOKE_TEST=1 $PY tools/osmo_adb_persist/osmo_adb_persist_gui.py
OSMO_GUI_SMOKE_RUN=check  $PY tools/osmo_adb_persist/osmo_adb_persist_gui.py
OSMO_GUI_SMOKE_RUN=status $PY tools/osmo_adb_persist/osmo_adb_persist_gui.py
OSMO_GUI_SMOKE_RUN=verify $PY tools/osmo_adb_persist/osmo_adb_persist_gui.py
```

实际 GUI 启动：

```sh
# macOS
open tools/osmo_adb_persist/OsmoADBGUI.command
open dist/OsmoADBPersist.app
# Windows（在 Windows 上）
tools\osmo_adb_persist\OsmoADBGUI_windows.bat
```

文档/预览图：

```text
tools/osmo_adb_persist/README.md
work/build/screenshots/osmo_adb_gui_macos.png
```

---

## 6. 关键设计约束（改动前先读）

- 不要改相机 VID/PID `2ca3:0025` 或配置字符串 `BULK`；不要删除/重排 `f1..f5`，否则 D1 root 与厂商 USB 策略会失效。
- 只追加一个空闲功能槽位给 `ffs.adb`；不要 `rm -f f6` 写死槽位（v1.1.0 已修为动态）。
- 钩子只追加本工具两行；不要覆盖 `/etc/init.post_boot_product_post.sh` 里的其它钩子（本机有 `osmo_dual_mod_autostart`）。
- 设备端 helper 的 SHA-256 必须与 host `device/osmo_adb_enable.sh` 一致；`verify` 会校验，改脚本后需重新 `install` 并重启验证。
- host CLI 的 `EXPECTED_SYS_SHA` 锁死 `V01.03.0870` 的 `/usr/bin/dji_sys`；其它固件默认拒绝，除非显式 `--force`（不建议）。
- 不要在未验证的情况下把 CLI 常量/默认路径改成别的固件路径；先过 README 第 11 节的假设清单。
- D1 引导依赖上游 SDK 的 interface 4、`/dev/shm/osmo_put.b64`、`/blackbox/export_tmp`、500 字节 ASCII 命令限制；改动这些会影响整个安装路径。
- 相机偶尔会重启；重启后 ADB 应在 ~20 秒内自动恢复。若 `adb devices` 为空先查 `/data/osmo_adb_persist/adb_autostart.log` 与 `verify --wait 90`。


---

## 7. 打包记录（2026-12-30，v1.2.0）

### 7.1 macOS（已完成）

- 使用 `work/build/packaging/venv` 中的 PyInstaller 6.22.3 与 `/Users/thregren/.local/bin/python3.12`。
- 先构建 CLI helper（onefile console，`--collect-submodules osmo360_camera`，带 VERSION、device/osmo_adb_enable.sh、libusb-1.0.dylib），再构建 GUI（onefile windowed .app），把 `osmo-adb-cli` 和 `adb` 复制进 `Contents/MacOS`，补丁 Info.plist 为 v1.2.0，把 platform-tools/libusb 许可证放进 `Contents/Resources/licenses/`。
- 在 `/tmp` 干净副本上 `xattr -cr` + `codesign --force --deep --sign -` → `codesign --verify --deep --strict` 通过（工作区 iCloud 目录的 xattr 会导致直接校验报 FinderInfo，zip 是干净分发件）。
- 产物：
  - `dist/OsmoADBPersist.app`（约 41 MB，arm64）
  - `dist/OsmoADBPersist-macos-arm64-1.2.0.zip`（约 29 MB）
  - 重建脚本：`tools/osmo_adb_persist/packaging/build_macos_app.sh`
- 停止设备测试前的打包验证：
  - 打包 App 的 `OSMO_GUI_SMOKE_TEST=1`、`OSMO_GUI_SMOKE_RUN=status`、`OSMO_GUI_SMOKE_RUN=check`、`OSMO_GUI_SMOKE_RUN=verify` 全部 exit 0。
  - 打包内 `osmo-adb-cli verify --wait 10` 返回 `RESULT: PASS`。
  - 从 zip 解压出的 App `codesign --verify --deep --strict` 通过，`SMOKE_TEST` 与 `SMOKE_RUN=verify` exit 0。
- 冻结模式适配（已落地）：
  - CLI：`FROZEN = bool(getattr(sys, "frozen", False))`；冻结时 `REPO=Path(sys._MEIPASS)`，资源从 `_MEIPASS` 读取（`device/osmo_adb_enable.sh`、`VERSION`），不做源码依赖存在性检查；install 提示命令在冻结模式只显示 `... verify --wait 90`。
  - GUI：`FROZEN` 时用 `bundled_cli_path()` 找同目录 `osmo-adb-cli(.exe)`，不再用 `sys.executable` 重启 GUI；`cwd=None`。
  - `tools/osmo_usb_root.py`：macOS 优先查 `_MEIPASS/libusb-1.0.dylib` 再查可执行文件同目录、Homebrew；Windows 优先查 `OSMO_LIBUSB` → `_MEIPASS/libusb-1.0.dll` → 可执行文件同目录 → 仓库/工具/Python 目录。
  - CLI `adb_binary()`：冻结模式优先查可执行文件同目录和 `_MEIPASS` 的 `adb`/`adb.exe`。

### 7.2 Windows（已停止）

- 尝试 1：Docker 镜像 `batonogov/pyinstaller-windows:latest`（amd64，经 OrbStack/QEMU 在 Apple Silicon 上运行 Wine 11.4）→ Wine 在 `ntdll` 报 `anon_mmap_fixed` 断言、进程崩溃，无法执行 Windows Python。
- 尝试 2：macOS 本机 Rosetta 下运行 Gcenx Wine Staging 11.23（x86_64）+ 下载 Windows Python 3.12.10 installer；`/layout` 成功解出 MSI，但 silent install 在 Wine 下只解出 `python312.dll` 后失败（缺 payload），PyInstaller/Python 未安装完成。
- 用户决定：**停止 Windows 打包，Windows 只保留 CLI**。相关下载、Wine 前缀、Docker 镜像已清理；没有生成 Windows exe 交付物。若未来要做，建议在真实 Windows 机器/Windows CI 上用 PyInstaller 6.x 构建，或先完成 Windows Python 在 Wine 的完整安装。
- 仍待解决（与打包无关）：Windows 首次使用 CLI 需给相机接口绑定 WinUSB 驱动；原厂 8008 无 MS OS WinUSB 描述符（`os_desc/use=0`，FFS 函数无 os_desc），所以目前无法靠相机描述符自动绑定。可考虑 libwdi `wdi-simple.exe`（自建/可信发布，管理员，`-i/--iid` + `-t/--type`）或 Zadig 手动绑定。
