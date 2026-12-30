#!/usr/bin/env python3
"""ADB-based real-device probe and persistent overlay deployment for OQ101.

No system partition is written.  The payload is stored under /data, staged to
/run by a tiny systemd oneshot service, and the patched warp node is bind-
mounted over the stock file before qmmf-server starts.  /etc is an overlay on
the persistent userdata partition on OQ101, so the unit/drop-in persist.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "remote_dir": "/data/osmo_dual_mod",
    "out_dir": "/mnt/media_rw/emulated/OSMO_DUAL",
    "warp_target": "/usr/lib/camera/components/com.dji.node.warp.so",
}


def find_adb() -> str:
    env = os.environ.get("ADB")
    cands = [env, shutil.which("adb"), str(Path.home() / "Library/Android/sdk/platform-tools/adb"),
             "/opt/homebrew/bin/adb", "/usr/local/bin/adb"]
    for c in cands:
        if c and Path(c).exists():
            return c
    raise SystemExit("adb not found. Install Android platform-tools, e.g. `brew install --cask android-platform-tools`.")


class Adb:
    def __init__(self, serial: str | None):
        self.adb = find_adb()
        self.serial = serial
        self.remote_dir = DEFAULTS["remote_dir"]

    def run(self, args: list[str], check: bool = False, quiet: bool = False) -> subprocess.CompletedProcess:
        cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + args
        if not quiet:
            print("+", " ".join(cmd))
        p = subprocess.run(cmd, text=True, capture_output=True)
        if check and p.returncode != 0:
            raise SystemExit(f"command failed ({p.returncode}): {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
        return p

    def sh(self, command: str, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess:
        return self.run(["shell", command], check=check, quiet=quiet)

    def push(self, src: Path, dst: str, check: bool = True) -> None:
        p = self.run(["push", str(src), dst], quiet=False)
        if check and p.returncode != 0:
            raise SystemExit(f"adb push failed: {src} -> {dst}\n{p.stdout}\n{p.stderr}")

    def select_device(self) -> str:
        p = self.run(["devices", "-l"], quiet=True)
        lines = [ln for ln in p.stdout.splitlines()[1:] if ln.strip()]
        ready = [ln.split()[0] for ln in lines if len(ln.split()) >= 2 and ln.split()[1] == "device"]
        if self.serial:
            if self.serial not in [ln.split()[0] for ln in lines if ln.split()]:
                raise SystemExit(f"device {self.serial} not listed by adb:\n{p.stdout}")
            return self.serial
        if len(ready) == 1:
            self.serial = ready[0]
            return self.serial
        if not ready:
            raise SystemExit("No adb device in 'device' state. Connect OQ101 by USB, unlock/wake it, and run `adb devices -l`:\n" + p.stdout)
        raise SystemExit("Multiple adb devices; choose one with --serial:\n" + p.stdout)

    def ensure_root(self) -> bool:
        p = self.sh("id", check=False, quiet=True)
        out = p.stdout.strip()
        if "uid=0(" not in out:
            self.run(["root"], check=False)
            self.run(["wait-for-device"], check=False)
            p = self.sh("id", check=False, quiet=True)
            out = p.stdout.strip()
        return "uid=0(" in out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def stage_payload(stage: Path) -> list[Path]:
    if stage.exists():
        resolved = stage.resolve()
        if resolved.name != "device_payload" or resolved.parent != (ROOT / "work").resolve():
            raise SystemExit("refusing to clear unexpected stage path")
        shutil.rmtree(resolved)
    stage.mkdir(parents=True)
    overlay = ROOT / "work/build/overlay"
    mapping = {
        "libosmo_dual_mod.so": overlay / "usr/lib/libosmo_dual_mod.so",
        "com.dji.node.warp.so": overlay / "usr/lib/camera/components/com.dji.node.warp.so",
        "osmo_dual_mod.conf": overlay / "system/etc/osmo_dual_mod.conf",
        "osmo_dual_mod_cases.json": overlay / "system/etc/osmo_dual_mod_cases.json",
        "prepare.sh": ROOT / "config/device/prepare.sh",
        "osmo-dual-prepare.service": ROOT / "config/device/osmo-dual-prepare.service",
        "90-osmo-dual.conf": ROOT / "config/device/90-osmo-dual.conf",
    }
    for name, src in mapping.items():
        if not src.exists():
            raise SystemExit(f"missing build input {src}; run `bash tools/build_all.sh` first")
        shutil.copy2(src, stage / name)
    # Device copy of the burst controller uses /data instead of /system/etc for its cases.
    burst = (ROOT / "scripts/osmo_dual_burst.sh").read_text()
    burst = burst.replace("/system/etc/osmo_dual_mod_cases.json", "/data/osmo_dual_mod/osmo_dual_mod_cases.json")
    (stage / "run_burst.sh").write_text(burst)
    for p in stage.iterdir():
        if p.is_file():
            p.chmod(0o755 if p.suffix == ".sh" or p.suffix == ".so" else 0o644)
    files = sorted(p for p in stage.iterdir() if p.is_file())
    lines = [f"{sha256(p)}  {p.name}" for p in files]
    (stage / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    manifest = {
        "schema": "osmo-dual-mod-device-payload/1",
        "source_firmware_package": "dist/V01.03.0870_oq101_dualjpeg_dev.bin",
        "note": "runtime overlay deployment; no system partition modification",
        "files": {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in files},
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return sorted(stage.iterdir())


def cmd_probe(adb: Adb, report_path: Path) -> None:
    adb.select_device()
    out: dict = {"adb_serial": adb.serial}
    r = adb.run(["devices", "-l"], quiet=True)
    out["adb_devices"] = r.stdout.strip()
    id0 = adb.sh("id", check=False, quiet=True)
    out["id_before_root"] = id0.stdout.strip()
    root = adb.ensure_root()
    out["id_after_root"] = adb.sh("id", check=False, quiet=True).stdout.strip()
    out["root"] = root
    commands = {
        "props": "getprop ro.adb.secure; getprop ro.boot.verifiedbootstate; getprop ro.boot.slot_suffix; getprop ro.build.version.release; getprop ro.product.name",
        "cmdline": "cat /proc/cmdline",
        "selinux": "getenforce 2>/dev/null || cat /sys/fs/selinux/enforce 2>/dev/null || true",
        "mounts": "mount",
        "services": "systemctl is-active adbd qmmf-server dji_camera3 2>&1; echo ---; systemctl status qmmf-server --no-pager -l 2>&1 | head -25",
        "space": "df -h /data /run /mnt/media_rw/emulated 2>&1",
        "paths": "ls -ld /etc /data /run /overlay /usr/lib /usr/lib/camera/components; ls -l /usr/lib/camera/components/com.dji.node.warp.so /usr/lib/libturbojpeg.so.0; mountpoint /etc; mountpoint /data; mountpoint /mnt/media_rw/emulated",
        "ab_slot": "/sbin/abctl --boot_slot 2>&1 || true",
        "system_ro": "grep -E ' / | /system_a | /usr ' /proc/mounts | head -10",
        "adb_props": "getprop | grep -i adb | head -20",
    }
    out["checks"] = {}
    for k, c in commands.items():
        p = adb.sh(c, check=False, quiet=True)
        out["checks"][k] = {"rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    mounts = out["checks"]["mounts"]["stdout"]
    out["etc_overlay"] = any(" on /etc type overlay " in ln or " on /etc type overlayfs " in ln for ln in mounts.splitlines())
    out["data_overlay"] = any(" on /data type overlay " in ln or " on /data type overlayfs " in ln for ln in mounts.splitlines())
    out["run_tmpfs"] = any(" on /run type tmpfs " in ln for ln in mounts.splitlines())
    out["system_ro"] = any(" on / " in ln and (" ro," in ln or " ro " in ln) for ln in mounts.splitlines())
    out["ready_for_overlay"] = bool(root and out["etc_overlay"] and out["run_tmpfs"])
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print("\n=== PROBE SUMMARY ===")
    print(json.dumps({k: out[k] for k in ("adb_serial", "root", "etc_overlay", "data_overlay", "run_tmpfs", "system_ro", "ready_for_overlay")}, indent=2))
    print("props:\n" + out["checks"]["props"]["stdout"].strip())
    print("paths:\n" + out["checks"]["paths"]["stdout"].strip())
    print("report:", report_path)
    if not root:
        print("Root adb not available; overlay install will not be attempted.", file=sys.stderr)
        raise SystemExit(2)


def install_overlay(adb: Adb, stage: Path) -> None:
    adb.select_device()
    if not adb.ensure_root():
        raise SystemExit("adb root unavailable; cannot install runtime overlay")
    probe = adb.sh("mount", check=False, quiet=True).stdout
    if not any(" on /etc type overlay " in ln or " on /etc type overlayfs " in ln for ln in probe.splitlines()):
        raise SystemExit("/etc is not an overlay mount; do not write systemd units blindly. Run probe and see FLASHING.md.")
    if not any(" on /run type tmpfs " in ln for ln in probe.splitlines()):
        print("WARNING: /run is not shown as tmpfs; prepare.sh expects an exec-capable /run", file=sys.stderr)

    R = adb.remote_dir
    adb.sh(f"mkdir -p {R} /etc/systemd/system/qmmf-server.service.d", check=True)
    # Preserve unmodified stock artifacts once. Never back up an already bind-mounted patched warp node.
    backup_cmd = (
        f"mkdir -p {R}/backup_stock; "
        f"if [ ! -f {R}/backup_stock/com.dji.node.warp.so ] && ! mountpoint -q {DEFAULTS['warp_target']}; then "
        f"cp {DEFAULTS['warp_target']} {R}/backup_stock/com.dji.node.warp.so; fi; "
        f"if [ ! -f {R}/backup_stock/qmmf-server.service ]; then "
        f"cp /etc/systemd/system/qmmf-server.service {R}/backup_stock/qmmf-server.service; fi; "
        f"ls -l {R}/backup_stock"
    )
    adb.sh(backup_cmd, check=True)

    files = stage_payload(stage)
    for p in files:
        adb.push(p, f"{R}/{p.name}")
    adb.sh(f"chmod 0755 {R}/prepare.sh {R}/run_burst.sh; sync", check=True)

    install_cmd = (
        f"set -e; "
        f"cp {R}/osmo-dual-prepare.service /etc/systemd/system/osmo-dual-prepare.service; "
        f"cp {R}/90-osmo-dual.conf /etc/systemd/system/qmmf-server.service.d/90-osmo-dual.conf; "
        f"chmod 0644 /etc/systemd/system/osmo-dual-prepare.service /etc/systemd/system/qmmf-server.service.d/90-osmo-dual.conf; "
        f"systemctl daemon-reload; "
        f"systemctl stop dji_camera3 qmmf-server 2>/dev/null || true; "
        f"umount {DEFAULTS['warp_target']} 2>/dev/null || true; "
        f"systemctl start osmo-dual-prepare.service; "
        f"echo STAGED:; ls -l /run/osmo_dual_mod; "
        f"grep com.dji.node.warp.so /proc/mounts; "
        f"test -f /run/osmo_dual_mod/libosmo_dual_mod.so; "
        f"test -f /run/osmo_dual_mod/com.dji.node.warp.so"
    )
    p = adb.sh(install_cmd, check=False)
    print(p.stdout)
    if p.returncode != 0:
        raise SystemExit("staging or bind mount failed; qmmf-server was not restarted")

    print("Starting qmmf-server, then dji_camera3 ...")
    adb.sh("systemctl start qmmf-server", check=False)
    p = adb.sh("sleep 2; systemctl is-active qmmf-server; systemctl start dji_camera3; sleep 4; systemctl is-active qmmf-server dji_camera3", check=False)
    print(p.stdout)
    diag = adb.sh(
        "echo '--- journal qmmf ---'; journalctl -u qmmf-server -b -n 35 --no-pager 2>&1 || true; "
        "echo '--- kmsg osmo ---'; dmesg 2>/dev/null | grep -i osmo_dual | tail -10 || true; "
        f"echo '--- output dir ---'; ls -la {DEFAULTS['out_dir']} 2>&1 || true; "
        f"echo '--- active ---'; systemctl is-active qmmf-server dji_camera3 adbd 2>&1",
        check=False,
    )
    print(diag.stdout)
    if "active" not in p.stdout or p.stdout.count("active") < 2:
        raise SystemExit("camera services did not both become active; investigate journal above and run `device_deploy.py uninstall` if needed")
    print("\nOverlay install complete. No system partition was modified.")
    print(f"Output root: {DEFAULTS['out_dir']}")
    print("Next: take one stock 120MP panorama photo, then run `device_deploy.py logs` or `pull`.")


def uninstall(adb: Adb) -> None:
    adb.select_device()
    if not adb.ensure_root():
        raise SystemExit("adb root unavailable")
    cmd = (
        "rm -f /etc/systemd/system/qmmf-server.service.d/90-osmo-dual.conf "
        "/etc/systemd/system/osmo-dual-prepare.service; "
        "rmdir /etc/systemd/system/qmmf-server.service.d 2>/dev/null || true; "
        "systemctl daemon-reload; "
        "systemctl stop dji_camera3 qmmf-server 2>/dev/null || true; "
        "umount /usr/lib/camera/components/com.dji.node.warp.so 2>/dev/null || true; "
        "systemctl start qmmf-server; sleep 2; "
        "systemctl start dji_camera3; sleep 4; "
        "systemctl is-active qmmf-server dji_camera3 2>&1; "
        "mountpoint /usr/lib/camera/components/com.dji.node.warp.so 2>&1 || true"
    )
    p = adb.sh(cmd, check=False)
    print(p.stdout)
    if p.returncode != 0:
        raise SystemExit("uninstall command failed; inspect output and reboot before further camera use")
    print("Runtime overlay removed. Payload and captured output under /data and emulated storage were kept.")


def logs(adb: Adb, pull_dir: Path | None) -> None:
    adb.select_device()
    p = adb.sh(
        f"echo '--- mod.log (tail) ---'; tail -120 {DEFAULTS['out_dir']}/mod.log 2>&1 || true; "
        f"echo '--- files ---'; find {DEFAULTS['out_dir']} -maxdepth 3 -type f 2>/dev/null | tail -80; "
        f"echo '--- active ---'; systemctl is-active qmmf-server dji_camera3 adbd 2>&1; "
        "echo '--- journal tail ---'; journalctl -u qmmf-server -b -n 30 --no-pager 2>&1 || true",
        check=False,
        quiet=True,
    )
    print(p.stdout)
    if pull_dir:
        pull_cmd = ["pull", DEFAULTS["out_dir"], str(pull_dir)]
        q = adb.run(pull_cmd, quiet=False)
        if q.returncode != 0:
            raise SystemExit(f"pull failed:\n{q.stdout}\n{q.stderr}")
        print("pulled to", pull_dir)


def burst(adb: Adb, mode: str) -> None:
    adb.select_device()
    adb.ensure_root()
    print(f"Running burst controller mode={mode}; this will exercise the real camera pipeline.")
    p = adb.sh(f"/bin/sh {adb.remote_dir}/run_burst.sh {mode}", check=False, quiet=False)
    print(p.stdout)
    if p.stderr:
        print(p.stderr, file=sys.stderr)
    raise SystemExit(p.returncode)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", help="adb serial if multiple devices")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_probe = sub.add_parser("probe", help="read-only capability probe (restarts adbd root if needed)")
    p_probe.add_argument("--report", type=Path, default=ROOT / "work/build/device_probe.json")
    sub.add_parser("stage", help="stage local device payload directory without touching a device")
    sub.add_parser("install", help="install persistent /data + /etc-overlay runtime overlay and restart camera")
    sub.add_parser("uninstall", help="remove runtime overlay and restore stock QMMF startup")
    p_logs = sub.add_parser("logs", help="show mod log and optionally pull output directory")
    p_logs.add_argument("--pull", type=Path, default=None)
    p_burst = sub.add_parser("burst", help="run the on-device dji_cst capture controller")
    p_burst.add_argument("mode", nargs="?", default="once", choices=["once", "burst"])
    args = ap.parse_args()

    stage = ROOT / "work/device_payload"
    if args.cmd == "stage":
        files = stage_payload(stage)
        print(f"staged {len(files)} entries in {stage}")
        for f in files:
            print(" ", f.name, f.stat().st_size)
        return

    adb = Adb(args.serial)
    if args.cmd == "probe":
        cmd_probe(adb, args.report)
    elif args.cmd == "install":
        install_overlay(adb, stage)
    elif args.cmd == "uninstall":
        uninstall(adb)
    elif args.cmd == "logs":
        logs(adb, args.pull)
    elif args.cmd == "burst":
        burst(adb, args.mode)


if __name__ == "__main__":
    main()
