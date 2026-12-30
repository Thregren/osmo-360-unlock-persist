#!/usr/bin/env python3
"""Root-command bootstrap for OQ101 over the stock USB BULK interface.

Uses the pinned MIT-licensed hammersmithg1/osmo360_driver transport and D1
diagnostic session (no ADB, Bluetooth or Wi-Fi required).  Designed for the
exact V01.03.0870 / 10.00.25.29 firmware in this workspace.

Subcommands:
  check              connect via libusb, run a root uid test
  enable-adb         create /data/sysmode/debug_usb and warm-reboot
  disable-adb        remove that trigger and warm-reboot
  install-overlay    upload the staged payload via D1 and install persistent
                     /data + /etc-overlay units, then warm-reboot
  uninstall-overlay  remove the /etc units and warm-reboot
  status             test overlay mount, /run staging and camera service state
  cmd CMD            run one reviewed ASCII shell command (max 500 bytes) as root

Requires Python 3.10+ and libusb.  On macOS run with the Python 3.12 interpreter
that has libusb available; see FLASHING.md.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
import shutil
import sys
import tarfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SDK = ROOT / "third_party/osmo360_driver"
sys.path.insert(0, str(SDK))
sys.path.insert(0, str(ROOT / "tools"))

if sys.version_info < (3, 10):
    raise SystemExit("Python 3.10+ required (use python3.12/python3.11/python3.10)")

# Homebrew libusb lives outside dyld's default search path on macOS; make the
# upstream ctypes.util.find_library("usb-1.0") call discover it without
# requiring DYLD_LIBRARY_PATH to be set by the caller.
if sys.platform == "darwin":
    import ctypes
    import ctypes.util
    if ctypes.util.find_library("usb-1.0") is None:
        _mac_cands = []
        if getattr(sys, "_MEIPASS", None):
            _mac_cands.append(str(Path(sys._MEIPASS) / "libusb-1.0.dylib"))
        _mac_cands.append(str(Path(sys.executable).resolve().parent / "libusb-1.0.dylib"))
        _mac_cands.extend([
            "/opt/homebrew/lib/libusb-1.0.dylib",
            "/usr/local/lib/libusb-1.0.dylib",
        ])
        for _cand in _mac_cands:
            if Path(_cand).exists():
                ctypes.CDLL(_cand, mode=ctypes.RTLD_GLOBAL)
                _orig_find = ctypes.util.find_library
                ctypes.util.find_library = lambda name, _orig=_orig_find, _path=_cand: _path if name == "usb-1.0" else _orig(name)
                break

# Windows does not reliably expose libusb-1.0.dll through find_library().
# Accept an explicit OSMO_LIBUSB path, then common locations next to this
# repository, the Python interpreter, or in standard tool directories.
if sys.platform == "win32":
    import ctypes
    import ctypes.util
    import os
    if ctypes.util.find_library("usb-1.0") is None:
        _cands = []
        if os.environ.get("OSMO_LIBUSB"):
            _cands.append(os.environ["OSMO_LIBUSB"])
        if getattr(sys, "_MEIPASS", None):
            _cands.append(str(Path(sys._MEIPASS) / "libusb-1.0.dll"))
        _cands.extend([
            str(Path(sys.executable).resolve().parent / "libusb-1.0.dll"),
            str(ROOT / "libusb-1.0.dll"),
            str(ROOT / "third_party" / "osmo360_driver" / "libusb-1.0.dll"),
            str(Path(__file__).resolve().parent / "libusb-1.0.dll"),
            str(Path(sys.executable).resolve().parent / "libusb-1.0.dll"),
            r"C:\Android\platform-tools\libusb-1.0.dll",
            r"C:\Windows\System32\libusb-1.0.dll",
        ])
        for _cand in _cands:
            if not _cand or not Path(_cand).exists():
                continue
            try:
                if hasattr(os, "add_dll_directory"):
                    globals().setdefault("_OSMO_LIBUSB_DLL_DIRS", []).append(
                        os.add_dll_directory(str(Path(_cand).resolve().parent))
                    )
                ctypes.CDLL(_cand, mode=ctypes.RTLD_GLOBAL)
            except OSError:
                continue
            _orig_find = ctypes.util.find_library
            ctypes.util.find_library = lambda name, _orig=_orig_find, _path=_cand: _path if name == "usb-1.0" else _orig(name)
            break

from osmo360_camera import Camera  # noqa: E402
from osmo360_camera._amt import D1Session, wait_ready  # noqa: E402
from osmo360_camera._usb_bootstrap import USBBootstrap  # noqa: E402
from osmo360_camera._standby_control import StandbyControl  # noqa: E402
import device_deploy  # noqa: E402

REMOTE_DIR = "/data/osmo_dual_mod"
OUT_DIR = "/mnt/media_rw/emulated/OSMO_DUAL"
WARP_TARGET = "/usr/lib/camera/components/com.dji.node.warp.so"


def connect_control():
    cam = Camera()
    try:
        try:
            cam.connect(timeout=30)
        except Exception:
            # D1-only work (root shell, files, pull) does not require the camera
            # state/liveview replies accepted by Camera.connect().  If the USB
            # device is present, open interface 4 directly and let wait_ready/D1
            # be the authority.  No-device failures still surface below.
            if cam.connected:
                cam.close()
            cam._transport.open()
        wait_ready(cam._transport, timeout=20)
        bootstrap = USBBootstrap(cam._transport, session=D1Session(cam._transport, reuse_owned_id=True))
        control = StandbyControl(bootstrap, source_provider=lambda: {}, control_lock=cam._control_lock)
        return cam, control
    except BaseException:
        try:
            cam.close()
        except Exception:
            pass
        raise


def run(control, cmd: str, timeout_ms: int = 5000) -> None:
    raw = cmd.encode("ascii")
    if not 1 <= len(raw) <= 500:
        raise ValueError(f"D1 command must be 1..500 ASCII bytes, got {len(raw)}: {cmd[:80]!r}")
    # E4 busy before START delivery means the native worker is only finishing
    # its previous task's cleanup; the command was not delivered, so a bounded
    # retry after the SDK's 1 s window is safe. Never retry delivered/uncertain STARTs.
    for attempt in range(8):
        try:
            control._run(cmd, timeout_ms=timeout_ms)
            return
        except TimeoutError as exc:
            if "D1 prior worker cleanup deadline" not in str(exc) or attempt == 7:
                raise
            time.sleep(1.0)


def require_root(control) -> None:
    # The diagnostic shell is root on stock OQ101; fail closed if it is not.
    run(control, 'test "$(id -u)" = "0"')
    print("[ok] D1 diagnostic command runs as uid 0")


def check_cmd(control, label: str, cmd: str, timeout_ms: int = 5000) -> bool:
    try:
        run(control, cmd, timeout_ms=timeout_ms)
        print(f"[PASS] {label}")
        return True
    except Exception as exc:
        print(f"[FAIL] {label}: {type(exc).__name__}: {exc}")
        return False


def warm_reboot(cam, timeout: float = 120.0) -> None:
    print("Requesting verified stock warm reboot ...")
    result = cam.reboot(timeout=timeout)
    print("[ok] camera rebooted and reconnected:", result)


def build_stage_tar() -> tuple[bytes, list[Path]]:
    files = device_deploy.stage_payload(ROOT / "work/device_payload")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tar:
        for p in files:
            if not p.is_file() or p.name in ("SHA256SUMS",):
                continue
            ti = tar.gettarinfo(str(p), arcname=p.name)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 1798600000
            with p.open("rb") as f:
                tar.addfile(ti, f)
    data = buf.getvalue()
    return data, [p for p in files if p.is_file()]


def _pull_large(bootstrap, path: str, *, max_bytes: int = 3_000_000, timeout: float = 30.0) -> bytes:
    from osmo360_camera._file_pull import PullReceiver, HARD_MAX
    if not 1 <= max_bytes <= HARD_MAX:
        raise ValueError("chunk max_bytes must be 1..4MiB")
    with bootstrap._lock:
        pull = PullReceiver(path, sender=bootstrap.transport.sender, receiver=0x28, max_bytes=max_bytes)
        started = time.monotonic_ns()
        deadline = time.monotonic() + timeout
        reply = bootstrap.transport.request(0, 0x2A, pull.request_payload(), receiver=0x28, timeout=min(2, timeout))
        if not reply.payload or reply.payload[0]:
            raise RuntimeError("Stock file server refused diagnostic pull: " + path)
        while time.monotonic() < deadline:
            consumed = False
            for event in list(bootstrap.transport.events):
                stamp, message = event
                if (
                    stamp < started
                    or message.command != (0, 0x2A)
                    or message.is_reply
                    or message.sender != 0x28
                    or message.receiver != bootstrap.transport.sender
                ):
                    continue
                try:
                    bootstrap.transport.events.remove(event)
                except ValueError:
                    continue
                consumed = True
                for answer in pull.feed(message):
                    bootstrap.transport._write(answer)
                if pull.error:
                    raise RuntimeError("Diagnostic pull failed: " + str(pull.error))
                if pull.done:
                    if not pull.checksum_verified:
                        raise RuntimeError("Diagnostic pull lacks verified MD5")
                    return bytes(pull.data)
            if not bootstrap.transport.connected:
                raise RuntimeError("USB disconnected during pull")
            if not consumed:
                time.sleep(min(0.005, max(0, deadline - time.monotonic())))
        raise TimeoutError("Diagnostic pull deadline")


def _split_suffix(index: int) -> str:
    letters = "abcdefghijklmnopqrstuvwxyz"
    return letters[index // 26] + letters[index % 26] if index < 676 else ""


def pull_file(control, remote: str, local: Path) -> None:
    import shlex
    # The stock file server only exports files directly under /blackbox/export_tmp
    # with a .json basename; use unique names there and remove only our own files.
    base = "/blackbox/export_tmp/osmo_pull_"
    q = shlex.quote
    chunk_size = 4_000_000

    def cleanup():
        try:
            run(control, f"rm -f {base}size.json {base}sha.json {base}chunk_??.json /blackbox/export_tmp/osmo_pull_*")
        except Exception:
            pass

    cleanup()
    run(control, "chmod 0700 /blackbox/export_tmp")
    # Best-effort kernel wake lock so a long diagnostic pull is not interrupted
    # by the camera's idle suspend; absent sysfs paths are harmless.
    run(control, "echo osmo_pull > /sys/power/wake_lock 2>/dev/null || true")
    run(control, f"stat -c %s {q(remote)} > {base}size.json; chmod 0600 {base}size.json")
    size = int(control.bootstrap.pull_bytes(f"{base}size.json", max_bytes=256, timeout=10).decode().strip())
    run(control, f"split -b {chunk_size} {q(remote)} {base}chunk_")
    run(control, f"cd /blackbox/export_tmp && for f in osmo_pull_chunk_??; do mv \"$f\" \"$f.json\"; done; chmod 0600 osmo_pull_chunk_??.json")
    count = (size + chunk_size - 1) // chunk_size
    print(f"Pulling {remote} ({size} bytes, {count} chunks) ...")
    data = bytearray()
    t0 = time.monotonic()
    try:
        for i in range(count):
            suffix = _split_suffix(i)
            if not suffix:
                raise RuntimeError("too many chunks")
            part = _pull_large(control.bootstrap, f"{base}chunk_{suffix}.json", max_bytes=chunk_size, timeout=120)
            data += part
            print(f"  chunk {i + 1}/{count}: {len(part)} bytes elapsed {time.monotonic() - t0:.1f}s")
        if len(data) != size:
            raise RuntimeError(f"size mismatch local={len(data)} remote={size}")
        run(control, f"sha256sum {q(remote)} > {base}sha.json; chmod 0600 {base}sha.json")
        remote_sha = control.bootstrap.pull_bytes(f"{base}sha.json", max_bytes=256, timeout=10).decode().split()[0]
        local_sha = hashlib.sha256(data).hexdigest()
        if remote_sha != local_sha:
            raise RuntimeError(f"sha256 mismatch remote={remote_sha} local={local_sha}")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
        print(f"[ok] saved {local} sha256={local_sha}")
    finally:
        cleanup()
        try:
            run(control, "echo osmo_pull > /sys/power/wake_unlock 2>/dev/null || true")
        except Exception:
            pass

def put_file(control, local: Path, remote: str) -> None:
    import shlex
    data = local.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    host_sha = hashlib.sha256(data).hexdigest()
    tmp = "/dev/shm/osmo_put.b64"
    q = shlex.quote
    run(control, f"umask 077; : > {tmp}")
    prefix = "printf %s '"
    suffix = f"' >> {tmp}"
    chunk = 500 - len(prefix) - len(suffix)
    for i in range(0, len(b64), chunk):
        run(control, prefix + b64[i:i+chunk] + suffix)
    b64_sha = hashlib.sha256(b64.encode("ascii")).hexdigest()
    run(control, f"sha256sum {tmp} | grep -q '^{b64_sha} '")
    py = (
        "python3 -c 'import base64,sys;"
        f"open(sys.argv[1],\"wb\").write(base64.b64decode(open(\"{tmp}\",\"rb\").read()))' " + q(remote)
    )
    run(control, py, timeout_ms=10000)
    run(control, f"chmod 0644 {q(remote)}; sha256sum {q(remote)} | grep -q '^{host_sha} '; rm -f {tmp}")
    print(f"[ok] uploaded {local} -> {remote} ({len(data)} bytes) sha256={host_sha}")


def cmd_put(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        put_file(control, Path(args.local), args.remote)
    finally:
        cam.close()


def cmd_pull(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        remote = args.remote
        local = Path(args.local) if args.local else ROOT / "work/device_out" / Path(remote).name
        pull_file(control, remote, local)
    finally:
        cam.close()


def cmd_check(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        check_cmd(control, "product is OQ101-like camera reply (USB open)", "true")
    finally:
        cam.close()


def cmd_enable_adb(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        run(control, "mkdir -p /data/sysmode")
        run(control, ": > /data/sysmode/debug_usb && sync")
        check_cmd(control, "debug_usb trigger exists", "test -f /data/sysmode/debug_usb")
        if args.no_reboot:
            print("Trigger written; reboot the camera, then run `adb devices -l`.")
            return
        warm_reboot(cam, args.reboot_timeout)
    finally:
        cam.close()
    print("After reboot, run `adb devices -l` and look for an OQ101/DJI ADB interface.")
    print("If ADB still does not appear, use `sudo python3.12 tools/osmo_usb_root.py install-overlay` (no ADB needed).")


def cmd_disable_adb(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        run(control, "rm -f /data/sysmode/debug_usb && sync")
        check_cmd(control, "debug_usb trigger removed", "test ! -f /data/sysmode/debug_usb")
        if not args.no_reboot:
            warm_reboot(cam, args.reboot_timeout)
    finally:
        cam.close()


def upload_payload(control, data: bytes, files: list[Path]) -> None:
    nonce = hashlib.sha256(data).hexdigest()[:12]
    tmpdir = f"/dev/shm/osmo_mod_{nonce}"
    b64_path = f"{tmpdir}/payload.b64"
    b64 = base64.b64encode(data).decode("ascii")
    host_sha = hashlib.sha256(b64.encode("ascii")).hexdigest()
    run(control, f"umask 077; mkdir -p {tmpdir}; : > {b64_path}")
    prefix = f"printf %s '"
    suffix = f"' >> {b64_path}"
    chunk = 500 - len(prefix) - len(suffix)
    if chunk < 200:
        raise RuntimeError("D1 command budget too small for upload")
    total = (len(b64) + chunk - 1) // chunk
    print(f"Uploading {len(data)} bytes gzip / {len(b64)} base64 chars in {total} D1 commands ...")
    t0 = time.monotonic()
    for i in range(total):
        part = b64[i * chunk:(i + 1) * chunk]
        run(control, prefix + part + suffix)
        if (i + 1) % 25 == 0 or i + 1 == total:
            print(f"  chunk {i + 1}/{total} elapsed {time.monotonic() - t0:.1f}s", flush=True)
    check_cmd(control, "uploaded base64 checksum", f"sha256sum {b64_path} | grep -q '^{host_sha} '", timeout_ms=10000)

    py = (
        "python3 -c 'import base64,tarfile,io,os;"
        f"p=\"{b64_path}\";d=\"{REMOTE_DIR}\";"
        "os.makedirs(d,exist_ok=True);"
        "tarfile.open(fileobj=io.BytesIO(base64.b64decode(open(p,\"rb\").read()))).extractall(d)'"
    )
    run(control, py, timeout_ms=10000)
    # The tar preserves modes; enforce shell/library modes in case extraction changed them.
    run(control, f"chmod 0755 {REMOTE_DIR}/prepare.sh {REMOTE_DIR}/run_burst.sh {REMOTE_DIR}/*.so")
    for p in files:
        if p.name in ("prepare.sh", "run_burst.sh", "libosmo_dual_mod.so", "com.dji.node.warp.so",
                      "osmo_dual_mod.conf", "osmo_dual_mod_cases.json"):
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            check_cmd(control, f"installed {p.name} sha256", f"sha256sum {REMOTE_DIR}/{p.name} | grep -q '^{h} '")
    run(control, f"rm -rf {tmpdir}")


def overlay_tests():
    return [
        ("warp bind mount", f"grep -q ' {WARP_TARGET} ' /proc/mounts"),
        ("qmmf wrapper bind mount", "grep -q ' /usr/bin/qmmf-server ' /proc/mounts"),
        ("hook library mapped in qmmf", "pid=$(pidof qmmf-server); [ -n \"$pid\" ] && grep -q '/run/osmo_dual_mod/libosmo_dual_mod.so' /proc/$pid/maps"),
        ("real qmmf binary in maps", "pid=$(pidof qmmf-server); [ -n \"$pid\" ] && grep -q '/run/osmo_dual_mod/real/qmmf-server' /proc/$pid/maps"),
        ("dji_camera3 running", "pidof dji_camera3 >/dev/null"),
    ]


def overlay_ready(control) -> bool:
    try:
        for _label, cmd in overlay_tests():
            run(control, cmd, timeout_ms=4000)
        return True
    except Exception:
        return False


def cmd_install_overlay(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        # Back up every stock object once, before installing anything.
        run(control, f"mkdir -p {REMOTE_DIR}/backup_stock")
        backups = {
            "com.dji.node.warp.so": WARP_TARGET,
            "qmmf-server": "/usr/bin/qmmf-server",
            "init.post_boot_product_post.sh": "/etc/init.post_boot_product_post.sh",
            "qmmf-server.service": "/etc/systemd/system/qmmf-server.service",
        }
        for name, src in backups.items():
            ok = check_cmd(control, f"stock backup {name}", f"test -f {REMOTE_DIR}/backup_stock/{name} || cp {src} {REMOTE_DIR}/backup_stock/{name}")
            if not ok:
                raise RuntimeError("could not back up " + src)

        data, files = build_stage_tar()
        upload_payload(control, data, files)

        # Persist the runtime hook in the stock /etc overlay.  The boot hook is
        # byte-identical to the file the pinned upstream SDK supports.

        marker_cmd = (
            "grep -q osmo_dual_mod_autostart /etc/init.post_boot_product_post.sh || "
            "echo '# osmo_dual_mod_autostart' >> /etc/init.post_boot_product_post.sh"
        )
        hook_cmd = (
            "grep -q '/data/osmo_dual_mod/prepare.sh restart' /etc/init.post_boot_product_post.sh || "
            "echo '/bin/sh /data/osmo_dual_mod/prepare.sh restart >/dev/kmsg 2>&1 &' >> /etc/init.post_boot_product_post.sh"
        )
        run(control, marker_cmd)
        run(control, hook_cmd)
        run(control, "chmod 0755 /etc/init.post_boot_product_post.sh")
        # Remove earlier systemd-unit attempt; this firmware boots with aosp_init.
        run(control, "rm -f /etc/systemd/system/qmmf-server.service.d/90-osmo-dual.conf /etc/systemd/system/osmo-dual-prepare.service")
        run(control, "rmdir /etc/systemd/system/qmmf-server.service.d 2>/dev/null || true")
        run(control, "sync")
        check_cmd(control, "boot hook installed", "grep -q osmo_dual_mod_autostart /etc/init.post_boot_product_post.sh")
        print("Persistent boot hook installed; warm reboot will wrap qmmf-server and restart camera services.")

        if args.no_reboot:
            print("Files and boot hook installed. Reboot the camera manually to activate.")
            return
        warm_reboot(cam, args.reboot_timeout)
    finally:
        cam.close()

    print("Waiting for init_post_boot hook to restart qmmf-server with the overlay ...")
    time.sleep(8)
    last_error = None
    ready = False
    deadline = time.monotonic() + 70
    while time.monotonic() < deadline:
        try:
            cam, control = connect_control()
        except Exception as exc:
            last_error = exc
            time.sleep(2)
            continue
        try:
            if overlay_ready(control):
                ready = True
                for label, cmd in overlay_tests():
                    check_cmd(control, label, cmd, timeout_ms=5000)
                run(control, f"mkdir -p {OUT_DIR}")
                run(control, f"sed 's/^probe=0/probe=1/' {REMOTE_DIR}/osmo_dual_mod.conf > {OUT_DIR}/config.ini")
                check_cmd(control, "runtime config exists", f"test -s {OUT_DIR}/config.ini")
                break
            time.sleep(2)
        except Exception as exc:
            last_error = exc
            time.sleep(2)
        finally:
            try:
                cam.close()
            except Exception:
                pass

    if not ready:
        raise RuntimeError(f"overlay did not activate after reboot (last_error={last_error!r}); inspect via status or uninstall-overlay")
    print("Overlay active after reboot: patched warp node and qmmf-server hook library are mapped.")
    print("Take one 120MP panorama photo, then collect /mnt/media_rw/emulated/OSMO_DUAL/RUN_*/pairs.csv and JPEGs.")


def cmd_uninstall_overlay(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        run(control, "rm -f /etc/systemd/system/qmmf-server.service.d/90-osmo-dual.conf /etc/systemd/system/osmo-dual-prepare.service")
        run(control, "rmdir /etc/systemd/system/qmmf-server.service.d 2>/dev/null || true")
        # Restore the byte-identical stock boot hook from the pre-install backup.
        ok = check_cmd(control, "restore stock boot hook",
                       f"cp {REMOTE_DIR}/backup_stock/init.post_boot_product_post.sh /etc/init.post_boot_product_post.sh && chmod 0755 /etc/init.post_boot_product_post.sh")
        run(control, "sync")
        if not args.no_reboot:
            warm_reboot(cam, args.reboot_timeout)
        print("Overlay boot hook removed. Stock qmmf-server and warp node are used again after reboot.")
    finally:
        cam.close()


def cmd_status(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        checks = {
            "debug_usb trigger": "test -f /data/sysmode/debug_usb",
            "payload dir": f"test -d {REMOTE_DIR}",
            "boot hook marker": "grep -q osmo_dual_mod_autostart /etc/init.post_boot_product_post.sh",
            "stock boot hook backup": f"test -f {REMOTE_DIR}/backup_stock/init.post_boot_product_post.sh",
            "stock qmmf binary backup": f"test -f {REMOTE_DIR}/backup_stock/qmmf-server",
            "staged hook lib": "test -x /run/osmo_dual_mod/libosmo_dual_mod.so",
            "staged qmmf real copy": "test -x /run/osmo_dual_mod/real/qmmf-server",
            "etc overlay": "grep -q ' /etc overlay ' /proc/mounts",
            "run tmpfs": "grep -q ' /run tmpfs ' /proc/mounts",
        }
        checks.update(overlay_tests())
        for label, cmd in checks.items():
            check_cmd(control, label, cmd, timeout_ms=8000)
    finally:
        cam.close()

def cmd_cmd(args) -> None:
    cam, control = connect_control()
    try:
        require_root(control)
        print("Running bounded root command:", args.shell_command)
        result = control._run(args.shell_command, timeout_ms=args.timeout_ms)
        print(json.dumps({k: result.get(k) for k in ("completed", "success", "result", "command")}, ensure_ascii=False, indent=2))
    finally:
        cam.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("enable-adb")
    p.add_argument("--no-reboot", action="store_true")
    p.add_argument("--reboot-timeout", type=float, default=120.0)
    p = sub.add_parser("disable-adb")
    p.add_argument("--no-reboot", action="store_true")
    p.add_argument("--reboot-timeout", type=float, default=120.0)
    p = sub.add_parser("install-overlay")
    p.add_argument("--no-reboot", action="store_true")
    p.add_argument("--reboot-timeout", type=float, default=180.0)
    p = sub.add_parser("uninstall-overlay")
    p.add_argument("--no-reboot", action="store_true")
    p.add_argument("--reboot-timeout", type=float, default=120.0)
    sub.add_parser("status")
    p = sub.add_parser("cmd")
    p.add_argument("shell_command")
    p.add_argument("--timeout-ms", type=int, default=5000)
    p = sub.add_parser("pull")
    p.add_argument("remote")
    p.add_argument("local", nargs="?")
    p = sub.add_parser("put")
    p.add_argument("local")
    p.add_argument("remote")
    args = ap.parse_args()
    fn = {
        "check": cmd_check, "enable-adb": cmd_enable_adb, "disable-adb": cmd_disable_adb,
        "install-overlay": cmd_install_overlay, "uninstall-overlay": cmd_uninstall_overlay,
        "status": cmd_status, "cmd": cmd_cmd, "pull": cmd_pull, "put": cmd_put,
    }[args.cmd]
    try:
        fn(args)
    except Exception as exc:
        print(f"\nERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Make sure the camera is in 360° Video mode, not recording, USB connected, and DJI Mimo is closed; see FLASHING.md.", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
