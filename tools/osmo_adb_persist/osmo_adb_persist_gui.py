#!/usr/bin/env python3
"""Simple Tkinter GUI wrapper around osmo_adb_persist.py.

Buttons map directly to the existing CLI:
  check / status / install / verify --wait 45 / uninstall
The GUI never implements device logic itself; it only launches the CLI with
the current Python interpreter and streams its output into the log pane.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

HERE = Path(__file__).resolve().parent
CLI = HERE / "osmo_adb_persist.py"
REPO = HERE.parents[1]
VERSION = (HERE / "VERSION").read_text(encoding="utf-8").strip() if (HERE / "VERSION").exists() else "unknown"
APP_TITLE = "Osmo 360 Root / ADB 持久化工具"
VERIFY_WAIT_SECONDS = 45
UI_FONT = "Microsoft YaHei UI" if sys.platform.startswith("win") else "PingFang SC"
MONO_FONT = "Consolas" if sys.platform.startswith("win") else "Menlo"
FROZEN = bool(getattr(sys, "frozen", False))


def bundled_cli_path() -> Path | None:
    """Locate the sibling CLI executable when this GUI is packaged by PyInstaller."""
    if not FROZEN:
        return None
    name = "osmo-adb-cli.exe" if os.name == "nt" else "osmo-adb-cli"
    candidates = [Path(sys.executable).resolve().parent / name]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / name)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


LOG_TEXT = {
    "D1 shell is uid 0": "D1 会话权限（UID 0）",
    "firmware /usr/bin/dji_sys matches stock V01.03.0870": "原厂固件一致性（V01.03.0870）",
    "/sbin/adbd exists": "设备文件 /sbin/adbd",
    "/dev/usb-ffs/adb FunctionFS directory exists": "FunctionFS 目录 /dev/usb-ffs/adb",
    "configfs gadget g1 c.1 exists": "USB 配置 g1 c.1",
    "gadget function ffs.adb exists": "USB 功能 ffs.adb",
    "stock 8008 BULK script exists": "原厂 8008 BULK 脚本",
    "stock post-boot hook exists": "原厂启动脚本",
    "device python3 exists (D1 upload dependency)": "设备端 Python 3",
    "device readlink exists (dynamic USB slot)": "设备端 readlink",
    "device pidof exists": "设备端 pidof",
    "device pkill exists": "设备端 pkill",
    "device sha256sum exists": "设备端 sha256sum",
    "persistent helper installed": "辅助脚本安装状态",
    "persistent helper hash matches tool": "辅助脚本校验值一致性",
    "boot hook marker installed once": "启动标记唯一性",
    "boot hook command line present": "启动项记录",
    "stock BULK config string intact": "原厂 BULK 配置完整性",
    "ffs.adb linked into active gadget": "当前 USB 配置中的 ffs.adb 链接",
    "adbd running": "adbd 运行状态",
    "USB UDC bound": "USB 控制器绑定状态",
    "host adb target": "电脑端 ADB 目标设备",
    "host adb sees online device(s)": "电脑端检测到在线设备",
    "adb shell is uid 0": "ADB 会话权限（UID 0）",
    "D1 connection failed": "D1 连接失败",
    "D1 verification failed": "D1 验证失败",
    "helper uploaded and syntax-checked": "辅助脚本已上传，语法检查通过",
    "boot hook appended (idempotent; existing unrelated hooks preserved)": "已添加启动项，其他启动项保持不变",
    "live activation scheduled; USB will re-enumerate briefly": "已安排即时生效，USB 将短暂重新连接",
    "autostart entry and persistent helper removed; hook backup kept": "已移除启动项和辅助脚本，备份已保留",
    "current adbd and ffs.adb gadget link remain active until the next reboot.": "当前 adbd 和 ffs.adb 链接将在下次重启后停用。",
}


PAPER, INK, MUTED = "#f5f5f7", "#1d1d1f", "#63636b"
BLUE = "#006bd6"


def rounded(c, x, y, w, h, radius, color):
    r = min(radius, w/2, h/2)
    c.create_polygon(x+r,y, x+w-r,y, x+w,y, x+w,y+r, x+w,y+h-r,
                     x+w,y+h, x+w-r,y+h, x+r,y+h, x,y+h, x,y+h-r,
                     x,y+r, x,y, smooth=True, splinesteps=24, fill=color, outline=color, width=0)


def symbol(c, name, x, y, color):
    def stroke(*coords):
        c.create_line(*[v + (x if i%2 == 0 else y) for i,v in enumerate(coords)],
                      width=1.8, fill=color, capstyle="round", joinstyle="round")
    def circle(a,b,r):
        c.create_oval(x+a-r,y+b-r,x+a+r,y+b+r,outline=color,width=1.8)
    if name == "check":
        circle(-2,-2,7)
        stroke(3,3,9,9)
        stroke(-5,-2,-3,0,1,-4)
    elif name == "status":
        stroke(-10,0,-6,0,-3,-8,1,8,5,-3,7,0,10,0)
    elif name == "install":
        stroke(0,-9,0,3)
        stroke(-5,-2,0,3,5,-2)
        stroke(-9,3,-9,8,9,8,9,3)
    elif name == "verify":
        stroke(0,-10,8,-7,8,0,6,5,0,10,-6,5,-8,0,-8,-7,0,-10)
        stroke(-4,0,-1,3,4,-3)
    elif name == "remove":
        circle(0,0,9)
        stroke(-4,0,4,0)
    elif name == "clear":
        stroke(-6,-4,6,-4)
        stroke(-2,-6,2,-6)
        stroke(-4,-4,-3,6,3,6,4,-4)
        stroke(-1,-1,-1,3)
        stroke(1,-1,1,3)


class IconButton(tk.Canvas):
    """A keyboard-focusable action with a scalable vector symbol."""
    def __init__(self, parent, label, name, accent, command):
        self.small = name == "clear"
        self.label, self.name, self.accent = label, name, accent
        self.command = command
        self.hover = self.pressed = False
        super().__init__(parent, width=94 if self.small else 1, height=32 if self.small else 86,
                         background=parent.cget("background"), highlightthickness=0,
                         takefocus=True, borderwidth=0)
        for event in ("<Configure>", "<FocusIn>", "<FocusOut>"):
            self.bind(event, self.draw)
        self.bind("<Enter>", lambda e: self.pointer(True))
        self.bind("<Leave>", lambda e: self.pointer(False))
        self.bind("<ButtonPress-1>", self.down)
        self.bind("<ButtonRelease-1>", self.up)
        self.bind("<space>", self.invoke)
        self.bind("<Return>", self.invoke)

    def configure(self, **kw):
        if "command" in kw:
            self.command = kw.pop("command")
        if kw:
            super().configure(**kw)
        self.draw()

    def pointer(self, inside):
        self.hover = inside
        self.draw()

    def down(self, event):
        self.pressed = self["state"] != "disabled"
        self.draw()

    def up(self, event):
        activate = self.pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.pressed = False
        self.draw()
        if activate:
            self.invoke()

    def invoke(self, event=None):
        if self["state"] != "disabled" and self.command:
            self.command()

    def draw(self, event=None):
        self.delete("all")
        w,h = self.winfo_width(), self.winfo_height()
        if w < 10:
            return
        disabled = self["state"] == "disabled"
        active = self.hover and not disabled
        focused = self.focus_get() is self
        accent = "#a5a6ad" if disabled else self.accent
        bg = "#e0e5ed" if active and self.pressed else "#eef2f8" if active else "white"
        if self.small:
            rounded(self,0,0,w,h,16,BLUE if focused else bg)
            rounded(self,2,2,w-4,h-4,14,bg)
            symbol(self,self.name,16,16,accent)
            self.create_text(57,16,text=self.label,font=(UI_FONT,12),fill=accent)
            return
        rounded(self,1,2,w-2,h-3,15,"#dfe0e5")
        rounded(self,1,1,w-2,h-4,15,BLUE if focused else "#e6e6eb")
        rounded(self,3,3,w-6,h-8,13,bg)
        x=w//2
        rounded(self,x-16,12,32,32,9,accent)
        symbol(self,self.name,x,28,"white")
        self.create_text(x,61,text=self.label,font=(UI_FONT,13,"bold"),
                         fill=accent if disabled or self.name=="remove" else INK)


class OsmoADBGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.proc: subprocess.Popen[str] | None = None
        self.busy = False
        self.q: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.last_rc: int | None = None
        self.current_command = ""
        self.current_display = ""
        self.current_auto_quit = False
        self.action_buttons: list[IconButton] = []

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._poll_queue)
        self._append_welcome()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.root.title(APP_TITLE)
        self.root.geometry(os.environ.get("OSMO_GUI_GEOMETRY", "940x680"))
        self.root.minsize(820, 560)

        if sys.platform == "darwin":
            self.root.tk.call("ttk::style", "theme", "use", "aqua")
        self.root.configure(bg=PAPER)
        main = tk.Frame(self.root, bg=PAPER)
        main.pack(fill="both", expand=True, padx=26, pady=(22,12))
        header = tk.Frame(main,bg=PAPER)
        header.pack(fill="x")
        logo = tk.Canvas(header,width=64,height=64,bg=PAPER,highlightthickness=0)
        logo.pack(side="left", padx=(0,14))
        rounded(logo,1,2,62,62,16,"#cbd2df")
        rounded(logo,1,0,62,62,16,"#1479f5")
        rounded(logo,2,1,60,60,15,"#318dff")
        rounded(logo,9,15,46,32,8,"#f7fbff")
        rounded(logo,14,12,11,6,2,"white")
        for radius, color in [(15,"#c5d6ee"),(13,"#1c2946"),(10,"#506489"),
                              (9,"#13274b"),(7,"#185194"),(5,"#081d42")]:
            logo.create_oval(32-radius,31-radius,32+radius,31+radius,fill=color,outline="")
        logo.create_oval(33,23,38,28,fill="#c4eeff",outline="")
        logo.create_oval(47,19,51,23,fill="#1378ed",outline="")
        tk.Label(header,text=f"版本 {VERSION}",bg=PAPER,fg=MUTED,font=(UI_FONT,12)).pack(side="right")
        tk.Label(header,text=APP_TITLE,bg=PAPER,fg=INK,font=(UI_FONT,22,"bold")).pack(anchor="w",pady=(3,1))
        tk.Label(header,text="适用机型  OQ101   ·   原厂固件  V01.03.0870 / 10.00.25.29",
                 bg=PAPER,fg=MUTED,font=(UI_FONT,12)).pack(anchor="w")

        actions = tk.Frame(main,bg=PAPER)
        actions.pack(fill="x", pady=(18,12))
        specs = [
            ("检查环境","check","#087ff5",self.on_check),
            ("查看状态","status","#00a697",self.on_status),
            ("安装持久化","install","#5856d6",self.on_install),
            ("验证 ADB","verify","#28ae58",self.on_verify),
            ("卸载","remove","#df3936",self.on_uninstall),
        ]
        for idx, spec in enumerate(specs):
            btn = IconButton(actions,*spec)
            btn.grid(row=0,column=idx,sticky="ew",padx=(0 if not idx else 10,0))
            actions.columnconfigure(idx,weight=1,uniform="actions")
            self.action_buttons.append(btn)

        hint = (
            "建议顺序：检查环境 → 安装持久化 → 等约 10 秒后点「验证 ADB」→ 重启相机 → 再点「验证 ADB」"
            f"（自动等待最多 {VERIFY_WAIT_SECONDS} 秒让 ADB 上线）。卸载后请重启相机恢复原厂 8008。"
        )
        note = tk.Label(main,text=hint,bg=PAPER,fg=MUTED,font=(UI_FONT,12),
                        wraplength=740,justify="left",anchor="w")
        note.pack(fill="x",pady=(0,16))
        note.bind("<Configure>",lambda e: note.configure(wraplength=max(100,e.width-6)))
        status_frame = tk.Frame(main,bg=PAPER)
        status_frame.pack(side="bottom",fill="x",pady=(10,0))
        self.status_var = tk.StringVar(value="就绪")
        tk.Label(status_frame,text="●",fg=BLUE,bg=PAPER,font=(UI_FONT,10)).pack(side="left",padx=(4,5))
        tk.Label(status_frame,textvariable=self.status_var,fg=MUTED,bg=PAPER,font=(UI_FONT,12)).pack(side="left")
        self.progress = ttk.Progressbar(status_frame,mode="indeterminate",length=150)

        card = tk.Canvas(main,bg=PAPER,highlightthickness=0,width=1,height=1)
        card.pack(fill="both",expand=True)
        def paint(event):
            card.delete("all")
            rounded(card,0,0,event.width,event.height,16,"#dedee3")
            rounded(card,1,1,event.width-2,event.height-2,15,"white")
        card.bind("<Configure>",paint)
        panel = tk.Frame(card,bg="white")
        panel.place(x=5,y=5,relwidth=1,relheight=1,width=-10,height=-10)
        bar = tk.Frame(panel,bg="white")
        bar.pack(fill="x",padx=(14,7),pady=(6,8))
        tk.Label(bar,text="运行日志",font=(UI_FONT,16,"bold"),fg=INK,bg="white").pack(side="left")
        IconButton(bar,"清空日志","clear",BLUE,self.clear_log).pack(side="right")
        tk.Frame(panel,bg="#e8e8ed",height=1).pack(fill="x",padx=14)
        log_frame = tk.Frame(panel,bg="white")
        log_frame.pack(fill="both",expand=True,pady=(4,7))
        self.log = tk.Text(log_frame,bg="white",fg=INK,selectbackground="#cde4ff",selectforeground=INK,
                           font=(UI_FONT,13),relief="flat",wrap="word",padx=16,pady=5,
                           spacing1=5,spacing3=5,state="disabled",highlightthickness=0,
                           width=1,height=1,tabs=(90,162),tabstyle="wordprocessor")
        scrollbar = ttk.Scrollbar(log_frame,orient="vertical",command=self.log.yview)
        self.log.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right",fill="y")
        self.log.pack(side="left",fill="both",expand=True)
        self.log.tag_configure("body",foreground=INK,lmargin2=162)
        self.log.tag_configure("dim",foreground=MUTED,font=(MONO_FONT,11))
        self.log.tag_configure("cmd",foreground="#45446b",font=(UI_FONT,13,"bold"))
        for tag,color in {"normal":MUTED,"pass":"#147537","ok":"#00766c","fail":"#c22626",
                          "info":BLUE,"warn":"#a05100"}.items():
            self.log.tag_configure(tag,foreground=color,font=(UI_FONT,12,"bold"))

    def _append(self, text: str, tag: str | None = "normal") -> None:
        self.log.configure(state="normal")
        if not text or tag=="cmd":
            self.log.insert("end",text+"\n","cmd")
        else:
            labels = {"pass":"通过","ok":"成功","fail":"错误","warn":"警告","info":"信息",
                      "dim":"系统","normal":"信息"}
            label = labels.get(tag,"信息")
            if text.startswith(("【通过】","【成功】","【未通过】","【警告】","【错误】","【信息】","【提示】")):
                label, text = text[1:].split("】",1)
            self.log.insert("end",datetime.now().strftime("%H:%M:%S")+"\t","dim")
            self.log.insert("end",label+"\t",tag or "normal")
            self.log.insert("end",text+"\n","body")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _append_welcome(self) -> None:
        pyver = sys.version.split()[0]
        self._append(f"工具已就绪  ·  版本 {VERSION}", "ok")
        self._append(f"运行环境  ·  Python {pyver}  ·  {sys.platform}", "dim")
        self._append("操作记录会实时显示在这里。", "normal")

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _log_line(self, line: str) -> None:
        # Translate only known display strings. Keep raw diagnostic details intact.
        message = line.strip()
        labels = {
            "== preflight ==": "环境预检",
            "== persistent ADB status ==": "ADB 持久化状态",
            "== install persistent ADB ==": "安装持久化",
            "== uninstall persistent ADB ==": "卸载持久化",
            "RESULT: PASS": "最终结果：通过",
            "RESULT: FAIL": "最终结果：未通过",
        }
        if message in labels:
            tag = {"RESULT: PASS": "pass", "RESULT: FAIL": "fail"}.get(message, "cmd")
            self._append(f"{labels[message]}  ·  {message}", tag)
            return
        for prefix, label, tag in (
            ("[PASS]", "通过", "pass"), ("[FAIL]", "未通过", "fail"),
            ("[OK]", "成功", "ok"), ("[INFO]", "信息", "info"),
            ("[WARN]", "警告", "warn"), ("WARNING:", "警告", "warn"),
            ("ERROR:", "错误", "fail"), ("NEXT:", "提示", "info"),
        ):
            if message.upper().startswith(prefix):
                detail = message[len(prefix):].lstrip()
                key, sep, suffix = detail.partition(": ")
                if key in LOG_TEXT:
                    detail = LOG_TEXT[key] + sep + suffix
                self._append(f"【{label}】{detail}", tag)
                return
        if "[FAIL]" in line or "RESULT: FAIL" in line:
            self._append("【未通过】" + line, "fail")
        elif "[PASS]" in line:
            self._append("【通过】" + line, "pass")
        elif "WARNING" in line:
            self._append("【警告】" + line, "warn")
        else:
            self._append(line)

    # ------------------------------------------------------------------ process handling
    def _run(
        self,
        command: str,
        display: str,
        *,
        extra_args: list[str] | None = None,
        confirm: str | None = None,
        auto_quit: bool = False,
    ) -> None:
        if self.busy:
            return
        if confirm and not messagebox.askyesno("确认", confirm, parent=self.root):
            return
        self.busy = True
        self.current_command = command
        self.current_display = display
        self.current_auto_quit = auto_quit
        for btn in self.action_buttons:
            btn.configure(state="disabled")
        self.status_var.set(f"正在执行：{display} ...")
        self.progress.pack(side="right")
        self.progress.start(12)

        self._append("")
        self._append(f"━━━ {datetime.now().strftime('%H:%M:%S')}  {display} ━━━", "cmd")
        if FROZEN:
            helper = bundled_cli_path()
            if helper is None:
                self._append("【错误】找不到内置 CLI 可执行文件（osmo-adb-cli）。请重新解压完整安装包。", "fail")
                self._finish(2)
                return
            cmd = [str(helper), command] + list(extra_args or [])
            run_cwd = None
        else:
            cmd = [sys.executable, "-u", str(CLI), command] + list(extra_args or [])
            run_cwd = str(REPO)
        shown = ["osmo_adb_persist.py", command] + list(extra_args or [])
        self._append("$ " + subprocess.list2cmdline(shown), "dim")

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        popen_kwargs: dict[str, object] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=run_cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                **popen_kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            self._append(f"【错误】无法启动 CLI： {exc}", "fail")
            self._finish(2)
            return
        self.proc = proc
        threading.Thread(target=self._reader, args=(proc,), daemon=True).start()

    def _reader(self, proc: subprocess.Popen[str]) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    self.q.put(("line", line.rstrip("\n")))
        except Exception as exc:  # noqa: BLE001
            self.q.put(("line", f"ERROR: 读取 CLI 输出失败: {exc}"))
        finally:
            rc = proc.wait()
            self.q.put(("done", rc))

    def _poll_queue(self) -> None:
        try:
            for _ in range(200):
                kind, payload = self.q.get_nowait()
                if kind == "line":
                    self._log_line(str(payload))
                elif kind == "done":
                    self._finish(int(payload))
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _finish(self, rc: int) -> None:
        self.busy = False
        self.proc = None
        self.last_rc = rc
        self.progress.stop()
        self.progress.pack_forget()
        for btn in self.action_buttons:
            btn.configure(state="normal")
        ok = rc == 0
        self.status_var.set(("完成：" if ok else "失败：") + f"{self.current_display}（退出码 {rc}）")
        self._append("", "normal")
        self._append(f"━━━ 结束：{'成功' if ok else '失败'}（退出码 {rc}）━━━", "pass" if ok else "fail")

        if self.current_auto_quit:
            self.root.after(250, self.root.destroy)
            return

        cmd = self.current_command
        if cmd == "install":
            if ok:
                messagebox.showinfo(
                    "安装完成",
                    "持久化文件和启动钩子已写入。\n\n"
                    "请等待约 10 秒确认 ADB 上线，然后重启相机，再点「验证 ADB」检查重启后是否自动恢复。",
                    parent=self.root,
                )
            else:
                messagebox.showwarning("安装失败", "install 返回非 0，请查看日志窗口中的错误信息。", parent=self.root)
        elif cmd == "uninstall":
            if ok:
                messagebox.showinfo(
                    "卸载完成",
                    "持久化启动项和 helper 已移除。\n\n当前 ADB 会保持到下一次重启；重启相机后恢复原厂 8008 BULK。",
                    parent=self.root,
                )
            else:
                messagebox.showwarning("卸载失败", "uninstall 返回非 0，请查看日志窗口。", parent=self.root)
        elif cmd == "verify":
            if ok:
                messagebox.showinfo("验证通过", "ADB root 与 D1 持久化状态检查全部通过（RESULT: PASS）。", parent=self.root)
            else:
                messagebox.showwarning("验证失败", "验证未通过，请查看日志中的「未通过」项。", parent=self.root)
        elif cmd == "check" and not ok:
            messagebox.showwarning("检查未通过", "预检未通过。请确认相机为 OQ101 原厂 V01.03.0870，且处于拍摄模式、DJI Mimo 已关闭。", parent=self.root)

    def _on_close(self) -> None:
        if self.busy and self.proc is not None and self.proc.poll() is None:
            if not messagebox.askokcancel(
                "操作进行中",
                "CLI 仍在运行。退出会终止子进程，可能中断安装/卸载。确定退出吗？",
                parent=self.root,
            ):
                return
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.root.destroy()

    # ------------------------------------------------------------------ button handlers
    def on_check(self) -> None:
        self._run("check", "检查环境 (check)")

    def on_status(self) -> None:
        self._run("status", "查看状态 (status)")

    def on_install(self) -> None:
        self._run(
            "install",
            "安装持久化 (install)",
            confirm=(
                "将把开机脚本上传到 /data/osmo_adb_persist/，并在 /etc/init.post_boot_product_post.sh 追加启动项；\n"
                "期间 USB 会短暂重新枚举。现有其它启动钩子会保留。\n\n是否继续？"
            ),
        )

    def on_verify(self) -> None:
        self._run(
            "verify",
            f"验证 ADB + D1 (verify --wait {VERIFY_WAIT_SECONDS})",
            extra_args=["--wait", str(VERIFY_WAIT_SECONDS)],
        )

    def on_uninstall(self) -> None:
        self._run(
            "uninstall",
            "卸载持久化 (uninstall)",
            confirm=(
                "将移除持久化启动项和 /data/osmo_adb_persist/osmo_adb_enable.sh（保留备份）。\n"
                "当前 ADB 会保持到重启，重启后恢复原厂 8008 BULK。\n\n是否继续？"
            ),
        )


def main() -> int:
    smoke_test = "--smoke-test" in sys.argv or os.environ.get("OSMO_GUI_SMOKE_TEST") == "1"
    smoke_run = os.environ.get("OSMO_GUI_SMOKE_RUN", "").strip()
    try:
        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: 无法启动 Tk GUI: {exc}", file=sys.stderr)
        return 1
    app = OsmoADBGui(root)
    if smoke_run in ("check", "status", "verify"):
        extra = ["--wait", "20"] if smoke_run == "verify" else []
        root.after(200, lambda: app._run(smoke_run, f"自检 {smoke_run}", extra_args=extra, auto_quit=True))
    elif smoke_test:
        root.after(700, root.destroy)
    else:
        demo_action = os.environ.get("OSMO_GUI_DEMO_ACTION", "").strip()
        if demo_action in ("check", "status", "verify"):
            extra = ["--wait", "20"] if demo_action == "verify" else []
            root.after(400, lambda: app._run(demo_action, f"演示 {demo_action}", extra_args=extra))
    root.mainloop()
    if app.last_rc is not None:
        return 0 if app.last_rc == 0 else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
