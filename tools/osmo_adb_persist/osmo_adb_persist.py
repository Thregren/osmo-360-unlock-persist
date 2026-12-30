#!/usr/bin/env python3
"""osmo_adb_persist.py - Persistent root ADB for a clean DJI Osmo 360 (OQ101).

Bootstraps over the stock USB BULK / D1 diagnostic root interface using the
already-vendored osmo360_driver transport. Installs a boot-time helper into
/data/osmo_adb_persist and appends one autostart entry to the persistent
/etc/init.post_boot_product_post.sh. Does not modify /system, bootloader or
any firmware signature.

Supported target: OQ101 stock V01.03.0870 / 10.00.25.29.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
HERE = Path(__file__).resolve().parent
if FROZEN:
    # PyInstaller onefile/onedir: modules are bundled and resources live under
    # sys._MEIPASS (device/osmo_adb_enable.sh, VERSION, optional DLLs).
    REPO = Path(getattr(sys, "_MEIPASS", str(HERE))).resolve()
    TOOLS = REPO
    SDK = REPO
else:
    # The tool normally lives in <repo>/tools/osmo_adb_persist. If it is copied
    # elsewhere, point OSMO_REPO_ROOT at a checkout containing tools/osmo_usb_root.py,
    # tools/device_deploy.py and third_party/osmo360_driver/.
    REPO = Path(os.environ.get("OSMO_REPO_ROOT", str(HERE.parents[1]))).resolve()
    TOOLS = REPO / "tools"
    SDK = REPO / "third_party/osmo360_driver"
    for _dep in (TOOLS / "osmo_usb_root.py", TOOLS / "device_deploy.py", SDK):
        if not _dep.exists():
            raise SystemExit(
                f"missing dependency {_dep}; run from the repository's tools/osmo_adb_persist "
                "directory or set OSMO_REPO_ROOT to the repository root"
            )
    for p in (str(TOOLS), str(SDK)):
        if p not in sys.path:
            sys.path.insert(0, p)

import osmo_usb_root as usb  # noqa: E402

VERSION = (HERE / "VERSION").read_text(encoding="utf-8").strip() if (HERE / "VERSION").exists() else "1.0.0"
DEVICE_SCRIPT = HERE / "device" / "osmo_adb_enable.sh"
REMOTE_DIR = "/data/osmo_adb_persist"
REMOTE_SCRIPT = f"{REMOTE_DIR}/osmo_adb_enable.sh"
BACKUP = f"{REMOTE_DIR}/backup/init.post_boot_product_post.sh.before"
HOOK = "/etc/init.post_boot_product_post.sh"
MARKER = "osmo_adb_persist_autostart"
HOOK_LINE = f"/bin/sh {REMOTE_SCRIPT} >/dev/null 2>&1 &"
GADGET = "/sys/kernel/config/usb_gadget/g1"
EXPECTED_SYS_SHA = "f2fc2a40b8c10b0d1a8289089bb0ab6700372fa062404f44c3dcac00ad513029"
ADB_PRODUCT = "qcs8550_oq101"


def script_sha256() -> str:
    return hashlib.sha256(DEVICE_SCRIPT.read_bytes()).hexdigest()


def connect(retries: int = 2, delay: float = 2.0):
    last = None
    for attempt in range(max(1, retries)):
        try:
            return usb.connect_control()
        except BaseException as exc:  # noqa: BLE001 - report the last connection error
            last = exc
            if attempt + 1 < retries:
                time.sleep(delay)
    raise RuntimeError(f"could not open OQ101 D1 channel: {last}")


def close_quietly(cam) -> None:
    try:
        cam.close()
    except Exception:
        pass


def d1_run(control, cmd: str, *, timeout_ms: int = 8000) -> None:
    raw = cmd.encode("ascii")
    if not 1 <= len(raw) <= 500:
        raise ValueError(f"internal D1 command must be 1..500 ASCII bytes, got {len(raw)}: {cmd[:80]!r}")
    usb.run(control, cmd, timeout_ms=timeout_ms)


def check(control, label: str, cmd: str, timeout_ms: int = 5000) -> bool:
    return usb.check_cmd(control, label, cmd, timeout_ms=timeout_ms)


def preflight(control, *, force: bool = False) -> bool:
    print("== preflight ==")
    checks = [
        ("D1 shell is uid 0", 'test "$(id -u)" = "0"'),
        ("firmware /usr/bin/dji_sys matches stock V01.03.0870",
         f"sha256sum /usr/bin/dji_sys 2>/dev/null | grep -q '^{EXPECTED_SYS_SHA}'"),
        ("/sbin/adbd exists", "test -x /sbin/adbd"),
        ("/dev/usb-ffs/adb FunctionFS directory exists", "test -d /dev/usb-ffs/adb"),
        ("configfs gadget g1 c.1 exists", f"test -d {GADGET}/configs/c.1"),
        ("gadget function ffs.adb exists", f"test -d {GADGET}/functions/ffs.adb"),
        ("stock 8008 BULK script exists", "test -x /sbin/usb/compositions/8008"),
        ("stock post-boot hook exists", f"test -f {HOOK}"),
        ("device python3 exists (D1 upload dependency)", "command -v python3 >/dev/null 2>&1"),
        ("device readlink exists (dynamic USB slot)", "command -v readlink >/dev/null 2>&1"),
        ("device pidof exists", "command -v pidof >/dev/null 2>&1"),
        ("device pkill exists", "command -v pkill >/dev/null 2>&1"),
        ("device sha256sum exists", "command -v sha256sum >/dev/null 2>&1"),
    ]
    ok = True
    for label, cmd in checks:
        if not check(control, label, cmd):
            ok = False
    if not ok and not force:
        print("preflight failed: target is not the tested stock OQ101 firmware or lacks required interfaces")
    elif not ok and force:
        print("WARNING: preflight failed but --force was given; continuing")
    return ok


def verify_checks(control) -> bool:
    print("== persistent ADB status ==")
    sha = script_sha256()
    checks = [
        ("persistent helper installed", f"test -x {REMOTE_SCRIPT}"),
        ("persistent helper hash matches tool", f"sha256sum {REMOTE_SCRIPT} 2>/dev/null | grep -q '^{sha}'"),
        ("boot hook marker installed once",
         f"test \"$(grep -c {MARKER} {HOOK} 2>/dev/null)\" = \"1\""),
        ("boot hook command line present", f"grep -Fq {REMOTE_SCRIPT} {HOOK}"),
        ("stock BULK config string intact",
         f"test \"$(cat {GADGET}/configs/c.1/strings/0x409/configuration 2>/dev/null)\" = \"BULK\""),
        ("ffs.adb linked into active gadget",
         f"ls -l {GADGET}/configs/c.1/f* 2>/dev/null | grep -q -- '-> .*ffs.adb'"),
        ("adbd running", "pidof adbd >/dev/null 2>&1"),
        ("USB UDC bound", f"test -n \"$(cat {GADGET}/UDC 2>/dev/null)\""),
    ]
    ok = True
    for label, cmd in checks:
        if not check(control, label, cmd):
            ok = False
    return ok


# --------------------------------------------------------------------------- host adb helpers

def quote_arg(arg: str) -> str:
    """Quote a command argument for the host shell convention (for printed hints only)."""
    return subprocess.list2cmdline([arg]) if os.name == "nt" else shlex.quote(arg)


def adb_binary() -> str | None:
    candidates: list[str | None] = [os.environ.get("OSMO_ADB_BIN")]
    if FROZEN:
        exe_name = "adb.exe" if os.name == "nt" else "adb"
        for base in (Path(sys.executable).resolve().parent, Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent))).resolve()):
            candidates.append(str(base / exe_name))
    candidates.append(shutil.which("adb"))
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("USERPROFILE"), os.environ.get("ProgramFiles")):
            if base:
                candidates.extend([
                    str(Path(base) / "Android" / "Sdk" / "platform-tools" / "adb.exe"),
                    str(Path(base) / "Android" / "android-sdk" / "platform-tools" / "adb.exe"),
                    str(Path(base) / "platform-tools" / "adb.exe"),
                ])
        candidates.extend([r"C:\Android\platform-tools\adb.exe", r"C:\platform-tools\adb.exe"])
    candidates.extend(["/opt/homebrew/bin/adb", "/usr/local/bin/adb", "/opt/local/bin/adb"])
    for cand in candidates:
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def adb_online() -> tuple[list[dict[str, str]], str]:
    """Return online adb devices as dicts with serial/product from `adb devices -l`."""
    adb = adb_binary()
    if not adb:
        return [], "adb binary not found in PATH (or OSMO_ADB_BIN)"
    try:
        proc = subprocess.run([adb, "devices", "-l"], capture_output=True, text=True, timeout=10)
    except Exception as exc:  # noqa: BLE001
        return [], f"adb devices -l failed: {exc}"
    online: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[1] != "device":
            continue
        info = {"serial": parts[0], "raw": line}
        for token in parts[2:]:
            if token.startswith("product:"):
                info["product"] = token.split(":", 1)[1]
        online.append(info)
    return online, (proc.stdout + proc.stderr).strip()


def pick_adb_device(
    devices: list[dict[str, str]], serial: str | None = None
) -> tuple[dict[str, str] | None, str]:
    """Choose the intended Osmo device instead of blindly using the first online device."""
    if serial:
        for dev in devices:
            if dev["serial"] == serial:
                return dev, f"selected by --serial {serial}"
        return None, f"--serial {serial} is not online"
    if not devices:
        return None, "no online ADB device"
    preferred = [d for d in devices if d.get("product") == ADB_PRODUCT]
    if len(preferred) == 1:
        return preferred[0], f"matched product:{ADB_PRODUCT}"
    if len(preferred) > 1:
        return None, f"multiple product:{ADB_PRODUCT} devices online; use --serial"
    if len(devices) == 1:
        return devices[0], "only one ADB device online"
    return None, f"multiple ADB devices online ({', '.join(d['serial'] for d in devices)}); use --serial"


def adb_root_check(serial: str) -> tuple[bool, str]:
    adb = adb_binary()
    if not adb:
        return False, "adb binary not found in PATH (or OSMO_ADB_BIN)"
    try:
        proc = subprocess.run([adb, "-s", serial, "shell", "id"], capture_output=True, text=True, timeout=10)
    except Exception as exc:  # noqa: BLE001
        return False, f"adb shell failed: {exc}"
    out = (proc.stdout + proc.stderr).strip()
    return ("uid=0(root)" in out), out


# --------------------------------------------------------------------------- commands

def cmd_check(args) -> int:
    cam, control = connect(args.connect_retries)
    try:
        usb.require_root(control)
        ok = preflight(control, force=False)
    finally:
        close_quietly(cam)
    return 0 if ok else 1


def cmd_status(args) -> int:
    cam, control = connect(args.connect_retries)
    try:
        usb.require_root(control)
        ok = verify_checks(control)
    finally:
        close_quietly(cam)
    devices, detail = adb_online()
    if devices:
        summary = ", ".join(f"{d['serial']}({d.get('product', 'unknown')})" for d in devices)
        print(f"[INFO] host adb sees online device(s): {summary}")
    else:
        print(f"[INFO] host adb sees no online device ({detail.splitlines()[0] if detail else 'no detail'})")
    return 0 if ok else 1


def cmd_install(args) -> int:
    cam, control = connect(args.connect_retries)
    try:
        usb.require_root(control)
        pre = preflight(control, force=args.force)
        if not pre and not args.force:
            return 1

        print("== install persistent ADB ==")
        d1_run(control, f"mkdir -p {REMOTE_DIR} {REMOTE_DIR}/backup")
        usb.put_file(control, DEVICE_SCRIPT, REMOTE_SCRIPT)
        d1_run(control, f"chmod 0755 {REMOTE_SCRIPT}; sh -n {REMOTE_SCRIPT}")
        print("[ok] helper uploaded and syntax-checked")

        d1_run(control, f"test -f {BACKUP} || cp -p {HOOK} {BACKUP}")
        print(f"[ok] original boot hook backup present at {BACKUP}")

        append_cmd = (
            f"grep -Fq {MARKER} {HOOK} || "
            f"printf '\\n# {MARKER}\\n{HOOK_LINE}\\n' >> {HOOK}"
        )
        d1_run(control, append_cmd)
        d1_run(control, f"sh -n {HOOK}")
        if not check(control, "boot hook marker installed", f"grep -Fq {MARKER} {HOOK}"):
            return 1
        if not check(control, "boot hook command line installed", f"grep -Fq {REMOTE_SCRIPT} {HOOK}"):
            return 1
        print("[ok] boot hook appended (idempotent; existing unrelated hooks preserved)")

        if not args.no_activate:
            act = (
                f"(sleep 1; /bin/sh {REMOTE_SCRIPT}) < /dev/null > /dev/null 2>&1 & "
                "echo osmo_adb_activation_scheduled"
            )
            try:
                d1_run(control, act, timeout_ms=5000)
                print("[ok] live activation scheduled; USB will re-enumerate briefly")
            except Exception as exc:  # USB drops while the helper rebinds UDC; not fatal
                print(f"[info] activation command returned after USB transition: {exc}")

        print("NEXT: wait ~10 s, check `adb devices -l` (expect one `device`), then reboot and run:")
        if FROZEN:
            print(f"  {quote_arg(sys.executable)} verify --wait 90")
        else:
            print(f"  {quote_arg(sys.executable)} {quote_arg(str(Path(__file__).resolve()))} verify --wait 90")
    finally:
        close_quietly(cam)
    return 0


def cmd_uninstall(args) -> int:
    cam, control = connect(args.connect_retries)
    try:
        usb.require_root(control)
        print("== uninstall persistent ADB ==")
        d1_run(control, f"mkdir -p {REMOTE_DIR}")
        d1_run(control, f"grep -Fv {MARKER} {HOOK} | grep -Fv {REMOTE_SCRIPT} > {REMOTE_DIR}/hook.tmp")
        d1_run(control, f"cat {REMOTE_DIR}/hook.tmp > {HOOK}; rm -f {REMOTE_DIR}/hook.tmp; sh -n {HOOK}")
        if not check(control, "boot hook marker removed", f"! grep -Fq {MARKER} {HOOK}"):
            return 1
        if not check(control, "boot hook command line removed", f"! grep -Fq {REMOTE_SCRIPT} {HOOK}"):
            return 1
        d1_run(control, f"rm -f {REMOTE_SCRIPT} {REMOTE_DIR}/adb_autostart.log {REMOTE_DIR}/adbd_stdout.log")
        print("[ok] autostart entry and persistent helper removed; hook backup kept")
        print("[info] current adbd and ffs.adb gadget link remain active until the next reboot.")
        print("NEXT: reboot the camera (for example `adb reboot`) to return to pure stock 8008 BULK.")
    finally:
        close_quietly(cam)
    return 0


def cmd_verify(args) -> int:
    adb_ok = False
    target = None
    reason = "no online ADB device"
    detail = ""
    deadline = time.monotonic() + max(0.0, args.wait)
    if args.wait > 0:
        print(f"waiting up to {args.wait:.0f}s for an online ADB device...")
    while True:
        devices, detail = adb_online()
        target, reason = pick_adb_device(devices, args.serial)
        if target or time.monotonic() >= deadline:
            break
        time.sleep(2.0)
    if target:
        print(
            f"[PASS] host adb target: {target['serial']} "
            f"product={target.get('product', 'unknown')} ({reason})"
        )
        adb_ok, out = adb_root_check(target["serial"])
        print(("[PASS] " if adb_ok else "[FAIL] ") + f"adb shell is uid 0: {out}")
    else:
        first = detail.splitlines()[0] if detail else "no adb output"
        print(f"[FAIL] {reason} (adb: {first})")

    try:
        cam, control = connect(args.connect_retries, delay=2.0)
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] D1 connection failed: {exc}")
        print("RESULT: FAIL")
        return 1
    try:
        try:
            usb.require_root(control)
            d1_ok = verify_checks(control)
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] D1 verification failed: {exc}")
            d1_ok = False
    finally:
        close_quietly(cam)

    ok = adb_ok and d1_ok
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="osmo_adb_persist.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="preflight: verify stock D1 root, firmware hash and ADB prerequisites")
    p.add_argument("--connect-retries", type=int, default=2)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("status", help="show whether persistent ADB is installed and active")
    p.add_argument("--connect-retries", type=int, default=2)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("install", help="install persistent root ADB over stock D1 root")
    p.add_argument("--force", action="store_true", help="continue even if preflight checks fail (unsupported firmware risk)")
    p.add_argument("--no-activate", action="store_true", help="only install files/hook; activate at next reboot")
    p.add_argument("--connect-retries", type=int, default=2)
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("uninstall", help="remove persistent ADB autostart (takes effect after reboot)")
    p.add_argument("--connect-retries", type=int, default=2)
    p.set_defaults(func=cmd_uninstall)

    p = sub.add_parser("verify", help="verify running ADB root and persistent D1-side state")
    p.add_argument("--wait", type=float, default=0.0, help="seconds to wait for an online adb device (e.g. 90 after reboot)")
    p.add_argument("--serial", help="ADB serial to verify when multiple devices are connected")
    p.add_argument("--connect-retries", type=int, default=15)
    p.set_defaults(func=cmd_verify)
    return ap


def main() -> int:
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - top-level CLI error reporting
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
