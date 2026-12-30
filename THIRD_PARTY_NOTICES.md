# Third-Party Notices

This repository's original code and documentation are released under the MIT
License (see `LICENSE`). The following third-party components are included or
used by the packaged macOS application and source tree.

## hammersmithg1/osmo360_driver

- Source: https://github.com/hammersmithg1/osmo360_driver
- Pinned commit: `d5347e2d18c1e953eacdfe8285a4ff68b8f78abf`
- License: MIT
- Location: `third_party/osmo360_driver/` (license at `third_party/osmo360_driver/LICENSE`)
- Use: USB control-interface transport, D1 diagnostic command session and
  camera reboot helper used to bootstrap persistent ADB.

## Android SDK Platform-Tools (`adb`)

- Source: https://developer.android.com/tools/releases/platform-tools
- Bundled with macOS app: version 37.0.3, universal (x86_64 + arm64) `adb`
- License: Apache License 2.0
- Notice: `tools/osmo_adb_persist/packaging/vendor/macos/platform-tools-NOTICE.txt`
  (also included in the packaged app under `Contents/Resources/licenses/`).
- The packaged app contains an unmodified copy of `adb` only.

## libusb

- Source: https://libusb.info / https://github.com/libusb/libusb
- Bundled version: 1.0.30 (`libusb-1.0.0.dylib` / `libusb-1.0.dylib`, arm64)
- License: GNU Lesser General Public License v2.1 (LGPL-2.1)
- License text: `tools/osmo_adb_persist/packaging/vendor/macos/libusb-COPYING`
- The packaged CLI helper bundles an unmodified copy of the libusb shared
  library. libusb source is available at the URL above.

## PyInstaller

- Source: https://pyinstaller.org
- Version used to build the macOS app: 6.22.3
- License: GPL-2.0-or-later with a special exception permitting distribution of
  bundled applications (the PyInstaller bootloader is embedded in the packaged
  executables). PyInstaller is a build-time dependency and is not otherwise
  included in this repository.
