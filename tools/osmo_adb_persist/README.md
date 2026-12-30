# Osmo 360（OQ101）纯净 Root / ADB 持久化工具

版本：`1.2.0`（含 macOS / Windows 双端 GUI）
适用固件：DJI Osmo 360 一代（OQ101）原厂 `V01.03.0870 / 10.00.25.29`
D1 引导依赖：`hammersmithg1/osmo360_driver`，固定提交 `d5347e2d18c1e953eacdfe8285a4ff68b8f78abf`（MIT）

本工具只解决一件事：**在一台没有装任何魔改 overlay 的纯净 OQ101 上，从原厂自带的 D1 root 诊断通道出发，把“开机自动可用的 root ADB”持久化下来。**

它不会安装双路 JPEG 魔改，不修改 `/system`，不触碰 bootloader、AVB 或 DJI 签名，也不依赖 `osmo_dual_mod` 的任何文件。

---

## 1. 结果预览

安装并重启后：

```sh
$ adb devices -l
123456789ABCDEF   device usb:2097152X product:qcs8550_oq101 transport_id:2

$ adb shell id
uid=0(root) gid=0(root) groups=0(root),1004,1007,1011,1015(sdcard),1028,3001,3002,3003(inet),3006
```

同时原来的 D1 root 仍然可用：

```sh
$ python3.12 tools/osmo_usb_root.py check
[ok] D1 diagnostic command runs as uid 0
[PASS] product is OQ101-like camera reply (USB open)
```

也就是说：**USB 复合设备同时保留原厂 8008 BULK/D1 接口，并额外暴露一个 root ADB 接口。**

---

## GUI 快速开始（macOS / Windows）

GUI 是现有 CLI 的薄封装：按钮直接调用 `osmo_adb_persist.py check/status/install/verify/uninstall`，输出实时显示在窗口日志区，不重新实现任何设备逻辑。

- **macOS（已打包，推荐）**：双击 `dist/OsmoADBPersist.app`。这是重新打包的独立 arm64 `.app`（PyInstaller 6.22.3，onefile GUI），内置 `osmo-adb-cli`、`adb` 37.0.3 和 `libusb-1.0.dylib`，运行 GUI 不需要系统 Python。可直接分发 `dist/OsmoADBPersist-macos-arm64-1.2.0.zip`。
- **macOS（源码启动，开发用）**：`tools/osmo_adb_persist/OsmoADBGUI.command`，要求 Python ≥ 3.10 + tkinter（本工作区 `/Users/thregren/.local/bin/python3.12` 已满足；其他机器可 `brew install python@3.12 python-tk@3.12`，或设置 `OSMO_PYTHON`）。
- **Windows**：按项目决定**不再打包 Windows GUI/exe，Windows 仅保留 CLI**（`tools/osmo_adb_persist/osmo_adb_persist.py`）。Windows CLI 需要 Python ≥ 3.10、`adb.exe`、64 位 `libusb-1.0.dll` 和 WinUSB 驱动；源码里的 `OsmoADBGUI_windows.bat`/`osmo_adb_persist_gui.py` 仍保留作为开发参考，但不是交付的 Windows 程序。详见第 12.4 / 12.6 节。
- **按钮**：`检查环境`、`查看状态`、`安装持久化`、`验证 ADB`（等价 `verify --wait 45`）、`卸载`、`清空日志`。安装/卸载有二次确认，操作进行中按钮禁用并显示进度条。
- **GUI 版本**：`v1.2.0`（界面已由 Codex 更新并重新打包）。

---

## 2. 适用范围与前提

**目标设备**

- DJI Osmo 360 一代，机型代码 OQ101。
- 原厂固件 `V01.03.0870 / 10.00.25.29`，`/usr/bin/dji_sys` SHA-256：
  `f2fc2a40b8c10b0d1a8289089bb0ab6700372fa062404f44c3dcac00ad513029`
- 工具 `check` 会校验上述哈希；其他固件版本默认拒绝安装。

**主机环境**

- macOS 或 Linux。本工作区实测主机为 macOS；工具按 `OSMO_ADB_BIN` 环境变量 → `PATH` → `/opt/homebrew/bin/adb` → `/usr/local/bin/adb` → `/opt/local/bin/adb` 的顺序查找 `adb`（不再硬编码单一绝对路径）。
- Python 3.10+。本机默认 `python3` 可能低于 3.10；本工作区可用 `/Users/thregren/.local/bin/python3.12`，文档中的 `$PY` 可替换为任意满足版本要求的解释器。
- `libusb`（`brew install libusb` 或系统包）。
- 仓库中已存在以下依赖（工具启动时若找不到会直接报错并提示设置 `OSMO_REPO_ROOT`）：
  - `tools/osmo_usb_root.py`（D1 root 连接、上传、命令执行）
  - `tools/device_deploy.py`
  - `third_party/osmo360_driver/`（固定提交的 MIT 上游 SDK 子集）

**相机状态**

- 相机开机、电量充足（建议 USB 供电）、USB 数据线连接主机。
- 相机处于可枚举 USB BULK 的拍摄/充电模式（360° 视频或普通拍摄模式，不录制）。
- 关闭 DJI Mimo / DJI Studio。
- 原厂 D1 通道可用：`tools/osmo_usb_root.py check` 返回 `[ok] D1 diagnostic command runs as uid 0`。

> 安全边界：安装后任何能通过 USB 访问该相机的宿主都可以拿到 root shell。开发完成后可用 `uninstall` + 重启恢复原厂 8008。建议只在自有设备上使用。

---

## 3. 原理

### 3.1 原厂 USB 行为

原厂 `8008 BULK` 组合（见 `/sbin/usb/compositions/8008`）在启动时把五个 FunctionFS 功能挂到 `configs/c.1/`：

| 链接 | 功能 | 用途 |
|---|---|---|
| `f1` | `ffs.diag` | 诊断 |
| `f2` | `ffs.bulk` | BULK 数据 |
| `f3` | `ffs.bulk1` | BULK 数据 |
| `f4` | `ffs.bulk5` | BULK 数据 |
| `f5` | `ffs.bulk4` | BULK 数据（D1 root 控制接口固定为 interface 4） |

VID/PID 为 `2ca3:0025`，配置字符串为 `BULK`。原厂 8008 脚本会执行 `pkill adbd`，不链接 `ffs.adb`，所以：

- 只创建 `/data/sysmode/debug_usb` 并温重启，**不会出现 ADB**。
- 直接执行原厂 `901D`（DIAG + ADB）组合，约 2 秒内会被厂商 USB 策略强制切回 `8008`，`adbd` 被杀。

### 3.2 本方案的技巧：不换组合，只追加一个 `ffs.adb` 功能

保持原厂配置字符串 `BULK`、VID/PID `2ca3:0025` 和 `f1..f5` 不变，把 `ffs.adb` 追加到 `configs/c.1/` 的下一个空闲功能槽。原厂 8008 已占用 `f1..f5`，所以在本机上落点是 `f6`；**脚本不硬编码 `f6`**，而是先查找是否已有指向 `ffs.adb` 的链接，没有就扫描 `f1..f32` 取第一个空闲槽位：

```text
（本机典型值）f6 -> ../../../../usb_gadget/g1/functions/ffs.adb
```

然后启动 `/sbin/adbd` 并重新绑定 UDC。

为什么可行：

- 配置字符串仍是 `BULK`，原厂 8008 检查逻辑认为“已经是 8008”，直接跳过，不会删除新增的功能链接。
- `f1..f5` 顺序和接口编号不变，所以 D1 root 的 interface 4 继续可用。
- macOS/Linux 的 `adb` 按 ADB 接口类（class `0xff`，subclass `0x42`，protocol `0x01`）扫描复合设备，不要求 VID/PID 是 Google/Android，也不要求它是第一个接口，因此能在 `2ca3:0025` 复合设备上发现新增的 ADB 接口。

### 3.3 开机流程

```text
aosp_init
  └─ /init.rc: start_usb
       └─ start_usb 建立 8008 BULK（f1..f5）
  └─ /etc/init.post_boot_product_post.sh
       ├─ 原厂 CPU/热配置
       ├─ 其他已有钩子（例如 osmo_dual_mod_autostart，保持不动）
       └─ # osmo_adb_persist_autostart
            └─ /bin/sh /data/osmo_adb_persist/osmo_adb_enable.sh &   （后台）
                 ├─ 等待 cfg=BULK、/dev/usb-ffs/adb、functions/ffs.adb
                 ├─ 动态读取当前 UDC 名（本机为 a600000.dwc3）
                 ├─ 查找已有 ffs.adb 链接，否则选第一个空闲 f1..f32 槽位
                 ├─ echo "" > UDC               （短暂解绑）
                 ├─ pkill adbd
                 ├─ ln -s functions/ffs.adb configs/c.1/fN（本机 N=6）
                 ├─ /sbin/adbd &                （root daemon）
                 └─ echo "$udc" > UDC           （重新绑定当前 UDC）
```

脚本是幂等的：如果 `ffs.adb` 已链接且 `adbd` 已运行，会直接退出，不会重复改 gadget。

### 3.4 root 来源说明

- D1 的 `uid=0` 是原厂固件 `dji_amt` / USB BULK 诊断接口本来就提供的 root 命令通道；通过上游 MIT SDK 的 `USBTransport` / `D1Session`（封装在 `tools/osmo_usb_root.py`）调用。
- 本工具不利用内存破坏漏洞，不解锁 bootloader，不绕过 AVB/DJI 签名。
- 官方 `/sbin/adbd` 以 root 运行（`adb root` 返回 `adbd is already running as root`），所以 ADB shell 直接是 `uid=0(root)`；无需 `su`。

---

## 4. 主机工具目录

```text
tools/osmo_adb_persist/
├── README.md                    # 本文件
├── HANDOFF.md                   # 给下一位开发者/Codex 的交接清单
├── VERSION                      # 1.2.0
├── osmo_adb_persist.py          # 主机 CLI：check/status/install/verify/uninstall
├── osmo_adb_persist_gui.py      # Tkinter GUI（源码模式；macOS/Windows 分支保留）
├── OsmoADBGUI.command           # macOS 源码启动器（开发用）
├── OsmoADBGUI_windows.bat       # Windows 源码启动器（仅开发参考，不打包）
├── packaging/
│   └── build_macos_app.sh       # macOS 独立 .app 重建脚本（PyInstaller）
└── device/
    └── osmo_adb_enable.sh       # 设备端开机自动启用 ADB 的脚本

dist/OsmoADBPersist.app/                          # 已打包 macOS arm64 独立 App（GUI + 内置 CLI + adb + libusb）
dist/OsmoADBPersist-macos-arm64-1.2.0.zip         # 可分发的 macOS App 压缩包
dist/OsmoADBPersist-wrapper-shell.app/            # 旧轻量外壳，仅留作参考
```

复用所需的仓库内依赖（无需改写）：

```text
tools/osmo_usb_root.py           # D1 root 连接与 put/cmd 实现
tools/device_deploy.py           # osmo_usb_root 的依赖
third_party/osmo360_driver/      # MIT USB SDK，固定提交 d5347e2d...
```

主机 CLI 依赖 Python 3.10+；会把 `tools/` 与 `third_party/osmo360_driver/` 加入 `sys.path` 后直接导入 `osmo_usb_root`，不调用 ADB 做安装引导，因此**首次安装只需要 D1 root 可用**。

---

## 5. 设备上具体改动

### 5.1 持久文件

| 设备路径 | 类型 | 说明 |
|---|---|---|
| `/data/osmo_adb_persist/osmo_adb_enable.sh` | 新增，`0755` | 开机启用 ADB 的脚本；与 `device/osmo_adb_enable.sh` 逐字节一致，3187 字节，SHA-256 `d75e4d16224d1267ed44e7f2dcedd908a4062899845e2369ce3813905a6fca2c` |
| `/data/osmo_adb_persist/backup/init.post_boot_product_post.sh.before` | 新增 | 首次安装前对启动钩子的完整备份，后续重装不覆盖 |
| `/data/osmo_adb_persist/adb_autostart.log` | 运行日志 | 每次启动的等待轮数、UDC 名、链接列表、adbd PID、绑定结果 |
| `/data/osmo_adb_persist/adbd_stdout.log` | 运行日志 | `/sbin/adbd` 的 stdout/stderr |
| `/etc/init.post_boot_product_post.sh` | 原文件末尾追加 2 行 | 见下；仅追加，不改原内容；写入后 `sh -n` 校验 |

追加到 `/etc/init.post_boot_product_post.sh` 的内容：

```sh
# osmo_adb_persist_autostart
/bin/sh /data/osmo_adb_persist/osmo_adb_enable.sh >/dev/null 2>&1 &
```

说明：

- `/data` 与 `/etc` 在该固件上本来就是可写 overlay，重启保留。
- 追加使用带 `grep -Fq` 的幂等逻辑，不会重复追加；`verify` 要求 marker 恰好出现 1 次，且启动命令行存在。
- 卸载时只删除包含 `osmo_adb_persist_autostart` 的行和包含 `/data/osmo_adb_persist/osmo_adb_enable.sh` 的行（固定字符串匹配），**不会动其它已有钩子**（例如 `osmo_dual_mod_autostart`）。

### 5.2 运行时对象（不是持久文件）

| 路径/对象 | 说明 |
|---|---|
| `/sys/kernel/config/usb_gadget/g1/configs/c.1/fN` | 指向 `functions/ffs.adb` 的符号链接，槽位动态选择（本机为 `f6`），由脚本在每次启动时重建；重启自然消失 |
| `/sys/kernel/config/usb_gadget/g1/UDC` | 绑定到运行时读到的 UDC（本机为 `a600000.dwc3`）；脚本解绑/重绑时短暂清空再恢复 |
| `/dev/usb-ffs/adb` | 原厂 `start_usb` 已经挂载的 FunctionFS 目录；脚本使用，不修改挂载配置 |
| `adbd` 进程 | `/sbin/adbd`，root 运行 |

### 5.3 明确不修改

- `/system`、`/vendor`、boot、dtbo、vbmeta 等只读分区。
- bootloader、AVB、DJI 签名、固件升级校验。
- `/data/osmo_dual_mod` 及其 `prepare.sh`、`libosmo_dual_mod.so`、warp 节点等魔改内容（本工具完全不依赖它们）。
- 原厂 8008 脚本、`start_usb`、`usb_product_config.sh`、`/etc/usb/boot_hsusb_comp`。
- 原厂 `adbd` 二进制、`/init.rc`、`/sbin/launch_adbd`。

---

## 6. 命令用法

先定义解释器（把 `<仓库根目录>` 换成实际检出路径；本工作区即 `/Users/thregren/Library/Mobile Documents/com~apple~CloudDocs/归档/开发/OSMO 360 固件`，本机可用的解释器为 `/Users/thregren/.local/bin/python3.12`）：

```sh
cd "<仓库根目录>"
PY=python3.12          # 需要 Python >= 3.10，可用实际解释器路径替换
TOOL=tools/osmo_adb_persist/osmo_adb_persist.py
```

高级环境变量（可选）：`OSMO_REPO_ROOT` 指定含 `tools/osmo_usb_root.py` 的仓库根目录；`OSMO_ADB_BIN` 指定 host `adb` 可执行文件路径。

### 6.1 `check`：安装前预检

```sh
$PY $TOOL check
```

执行内容（全部通过才算支持）：

```text
[PASS] D1 shell is uid 0
[PASS] firmware /usr/bin/dji_sys matches stock V01.03.0870
[PASS] /sbin/adbd exists
[PASS] /dev/usb-ffs/adb FunctionFS directory exists
[PASS] configfs gadget g1 c.1 exists
[PASS] gadget function ffs.adb exists
[PASS] stock 8008 BULK script exists
[PASS] stock post-boot hook exists
[PASS] device python3 exists (D1 upload dependency)
[PASS] device readlink exists (dynamic USB slot)
[PASS] device pidof exists
[PASS] device pkill exists
[PASS] device sha256sum exists
```

共 13 项预检。

`check` 不适合用于未修改的纯原厂机器上的 `tools/osmo_usb_root.py status` 来判定：后者包含 `osmo_dual_mod` overlay 的检查项（warp bind mount、hook mapped 等），纯净机没有这些 overlay，相关项会显示 FAIL，但这不代表 D1 root 不可用。**本工具的 `check` / `status` / `verify` 才是本方案的验收依据。**

### 6.2 `install`：安装并立即尝试启用

```sh
$PY $TOOL install
# 或者：仅写文件和启动钩子，等下次重启再生效
$PY $TOOL install --no-activate
```

流程：

1. 连接 D1，确认 `uid=0`，执行 13 项预检。
2. `mkdir -p /data/osmo_adb_persist /data/osmo_adb_persist/backup`。
3. 通过 D1 `put`（base64 分块）上传 `osmo_adb_enable.sh`，`chmod 0755`，`sh -n` 校验。
4. 如还没有备份，则保存 `/etc/init.post_boot_product_post.sh` 到备份路径。
5. 幂等追加 `# osmo_adb_persist_autostart` 和启动命令，`sh -n` 校验。
6. 除非 `--no-activate`，后台延迟 1 秒执行脚本：短暂解绑 UDC → 查找/追加 `ffs.adb` 的功能链接（典型 `f6`）→ 启动 `/sbin/adbd` → 重新绑定当前 UDC。此过程 USB 会短暂重新枚举（几秒），D1 连接可能在激活命令返回前断开，属于正常现象。

`--force`：即使预检失败也继续（仅用于你明确知道当前固件差异并愿意承担风险的调试场景；正常使用不要加）。

### 6.3 `status`：查看是否安装并运行中

```sh
$PY $TOOL status
```

检查项（8 项）：

```text
[PASS] persistent helper installed
[PASS] persistent helper hash matches tool
[PASS] boot hook marker installed once
[PASS] boot hook command line present
[PASS] stock BULK config string intact
[PASS] ffs.adb linked into active gadget
[PASS] adbd running
[PASS] USB UDC bound
[INFO] host adb sees online device(s): 123456789ABCDEF(qcs8550_oq101)
```

退出码 0 表示全部健康。重启过渡期间（USB 正在重新枚举）可能有几秒暂时失败，稍等再查即可。

### 6.4 `verify`：端到端验证（含 ADB root）

```sh
$PY $TOOL verify --wait 90
```

`--wait N`：最多等待 N 秒直到宿主机 `adb devices -l` 出现 `device` 状态。重启后推荐 `--wait 90`。`--serial <serial>`：宿主机同时连接多台 Android 设备时显式指定目标；未指定时优先选择 `product:qcs8550_oq101` 的唯一在线设备，若仍存在多台候选则报错并要求 `--serial`，不会盲选第一台。

验证内容：

1. 宿主机 `adb devices -l` 有可唯一确定的在线目标设备。
2. `adb -s <serial> shell id` 输出包含 `uid=0(root)`。
3. 通过 D1 连接设备，重新执行 `status` 的 8 项检查。

全部通过时最后一行输出：

```text
RESULT: PASS
```

### 6.5 `uninstall`：卸载

```sh
$PY $TOOL uninstall
```

执行：

1. 从 `/etc/init.post_boot_product_post.sh` 删除本工具的两行（marker 行和脚本路径行），`sh -n` 校验。
2. 删除 `/data/osmo_adb_persist/osmo_adb_enable.sh` 与两份日志。
3. 保留 `/data/osmo_adb_persist/backup/` 备份目录。

注意：**当前已运行的 `adbd` 和 `ffs.adb` 功能链接（本机为 `f6`）在内存/configfs 中，卸载后仍然有效，直到下一次重启。** 重启后机器回到原厂 8008 BULK，ADB 消失，D1 root 仍然存在。可执行 `adb reboot` 或手动重启。

---

## 7. 完整验证步骤（实测流程）

以下步骤已在本机对 OQ101 实测通过（含卸载→重启→重装→重启循环）。

### 7.1 预检

```sh
$PY tools/osmo_adb_persist/osmo_adb_persist.py check
```

预期：13 项预检全部 `[PASS]`，退出码 0。

### 7.2 首次安装

```sh
$PY tools/osmo_adb_persist/osmo_adb_persist.py install
```

预期输出关键行：

```text
[ok] uploaded .../device/osmo_adb_enable.sh -> /data/osmo_adb_persist/osmo_adb_enable.sh (3187 bytes) sha256=d75e4d16...
[ok] helper uploaded and syntax-checked
[ok] original boot hook backup present at /data/osmo_adb_persist/backup/init.post_boot_product_post.sh.before
[PASS] boot hook marker installed
[PASS] boot hook command line installed
[ok] boot hook appended (idempotent; existing unrelated hooks preserved)
[ok] live activation scheduled; USB will re-enumerate briefly
```

等待约 10 秒，然后：

```sh
adb devices -l
# 123456789ABCDEF   device ... product:qcs8550_oq101 transport_id:1

adb shell id
# uid=0(root) gid=0(root) groups=0(root),...
```

### 7.3 重启持久性验证

```sh
adb reboot
# 等待相机重启；ADB 大约 16–20 秒后自动回来
$PY $TOOL verify --wait 90
```

实测输出：

```text
waiting up to 90s for an online ADB device...
[PASS] host adb target: 123456789ABCDEF product=qcs8550_oq101 (matched product:qcs8550_oq101)
[PASS] adb shell is uid 0: uid=0(root) gid=0(root) groups=0(root),...
[ok] D1 diagnostic command runs as uid 0
== persistent ADB status ==
[PASS] persistent helper installed
[PASS] persistent helper hash matches tool
[PASS] boot hook marker installed once
[PASS] boot hook command line present
[PASS] stock BULK config string intact
[PASS] ffs.adb linked into active gadget
[PASS] adbd running
[PASS] USB UDC bound
RESULT: PASS
```

### 7.4 设备端自检（可选）

```sh
adb shell 'cat /data/osmo_adb_persist/adb_autostart.log'
adb shell 'grep -c osmo_adb_persist_autostart /etc/init.post_boot_product_post.sh'
adb shell 'cat /sys/kernel/config/usb_gadget/g1/configs/c.1/strings/0x409/configuration'
adb shell 'ls -l /sys/kernel/config/usb_gadget/g1/configs/c.1 | grep ffs.adb'
adb shell 'echo adbd=$(pidof adbd) udc=$(cat /sys/kernel/config/usb_gadget/g1/UDC)'
```

预期：

- 日志显示 `start` → `gadget=... data=... cfg_expected=BULK ...` → `wait_iters=0 cfg=BULK` → `adb_link=configs/c.1/f6 target=../../../../usb_gadget/g1/functions/ffs.adb` → `adbd_after=<pid> cfg=BULK` → `done`。其中 `f6` 是动态选出的槽位，本机仍落在 `f6`。
- `grep -c osmo_adb_persist_autostart` 返回 `1`，`grep -c /data/osmo_adb_persist/osmo_adb_enable.sh` 返回 `1`（文件中 marker 注释行与命令各一行）。
- 配置字符串为 `BULK`。
- `configs/c.1/f6` 指向 `functions/ffs.adb`，`adbd` 有 PID，UDC 为当前设备的 `a600000.dwc3`（脚本运行时读取，不是硬编码）。
- 本次实测日志片段（uptime 8.83 s）：`gadget=/sys/kernel/config/usb_gadget/g1 ... func=ffs.adb adbd=/sbin/adbd`、`adb_link=configs/c.1/f6`、`adbd_before_bind=2803`、`adbd_after=2803 cfg=BULK`。完整记录见仓库 `work/build/osmo_adb_persist_verify.txt`。

### 7.5 卸载 / 重装回归（已测）

```sh
$PY $TOOL uninstall
adb reboot
# 约 20 秒后：
adb devices -l          # 应为空（List of devices attached 后无 device 行）
$PY tools/osmo_usb_root.py check   # D1 仍为 uid 0
$PY $TOOL status        # 应退出码 1，helper/marker/boot-hook line/ffs.adb/adbd 均为 FAIL

# 重新安装
$PY $TOOL install
sleep 10
$PY $TOOL verify        # RESULT: PASS
adb reboot
$PY $TOOL verify --wait 90   # RESULT: PASS
```

实测结果：

- `uninstall` 后启动钩子中只保留无关的 `osmo_dual_mod_autostart` 行（本机场景），重启后 `adb devices` 为空、D1 root 仍正常。
- 重装后 ADB root 恢复，重启后再次 `RESULT: PASS`。

---

## 8. 回滚与故障处理

### 8.1 手动恢复启动钩子

如果 `uninstall` 因故未完成，可先用 D1 把备份复制回去，再重启：

```sh
$PY tools/osmo_usb_root.py cmd 'cp /data/osmo_adb_persist/backup/init.post_boot_product_post.sh.before /etc/init.post_boot_product_post.sh; sh -n /etc/init.post_boot_product_post.sh'
adb reboot
```

备份是“首次安装本工具之前”的启动钩子，包含机器当时已有的其它钩子。纯净机首次安装时它就是原厂钩子。

### 8.2 常见问题

| 现象 | 排查/处理 |
|---|---|
| `check` 报 firmware hash 不匹配 | 不是本工具验证过的 `V01.03.0870` 固件；先按第 3 节人工确认目标机 `start_usb`/配置路径/adbd 是否存在，`--force` 仅限自担风险的调试 |
| 无法连接 D1 | 相机开机、USB 数据线、退出录制、关闭 DJI Mimo/DJIO Studio；先跑 `tools/osmo_usb_root.py check` |
| `install` 后 `adb devices` 为空 | 等 10–15 秒让 USB 重枚举；`adb kill-server; adb start-server; adb devices -l`；查看 `/data/osmo_adb_persist/adb_autostart.log` 与 `adbd_stdout.log` |
| 重启后 ADB 没回来 | 用 D1 读 `tail -30 /data/osmo_adb_persist/adb_autostart.log`；检查 `grep osmo_adb_persist_autostart /etc/init.post_boot_product_post.sh` 是否为 1 行；检查脚本存在且可执行；确认 cfg 仍是 BULK |
| 安装后 D1 断了 | 激活脚本会短暂解绑/重绑 UDC，属于正常现象；等待数秒后 `tools/osmo_usb_root.py check` 恢复。若长时间不恢复，重新插拔 USB；必要时重启相机（重启后若钩子已写入，ADB 会自动恢复） |
| `status` 某项 FAIL | 按失败项处理：helper 缺失→重跑 `install`；marker 不是 1 或启动命令行缺失→重新 `install`/检查重复行；cfg 非 BULK→可能被其它工具改了 USB 组合；`ffs.adb` 链接缺失或 adbd 未运行→看日志或重启；UDC 空→USB 未绑定 |
| 与其它 overlay 共存 | 本工具只追加/删除自己的 marker 行与脚本路径行，保留其它已有钩子；实测与 `osmo_dual_mod` 的 `# osmo_dual_mod_autostart` 共存且 D1 overlay 14 项 PASS |
| 卸载后 ADB 仍在 | 正常：adbd 与 `ffs.adb` 功能链接（典型 `f6`）在内存/configfs 里，重启后消失；`uninstall` 只移除持久化配置 |
| 主机没有 `adb` 命令 | 安装对应 Android platform-tools；工具 `verify` 会报 `adb binary not found in PATH`，但 D1 侧 `status` 仍可单独使用 |

### 8.3 兼容性边界

- **仅验证过 OQ101 原厂 `V01.03.0870 / 10.00.25.29`**。其它固件可能更改 `start_usb`、`8008` 组合、FunctionFS 名称或 adbd 路径。
- 若原厂 OTA 更新覆盖 `/etc` overlay 或 `/data`，需要重新安装；OTA 也可能修改 `ffs.adb`/adbd，需重新验证。
- 本工具不提供联网 ADB（`adbd` 的 5555 端口虽然存在默认属性，但本方案仅使用 USB ADB）。需要无线 ADB 时请另行配置网络，不在本工具范围。
- 调试 `--force` 安装到非目标固件可能造成 USB 组合异常；异常时可通过重启回到原厂 8008，或由 D1 恢复钩子备份。

---

## 9. 复用步骤（另一台同固件纯净 OQ101）

1. 确保目标机为 OQ101 原厂 `V01.03.0870 / 10.00.25.29`，USB 连接主机，处于拍摄/充电模式，DJI Mimo 已关闭。
2. 在本仓库环境运行：

```sh
cd "<仓库根目录>"        # 本工作区：/Users/thregren/Library/Mobile Documents/com~apple~CloudDocs/归档/开发/OSMO 360 固件
PY=python3.12            # 需要 Python >= 3.10；本机可用 /Users/thregren/.local/bin/python3.12
TOOL=tools/osmo_adb_persist/osmo_adb_persist.py

$PY $TOOL check
$PY $TOOL install
adb devices -l
adb shell id
adb reboot
$PY $TOOL verify --wait 90
```

3. 需要撤销时：

```sh
$PY $TOOL uninstall
adb reboot
```

4. 若迁移到另一个工作区/仓库，请同时携带本工具目录及第 4 节列出的三个仓库内依赖：`tools/osmo_usb_root.py`、`tools/device_deploy.py`、`third_party/osmo360_driver/`。

---

## 10. 版本与验证记录

- 工具版本：`1.2.0`（CLI 1.1.0 审计基线 + 双端 GUI）
- 实测日期：2026-12-30（Asia/Shanghai）
- 实测平台：OQ101 原厂 `V01.03.0870` + 主机 macOS + `adb 37.0.3` + Python 3.12 + 仓库固定提交 SDK
- 实测覆盖：
  - `check` 13/13 PASS
  - `install` 后 live ADB root 出现，`verify` 8 项状态检查全部 PASS
  - `adb reboot` 后约 17 秒 ADB 自动恢复，`verify --wait 90` 为 `RESULT: PASS`
  - `uninstall` 后重启：ADB 消失、D1 root 仍可用、无关启动钩子保留
  - 重装后重启：`verify` 再次 `RESULT: PASS`
  - v1.1.0 审计更新（动态槽位、--serial、OSMO_REPO_ROOT、OSMO_ADB_BIN、/dev/null 重定向、-F 匹配）已重新安装并重启验证 PASS
  - v1.2.0 GUI 在 macOS 上通过 `--smoke-test`、`.command` / `.app` 启动器烟测，以及 GUI 内嵌调用真实 CLI 的 `check` / `verify` 自检（退出码 0）
- 本机验证记录：`work/build/osmo_adb_persist_verify.txt`；旧的手动迁移前记录：`work/build/adb_persist_verify.txt`

---

## 11. 硬编码路径与设备特定假设审计（v1.1.0）

下表把“哪些路径/常量是刻意绑定到已验证固件”的和“可以配置/自动探测”的分开列出，避免把版本锁误当成通用方案。

| 项目 | 位置 | 性质 | 校验 / 缓解 |
|---|---|---|---|
| `/data/osmo_adb_persist`、`/etc/init.post_boot_product_post.sh` | CLI 常量 + 设备脚本默认值 | 依赖原厂 `/data`、`/etc` 为 rw overlay，且启动时执行该 post-boot 钩子 | 预检要求钩子文件存在；安装前校验 `sh -n`；备份原钩子；卸载只删自己的两行 |
| `/sys/kernel/config/usb_gadget/g1`、`configs/c.1`、`strings/0x409/configuration` | 设备脚本 + CLI 预检/验证 | 绑定本固件的 configfs gadget 名称/配置名/字符串目录 | 预检逐项检查存在；设备脚本支持 `OSMO_ADB_GADGET` 等环境变量作移植逃生口，但默认值仅在本固件验证 |
| 配置字符串 `BULK` | 设备脚本 + CLI | 厂商 8008 策略检查的是这个字符串，改成别的会触发强制切回 | 等待循环最多 60s 等它出现；`verify` 检查仍为 `BULK`；不修改原厂 8008 脚本 |
| `functions/ffs.adb`、`/dev/usb-ffs/adb`、`/sbin/adbd` | 预检 + 设备脚本 | 原厂 adbd/FunctionFS 功能名与挂载目录；adbd 路径在当前固件为 `/sbin/adbd` | 预检检查三者存在；设备脚本支持 `OSMO_ADB_ADBD`、`OSMO_ADB_USB_FFS_DIR`、`OSMO_ADB_FFS_FUNC` 覆盖（未在其它固件验证） |
| 功能槽位（`f1..f32`） | 设备脚本 | 原方案曾硬编码 `f6`，会与其他功能冲突或误删 | **v1.1.0 改为动态**：先找已指向 `ffs.adb` 的 `f*` 链接；否则选第一个空闲槽位，不删除非 `ffs.adb` 链接；本机仍落到 `f6` |
| UDC 名（本机 `a600000.dwc3`） | 设备脚本 | 不同板级可能改 UDC 名 | **不硬编码**：先读 `gadget/UDC`，为空时取 `/sys/class/udc` 首个非 dummy UDC；日志记录实际值 |
| VID/PID `2ca3:0025`、interface 4 | 仅原理/文档说明 + 上游 SDK | D1 诊断通道依赖原厂 BULK 组合保持 `f1..f5` 的顺序和编号 | 不修改 VID/PID 或 `f1..f5`；预检确保 firmware 匹配；上游 SDK 自身硬编码见下 |
| `/usr/bin/dji_sys` + SHA-256 `f2fc2a40…3029` | CLI 预检 | 精确锁定 `V01.03.0870 / 10.00.25.29`，防止误装到不兼容固件 | 预检不匹配即拒绝；`--force` 仅作显式危险逃生口；其它固件需先人工审计 |
| `product:qcs8550_oq101`（adb 设备选择） | CLI host 侧 | 多台 Android 设备同时连接时用于优先选中 Osmo | 只影响选择；`--serial` 显式覆盖；无匹配且只有一台在线时会退回选它；多台均不匹配时报错而不是盲选 |
| `123456789ABCDEF` | 仅文档示例 | 测试机 `androidboot.serialno` 默认值 | 代码不使用该序列号；`--serial` 仅在用户显式传入时使用 |
| `/usr/bin/python3`、`readlink`、`pidof`、`pkill`、`sha256sum` | 设备脚本 + 上游 `put_file` | 设备端上传依赖 `python3`，启用脚本依赖 busybox/toybox 工具 | 预检新增 5 项 `command -v` 检查；缺失会在安装前报 FAIL |
| host 侧仓库布局 `tools/osmo_usb_root.py`、`tools/device_deploy.py`、`third_party/osmo360_driver/` | CLI 导入前 | 工具自身复用 D1 引导，不复制整套 SDK | **不假定脚本位置**：默认 `../..`，可用 `OSMO_REPO_ROOT` 显式指定；缺少依赖时启动即报清晰错误 |
| host `adb` 路径 | CLI host 侧 | 不同 macOS/Linux 安装位置不同 | 按 `OSMO_ADB_BIN` → `PATH` → `/opt/homebrew/bin/adb` → `/usr/local/bin/adb` → `/opt/local/bin/adb` 查找；`verify` 找不到时会报 `adb binary not found` |
| host Python 版本 | 上游 `osmo_usb_root.py` | 需要 Python ≥ 3.10 | `python3` 版本低时会提示使用 3.12；文档统一使用 `$PY` 变量 |
| `/dev/kmsg` | 旧版启动钩子命令行 | 有的系统可能没有该设备 | v1.1.0 已改为 `>/dev/null 2>&1`，脚本自身日志写 `/data/osmo_adb_persist/`，不再依赖 `/dev/kmsg` |
| `/dev/shm/osmo_put.b64`、`/blackbox/export_tmp`、D1 500 字节/ASCII 限制、interface 4、VID/PID `2ca3:0025` | 上游 `tools/osmo_usb_root.py` + MIT SDK | D1 root 引导路径的固件特定协议与传输细节 | 本工具不在这一层重复造轮子，完全复用已验证上游；因此**不支持绕过 D1 引导**（例如无 D1 的固件无法用本工具安装） |
| 触发后设备端 `adb` 选择/序列号 | host `verify` | `adb devices -l` 需要较新的 platform-tools 输出 `product:` 字段 | 无 `product:` 时若只有唯一在线设备可用；多设备场景要求 `--serial` 或升级 adb |

### 11.1 本轮审计发现并修复的问题

1. **硬编码 `f6` 槽位**：设备脚本原先 `rm -f configs/c.1/f6; ln -s ... f6`，若别的功能占用 `f6` 或被放到其它槽位会删错链接/重复链接。已改为动态查找/分配，不删除非 `ffs.adb` 链接。
2. **`ln -s` 相对路径依赖 cwd**：v1.0.0 曾因未 `cd $G` 导致 `ln` 报 ENOENT；当前脚本顶部已 `cd "$G" || exit 1`，并在部署前 `sh -n` 校验。
3. **多 ADB 设备盲选第一台**：`verify` 原先直接用 `adb devices` 的第一项；现已用 `adb devices -l` 的 `product:qcs8550_oq101` 自动匹配，支持 `--serial`，歧义时报错。
4. **host 路径假设**：脚本原先固定 `REPO = HERE.parents[1]` 且无提示；现已支持 `OSMO_REPO_ROOT` 并显式检查依赖是否存在。`adb` 路径支持 `OSMO_ADB_BIN` 与常见安装路径。
5. **含空格路径的提示命令**：原 install 结束提示中的路径未加引号（本工作区路径含空格），复制会失败；现 POSIX 用 `shlex.quote`、Windows 用 `subprocess.list2cmdline` 输出（CLI 内 `quote_arg`）。
6. **启动钩子只校验 marker**：原先可能 marker 在但命令行丢失仍判通过；现 `verify` 同时检查 `grep -Fq <脚本路径>` 与 marker 恰好 1 次。
7. **启动钩子依赖 `/dev/kmsg`**：已改为 `>/dev/null`。
8. **`grep -v` 正则误伤风险**：卸载路径匹配含 `.` 等正则元字符，现用 `grep -Fv` / `grep -Fq` 固定字符串。
9. **`VERSION` 双份维护**：CLI 现从 `VERSION` 文件读取，不再与文件漂移。
10. **设备工具依赖未预检**：新增 `python3`、`readlink`、`pidof`、`pkill`、`sha256sum` 预检。
11. **文档里的本机绝对路径**：命令示例统一为 `<仓库根目录>` 与 `$PY`，把具体路径只作为“本工作区实测环境”备注，不再要求复用者照抄用户目录。

### 11.2 仍然保留的设备绑定（刻意不伪装为通用）

- 本工具只在 **OQ101 原厂 `V01.03.0870 / 10.00.25.29`** 上验证；`dji_sys` 哈希门禁、8008 组合名、`/etc/init.post_boot_product_post.sh` 钩子机制、`ffs.adb`/`adbd` 布局都是该固件的契约。
- 设备脚本的 `OSMO_ADB_*` 环境变量只是移植逃生口，Host CLI 的预检/验证常量仍以默认 OQ101 路径为准；移植到其它固件时必须同时审计 CLI 常量和适配验证逻辑。
- D1 引导由上游 SDK 提供，其 `interface 4`、VID/PID `2ca3:0025`、`/dev/shm`、`/blackbox/export_tmp` 等细节不在本工具重写范围内；无 D1 的固件无法用本工具自举。

---

## 12. GUI 与 macOS / Windows 双端兼容

### 12.1 为什么没有用 Swift 做双端 GUI

- Swift 写 **macOS 原生 AppKit/SwiftUI** 没有问题，但 AppKit、SwiftUI 都是 Apple 平台框架，**Windows 上没有 SwiftUI/AppKit**；Swift 官方 Windows 工具链只提供语言/标准库/Foundation 等，不提供与 AppKit 等价的桌面 GUI 框架。
- 在 Windows 上用 Swift 做 GUI 需要走实验性的 Win32/SwiftWin32 绑定或第三方 SwiftCrossUI/GTK 后端，另装 Windows Swift 工具链与 Windows SDK，还需要分别维护 macOS/Windows 两套事件循环、打包和签名流程；对“薄封装现有 Python CLI”这个需求来说复杂度和风险都远高于收益，而且无法在当前 macOS 主机上编译/验证 Windows 二进制。
- 更关键的是：**底层 CLI 本身就是 Python 3.10+，并依赖 libusb 与 vendored Python SDK**。改成 Swift GUI 并不会去掉 Python/libusb 运行时，只是多引入一套语言和工具链。
- 因此 v1.2.0 采用 **单套 Python + Tkinter 桌面 GUI**：macOS 与 Windows 共用同一份 `osmo_adb_persist_gui.py`，只提供不同的双击启动器。Tkinter 随 python.org Windows Python 自带；macOS 可用 Homebrew `python-tk` 或 python.org 安装。这是当前最省依赖、最易维护的双端方案。
- 如果将来确实需要 macOS 原生 Swift 外观，可以单独加一个 macOS-only 的 Swift AppKit 外壳调用同一 CLI；Windows 仍走本 GUI。当前不把它作为双端方案。

### 12.2 GUI 功能映射

GUI 只做三件事：确认对话框、启动 CLI 子进程、把 stdout/stderr 流式写入日志区。所有设备逻辑仍在 CLI 中。

| GUI 按钮 | 实际执行命令 | 说明 |
|---|---|---|
| 检查环境 | `osmo_adb_persist.py check` | 13 项预检 |
| 查看状态 | `osmo_adb_persist.py status` | 8 项持久化状态检查 + host adb 摘要 |
| 安装持久化 | `osmo_adb_persist.py install` | 二次确认；写入 `/data` + 启动钩子并触发 USB 重新枚举 |
| 验证 ADB | `osmo_adb_persist.py verify --wait 45` | 等待最多 45 秒让 ADB 上线；验证 adb root + D1 侧 8 项状态 |
| 卸载 | `osmo_adb_persist.py uninstall` | 二次确认；移除持久化项（重启后生效） |
| 清空日志 | GUI 内清空 Text 控件 | 不调用 CLI |

其他 UI 行为：

- 运行中禁用所有操作按钮、显示不确定进度条；状态栏显示当前动作和最终退出码。
- `[PASS]`/`RESULT: PASS` 绿色，`[FAIL]`/`ERROR:` 红色，`[info]` 黄色，命令头紫色，等宽字体日志区可滚动。
- 安装/卸载/验证结束后弹出结果提示；关闭窗口时若子进程仍在运行会要求确认并终止子进程。
- 子进程不经过 shell，参数以列表传入，路径含空格安全；Windows 下设置 `CREATE_NO_WINDOW` 避免弹出 CLI 黑框，并强制 UTF-8 输出编码。

### 12.3 启动方式

**macOS（已打包独立 App）**

```sh
# 直接运行已打包 App（arm64）
open dist/OsmoADBPersist.app

# 或验证/分发用 zip（解压后为 ad-hoc 签名的干净 .app）
# 可分发 zip 作为 GitHub Release v1.2.0 附件：
# https://github.com/Thregren/osmo-360-unlock-persist/releases/download/v1.2.0/OsmoADBPersist-macos-arm64-1.2.0.zip
```

- `dist/OsmoADBPersist.app` 由 PyInstaller 6.22.3 打包：`Contents/MacOS/OsmoADBPersist` 是 onefile GUI，`Contents/MacOS/osmo-adb-cli` 是随包 CLI，`Contents/MacOS/adb` 是 Android platform-tools 37.0.3（universal），CLI 内部打包了 `libusb-1.0.dylib` 1.0.30；GUI 运行不依赖系统 Python。
- GUI 通过 `bundled_cli_path()` 找到同目录的 `osmo-adb-cli` 并直接调用它；`adb` 和 `libusb` 也优先从 App 内置路径查找，不再依赖 Homebrew 安装。
- 打包版是 **arm64**（本机 Apple Silicon）。Intel Mac 需要另行重建 x86_64 版本。
- 工作区位于 iCloud，目录自身可能带 `com.apple.FinderInfo` 等扩展属性，直接在本机可运行；分发请使用 zip（zip 内是 clean copy，`codesign --verify --deep --strict` 通过）。
- 源码启动（开发用）：`open tools/osmo_adb_persist/OsmoADBGUI.command`；需要 Python ≥ 3.10 + tkinter。
- 旧的轻量外壳保留在 `dist/OsmoADBPersist-wrapper-shell.app`，仅作历史参考，不再是推荐启动方式。

**Windows（仅 CLI）**

按项目决定：**Windows 不打包 GUI/exe，只保留 CLI 使用方式**。源码里的 `tools/osmo_adb_persist/OsmoADBGUI_windows.bat` 和 `osmo_adb_persist_gui.py` 仍留作开发参考，但不作为 Windows 交付程序，也不保证在 Windows 上可用。

Windows 命令行用法：

```bat
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py check
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py install
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py verify --wait 90
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py status
py -3.12 tools\osmo_adb_persist\osmo_adb_persist.py uninstall
```

### 12.4 Windows CLI 前提（与 macOS 的差异）

CLI 与设备端脚本是跨平台的，但 D1 引导依赖 host 侧 Python、libusb 与 ADB：

1. **Python 3.10+（64 位）**：建议 python.org 的 Python 3.12；仅 CLI 不需要 tkinter。
2. **adb.exe**：Android platform-tools 的 `adb.exe` 放进 PATH，或设置 `OSMO_ADB_BIN=C:\...\adb.exe`。CLI 还会尝试 `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`、`%USERPROFILE%\Android\Sdk\platform-tools\adb.exe`、`%ProgramFiles%\platform-tools\adb.exe`、`C:\platform-tools\adb.exe`、`C:\Android\platform-tools\adb.exe`。
3. **libusb-1.0.dll（64 位，与 Python 位数一致）**：`tools/osmo_usb_root.py` 在 Windows 下按 `OSMO_LIBUSB` → 打包/可执行目录 → 仓库根目录 → `third_party/osmo360_driver/` → `tools/` → Python 安装目录 → `C:\Android\platform-tools\` → `C:\Windows\System32\` 查找 `libusb-1.0.dll`，并用 `os.add_dll_directory` 保留依赖搜索目录。也可以在 `tools/osmo_usb_root.py` 同级放 DLL。
4. **WinUSB / libusb 驱动**：Windows 上 libusb 需要通过 WinUSB（或 libusbK/WinUSB）驱动访问复合设备的 BULK 接口；若 `check` 连上但无法 claim interface，用 Zadig 等工具为 `2ca3:0025` 的 BULK 接口安装 WinUSB 驱动后重试。**尚未自动化该驱动绑定**。
5. **设备端脚本不受影响**：`device/osmo_adb_enable.sh` 运行在 Linux 相机上，Windows 只负责上传与调用 host `adb.exe`。

> 诚实边界：本机只有 macOS，**Windows CLI 的代码路径（Windows adb 查找、libusb DLL 查找/目录注册）已实现并做静态校验，但尚未在真实 Windows 10/11 + USB 相机上实机跑通**。首次 Windows 使用请先运行 CLI `check` 并保留输出。Windows 的 GUI/exe 打包已按决定停止，不交付 Windows exe。

### 12.5 GUI 自检与环境变量

开发/烟测用（非普通用户必需；带 `status`/`check`/`verify` 的自检会访问设备，设备被其它会话占用时不要运行）：

```sh
# 仅构建窗口并自动关闭（不访问设备）
OSMO_GUI_SMOKE_TEST=1 python3.12 tools/osmo_adb_persist/osmo_adb_persist_gui.py

# 构建窗口后真实调用 CLI，完成后自动退出（会访问相机）
OSMO_GUI_SMOKE_RUN=status python3.12 tools/osmo_adb_persist/osmo_adb_persist_gui.py
OSMO_GUI_SMOKE_RUN=check  python3.12 tools/osmo_adb_persist/osmo_adb_persist_gui.py
OSMO_GUI_SMOKE_RUN=verify python3.12 tools/osmo_adb_persist/osmo_adb_persist_gui.py
```

也适用于打包后的 App：把上面的 `python3.12 tools/.../osmo_adb_persist_gui.py` 换成 `dist/OsmoADBPersist.app/Contents/MacOS/OsmoADBPersist`。

**已经完成的打包验证（在停止设备测试之前完成）**：

- PyInstaller 构建的 `OsmoADBPersist.app` 在 `/tmp` 干净副本上通过 `codesign --verify --deep --strict`。
- 打包 App 的 `OSMO_GUI_SMOKE_TEST=1`、`OSMO_GUI_SMOKE_RUN=status`、`OSMO_GUI_SMOKE_RUN=check`、`OSMO_GUI_SMOKE_RUN=verify` 均退出码 0；打包内 `osmo-adb-cli verify --wait 10` 返回 `RESULT: PASS`。
- 从分发的 zip 解压出的 App 同样通过签名校验，`SMOKE_TEST` 与 `SMOKE_RUN=verify` 均退出码 0。

### 12.6 打包结论（v1.2.0）

- **macOS**：`dist/OsmoADBPersist.app`（约 41 MB，arm64）与 `dist/OsmoADBPersist-macos-arm64-1.2.0.zip`（约 29 MB，SHA-256 `2ec451e6ec212deef0faee8cc2f9f121e2eca4d79283391cb6d9613a68f39f6e`）已生成；重建脚本为 `tools/osmo_adb_persist/packaging/build_macos_app.sh`。打包加入的冻结模式适配：
  - CLI：`FROZEN` 检测，资源从 `sys._MEIPASS` 读取（`device/osmo_adb_enable.sh`、`VERSION`）；install 提示命令在冻结模式下去掉 `.py` 脚本参数。
  - GUI：冻结模式调用同目录 `osmo-adb-cli`，不再用 `sys.executable` 重新启动 GUI。
  - `tools/osmo_usb_root.py`：macOS/Windows 查找 `libusb` 时优先检查 `_MEIPASS` / 可执行文件同目录。
  - CLI：`adb_binary()` 在冻结模式下优先检查可执行文件同目录的 `adb`/`adb.exe`。
- **Windows**：尝试过 PyInstaller-Windows 容器（`batonogov/pyinstaller-windows:latest`，amd64 在 Apple Silicon QEMU 下 Wine 触发 `anon_mmap_fixed` 断言）与 macOS Rosetta 下 Wine 11.23 + Windows Python 3.12 安装器（安装器在 Wine 下只解出 `python312.dll`，未完成安装）。按项目决定**停止 Windows 打包，不交付 exe/GUI；Windows 只保留 CLI**。上述尝试的下载、Wine 前缀和 Docker 镜像已清理。
- **许可证文件**：macOS App 的 `Contents/Resources/licenses/` 包含 Android platform-tools `NOTICE.txt` 与 libusb `COPYING`（若存在）。
