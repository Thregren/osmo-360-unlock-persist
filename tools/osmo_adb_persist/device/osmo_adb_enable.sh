#!/bin/sh
# Enable persistent root ADB alongside the stock 8008 BULK USB composition on OQ101.
# Installed to /data/osmo_adb_persist/osmo_adb_enable.sh and launched from the
# stock /etc/init.post_boot_product_post.sh boot hook.
#
# Keeps VID:PID 2ca3:0025 and config string "BULK", appends ffs.adb to the active
# config without assuming a fixed function slot (normally f6 on stock 8008), so
# the stock 8008 composition checker treats the gadget as already configured and
# the existing D1 BULK interfaces (f1..f5) keep their interface numbers.
#
# Defaults match OQ101 V01.03.0870. The OSMO_ADB_* variables are expert escape
# hatches for ports to a closely related firmware; the host tool is only tested
# with the defaults below.
G=${OSMO_ADB_GADGET:-/sys/kernel/config/usb_gadget/g1}
D=${OSMO_ADB_DATA_DIR:-/data/osmo_adb_persist}
STOCK_CFG=${OSMO_ADB_STOCK_CONFIG:-BULK}
ADB_FFS_DIR=${OSMO_ADB_USB_FFS_DIR:-/dev/usb-ffs/adb}
ADB_FUNC=${OSMO_ADB_FFS_FUNC:-ffs.adb}
ADBD=${OSMO_ADB_ADBD:-/sbin/adbd}
cd "$G" || exit 1
mkdir -p "$D" 2>/dev/null
LOG="$D/adb_autostart.log"
exec >$LOG 2>&1
echo "=== $(date) uptime=$(cat /proc/uptime) start"
echo "gadget=$G data=$D cfg_expected=$STOCK_CFG ffs_dir=$ADB_FFS_DIR func=$ADB_FUNC adbd=$ADBD"

i=0
cfg=""
while [ $i -lt 60 ]; do
    cfg=$(cat "configs/c.1/strings/0x409/configuration" 2>/dev/null)
    if [ "$cfg" = "$STOCK_CFG" ] && [ -d "$ADB_FFS_DIR" ] && [ -e "functions/$ADB_FUNC" ]; then
        break
    fi
    sleep 1
    i=$((i+1))
done
echo "wait_iters=$i cfg=$cfg"
if [ "$cfg" != "$STOCK_CFG" ]; then
    echo "stock composition $STOCK_CFG not ready; skip"
    exit 0
fi

# Find an existing link to ffs.adb under any function slot; do not assume f6.
existing=""
for l in configs/c.1/f*; do
    [ -L "$l" ] || continue
    tgt=$(readlink "$l" 2>/dev/null)
    case "$tgt" in
        *"/$ADB_FUNC"|"$ADB_FUNC"|"functions/$ADB_FUNC") existing="$l"; break ;;
    esac
done

if [ -n "$existing" ] && pidof adbd >/dev/null 2>&1; then
    echo "already enabled link=$existing adbd=$(pidof adbd)"
    exit 0
fi

udc=$(cat UDC 2>/dev/null)
if [ -z "$udc" ]; then
    udc=$(ls -1 /sys/class/udc 2>/dev/null | grep -v dummy | head -n 1)
fi
echo "udc=$udc"

echo "" > UDC 2>/dev/null
echo "unbind_rc=$?"
sleep 1
pkill adbd 2>/dev/null
sleep 1

if [ -z "$existing" ]; then
    slot=""
    i=1
    while [ $i -le 32 ]; do
        if [ ! -e "configs/c.1/f$i" ] && [ ! -L "configs/c.1/f$i" ]; then
            slot="f$i"
            break
        fi
        i=$((i+1))
    done
    if [ -z "$slot" ]; then
        echo "no free function slot (f1..f32); restoring UDC"
        echo "$udc" > UDC 2>/dev/null
        exit 1
    fi
    ln -s "functions/$ADB_FUNC" "configs/c.1/$slot"
    existing="configs/c.1/$slot"
fi
echo "adb_link=$existing target=$(readlink "$existing" 2>/dev/null)"
echo "links:"
ls -l configs/c.1 | grep -E 'f[0-9]'

("$ADBD" >> "$D/adbd_stdout.log" 2>&1 < /dev/null &)
sleep 2
echo "adbd_before_bind=$(pidof adbd)"
echo "$udc" > UDC 2>/dev/null
echo "bind_rc=$? udc_after=$(cat UDC 2>/dev/null)"
sleep 1
echo "adbd_after=$(pidof adbd) cfg=$(cat configs/c.1/strings/0x409/configuration 2>/dev/null)"
echo "=== $(date) done"
