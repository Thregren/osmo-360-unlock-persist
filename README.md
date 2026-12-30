# OSMO 360 解锁持久化工具

DJI Osmo 360 一代（OQ101）原厂固件 `V01.03.0870 / 10.00.25.29` 的纯净 Root / ADB 持久化工具。

它只做一件事：从原厂自带的 USB BULK / D1 root 诊断接口出发，在 `/data` 放置一个开机脚本，并在原厂 `/etc/init.post_boot_product_post.sh` 末尾追加启动项；每次启动自动把 `ffs.adb` 挂到原厂 `8008 BULK` USB 组合里（作为额外功能，不改变原有接口顺序），从而得到**开机自动可用的 root ADB**，同时保留 D1 root。

- 不修改 `/system`、bootloader、AVB 或 DJI 签名。
- 不需要刷未签名固件，不依赖其它魔改 overlay。
- 只支持 **OQ101 原厂 `V01.03.0870 / 10.00.25.29`**（预检会校验 `/usr/bin/dji_sys` 的 SHA-256）。
- macOS：已提供**独立打包的 App**（arm64）+ 可分发 zip。
- Windows：按项目决定**只保留 CLI**，不提供 exe/GUI 打包产物（源码里的 Tk GUI 仅留作开发参考）。

---

## 直接运行（macOS，推荐）

**环境要求**：Apple Silicon Mac（arm64），macOS 12 或更新；相机为上述原厂固件，开机、USB 连接主机、处于 360° 视频/普通拍摄模式且不录制，关闭 DJI Mimo / DJI Studio。

### 方式 A：直接运行仓库里的 App

```sh
cd "<repo-root>"
open dist/OsmoADBPersist.app
```

也可以双击 `dist/OsmoADBPersist.app`。

### 方式 B：使用可分发 zip（GitHub Release 附件）

可分发 zip 作为 Release 附件托管（仓库页面右侧 Releases → v1.2.0）：

<https://github.com/Thregren/osmo-360-unlock-persist/releases/download/v1.2.0/OsmoADBPersist-macos-arm64-1.2.0.zip>

```sh
curl -L -o /tmp/OsmoADBPersist-macos-arm64-1.2.0.zip \
  https://github.com/Thregren/osmo-360-unlock-persist/releases/download/v1.2.0/OsmoADBPersist-macos-arm64-1.2.0.zip
unzip /tmp/OsmoADBPersist-macos-arm64-1.2.0.zip -d /tmp/osmo-adb-persist
open /tmp/osmo-adb-persist/OsmoADBPersist.app
```

zip 的 SHA-256 见 `checksums/SHA256SUMS.txt`。

- App 是 **arm64**（Apple Silicon）版本；Intel Mac 需要从源码重建 x86_64 版本。
- App 与 zip 已做 ad-hoc 签名（`codesign --verify --deep --strict` 通过）。若从网络下载后被 Gatekeeper 拦截，右键 App → 打开，或在终端执行 `xattr -dr com.apple.quarantine <path>/OsmoADBPersist.app` 后再打开。
- 打包 App **自包含**：GUI、`osmo-adb-cli` helper、Android `adb` 37.0.3、`libusb-1.0.dylib` 1.0.30 都在 App 内，运行不依赖系统 Python 或 Homebrew。

### App 里的操作顺序

1. 点击 **检查环境**（`check`）：确认 D1 root、固件哈希与设备端依赖全部通过。
2. 点击 **安装持久化**（`install`）：确认对话框后上传脚本、追加启动项；期间 USB 会重新枚举约几秒。
3. 等约 10 秒后点击 **验证 ADB**（`verify --wait 45`）：确认 ADB root 上线、D1 侧 8 项持久化检查通过。
4. `adb reboot` 或手动重启相机；约 16–20 秒后 ADB 自动恢复，再点击 **验证 ADB**，看到 `RESULT: PASS` 即完成持久化验证。
5. 需要回滚时点击 **卸载**（`uninstall`）并重启相机；ADB 消失，恢复原厂 8008 BULK，D1 root 仍在。

日志区会实时显示 CLI 输出，并将 `[PASS]`、`[FAIL]`、`[info]` 等用不同颜色标记。

---

## 命令行使用

### macOS / Linux（源码模式）

需要 Python 3.10+、`libusb`、`adb`（在 PATH 或设置 `OSMO_ADB_BIN`）。

```sh
cd "<repo-root>"
PY=python3.12          # 需要 >= 3.10
TOOL=tools/osmo_adb_persist/osmo_adb_persist.py

$PY $TOOL check
$PY $TOOL install
$PY $TOOL verify --wait 90
$PY $TOOL status
$PY $TOOL uninstall     # 重启后生效，恢复原厂 8008 BULK
```

环境变量：

- `OSMO_REPO_ROOT`：把工具复制到别处时指定依赖仓库根目录。
- `OSMO_ADB_BIN`：指定宿主 `adb` 可执行文件。
- `OSMO_LIBUSB`：Windows 下指定 `libusb-1.0.dll`。

### Windows（仅 CLI）

Windows 不提供打包 exe/GUI，使用源码 CLI：

```bat
cd "<repo-root>"
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py check
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py install
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py verify --wait 90
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py status
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py uninstall
```

Windows 前提与限制（详见 [tools/osmo_adb_persist/README.md](tools/osmo_adb_persist/README.md) 第 12.4 节）：

- Python 3.10+ 64 位（CLI 不需要 tkinter）。
- `adb.exe` 在 PATH 或设置 `OSMO_ADB_BIN`。
- 64 位 `libusb-1.0.dll`：放到工具/仓库/Python 目录，或设置 `OSMO_LIBUSB`。
- 需要给相机的 BULK/D1 接口绑定 WinUSB 类驱动（可用 Zadig 等）；原厂 8008 没有 MS OS WinUSB 描述符，**首次绑定目前需手动完成**，尚未自动化。
- Windows 路径尚未在真实 Windows + 相机上实机验证；首次使用请先运行 `check` 并保留输出。

---

## 仓库结构

```text
.
├── README.md                                  # 本文件（启动与使用说明）
├── LICENSE                                    # 本工具 MIT 许可
├── THIRD_PARTY_NOTICES.md                     # 第三方组件许可说明
├── VERSION                                    # 1.2.0
├── dist/
│   └── OsmoADBPersist.app/                    # macOS arm64 独立 App（已打包，可直接运行）
│                                               # 可分发 zip 见 GitHub Release v1.2.0 附件
├── docs/
│   └── HANDOFF.md                             # 开发交接记录与已知问题
├── tools/
│   ├── osmo_usb_root.py                       # D1 root 传输/上传实现
│   ├── device_deploy.py                       # osmo_usb_root 依赖
│   └── osmo_adb_persist/
│       ├── README.md                          # 完整技术文档（原理/改动文件/审计/GUI/双端）
│       ├── VERSION
│       ├── osmo_adb_persist.py                # 主机 CLI
│       ├── osmo_adb_persist_gui.py            # Tkinter GUI（macOS 打包使用；Windows 仅源码参考）
│       ├── OsmoADBGUI.command                 # macOS 源码启动器（开发用）
│       ├── OsmoADBGUI_windows.bat             # Windows 源码启动器（仅开发参考）
│       ├── device/osmo_adb_enable.sh          # 设备端开机启用 ADB 脚本
│       └── packaging/
│           ├── build_macos_app.sh             # macOS App 重建脚本
│           └── vendor/macos/                  # 打包用 libusb / 许可证（adb 缺失时脚本自动下载）
├── third_party/osmo360_driver/                # MIT 上游 USB SDK（固定提交子集）
└── checksums/SHA256SUMS.txt                   # 关键交付物 SHA-256
```

---

## 验证步骤

```sh
# 1) 预检（13 项）
python3.12 tools/osmo_adb_persist/osmo_adb_persist.py check

# 2) 安装并激活
python3.12 tools/osmo_adb_persist/osmo_adb_persist.py install
sleep 10
adb devices -l
adb shell id          # 应显示 uid=0(root)

# 3) 重启持久化验证
adb reboot
python3.12 tools/osmo_adb_persist/osmo_adb_persist.py verify --wait 90
# 期望最后一行：RESULT: PASS

# 4) 状态检查
python3.12 tools/osmo_adb_persist/osmo_adb_persist.py status
```

说明：若相机同时装有双路 JPEG 等其它 overlay，`tools/osmo_usb_root.py status` 里的 overlay 项才可能通过；**纯净机请以本工具自己的 `check/status/verify` 为准**。`verify` 会启动/等待 ADB 并访问相机，设备被其它会话占用时不要运行。

设备端持久改动只有：

- `/data/osmo_adb_persist/osmo_adb_enable.sh`（开机脚本）
- `/data/osmo_adb_persist/backup/init.post_boot_product_post.sh.before`（首次安装前备份）
- `/etc/init.post_boot_product_post.sh` 末尾追加两行（本工具专属 marker + 启动命令）

运行时才会出现：`/sys/kernel/config/usb_gadget/g1/configs/c.1/fN -> functions/ffs.adb`（动态槽位，本机为 `f6`）、`adbd` 进程；重启会重建。卸载只删自己的两行，不会动其它已有钩子。

---

## 从源码重建 macOS App

```sh
cd "<repo-root>"
python3.12 -m venv work/build/packaging/venv
work/build/packaging/venv/bin/pip install pyinstaller==6.22.3
PYI_VENV="$PWD/work/build/packaging/venv" bash tools/osmo_adb_persist/packaging/build_macos_app.sh
```

- 脚本会构建独立的 GUI `.app` 与内置 CLI helper，并把 `adb` / `libusb` / 版本信息 / 许可证放入 App，输出到 `dist/`。
- 仓库已提供 `tools/osmo_adb_persist/packaging/vendor/macos/libusb-1.0.dylib` 与许可证；`adb` 若不在 vendor 目录，脚本会自动从 Google platform-tools 下载并裁成 arm64。
- Windows `exe` 打包已按项目决定停止，不再提供构建脚本。

---

## 已知边界

- **固件锁定**：只针对 OQ101 原厂 `V01.03.0870 / 10.00.25.29`；`check` 会校验 `/usr/bin/dji_sys` 哈希，其它固件默认拒绝。
- **不是 bootloader 解锁**：不绕过 AVB、不伪造 DJI 签名、不提供可刷写的签名固件。
- **ADB 持久化基于启动钩子**：依赖 `/data`、`/etc` 为可写 overlay，且 `/etc/init.post_boot_product_post.sh` 在启动时执行；OTA 或恢复出厂可能覆盖，需重新安装。
- **仅 USB ADB**：不配置无线 ADB；D1 引导依赖上游 SDK 的 USB BULK 接口与固定固件协议。
- **macOS App 为 arm64**；Intel Mac 需自行重建。
- **Windows 只保留 CLI**：没有 exe/GUI 产物；CLI 尚未在真实 Windows + 相机上实测，WinUSB 驱动绑定需手动完成。
- 设备端脚本对 USB 功能槽位、UDC 名做了动态处理，但 gadget 路径 `g1`、配置字符串 `BULK`、`ffs.adb`、`/sbin/adbd` 等仍是本固件契约，已写入完整文档的假设清单。

---

## 文档与许可

- 完整技术文档：[tools/osmo_adb_persist/README.md](tools/osmo_adb_persist/README.md)
- 交接记录/未完成项：[docs/HANDOFF.md](docs/HANDOFF.md)
- 第三方许可：[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- 本工具代码许可：[LICENSE](LICENSE)（MIT）
- 校验和：[checksums/SHA256SUMS.txt](checksums/SHA256SUMS.txt)

上游 SDK 为 MIT（`third_party/osmo360_driver/LICENSE`）；打包 App 内含 Android platform-tools `adb`（Apache-2.0）和 `libusb`（LGPL-2.1），许可证副本见 `tools/osmo_adb_persist/packaging/vendor/macos/`。
