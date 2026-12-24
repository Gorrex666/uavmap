#!/bin/sh
# FPV video on Linux: sets up a Realtek USB Wi-Fi card (RTL8812BU, like the TP-Link Archer T4U v3) as the
# 5.8 GHz receiver for the drone's analog video transmitter (VTX). Once per computer, in the app folder:
#
#   sh packaging/linux/2video_setup.sh          set it up (asks for your password once)
#   sh packaging/linux/2video_setup.sh check    only look: what is ready and what is missing
#   sh packaging/linux/2video_setup.sh update   build kp_live again if uavmap's changes to it are newer (no questions)
#   sh packaging/linux/2video_setup.sh undo     the card is a normal Wi-Fi card again
#
# What it does:
#   1. Builds Kepyur's kp_live (the receiver program) in ~/kepyur, for this computer's processor, with uavmap's
#      changes (packaging/windows/kepyur/kepyur-windows.patch). Needs internet. Built again when that file changes.
#   2. Gives you the card (a udev rule) and keeps Linux's own Wi-Fi driver off it: while that driver has the card,
#      kp_live cannot. This is for every USB Wi-Fi card with this chip; other Wi-Fi is not touched.
# The card then no longer works for Wi-Fi, until "undo". Other folder for Kepyur: KEPYUR_DIR=~/other sh ...
# (written to config.ini [video] kepyur_folder; without KEPYUR_DIR the script looks where that setting says).
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"   # the app folder (this file is in packaging/linux)
KEPYUR_URL="${KEPYUR_URL:-https://github.com/gilankpam/kepyur}"
KEPYUR_COMMIT=aa1d4ef9c52c40589cb1e29ce98d954dcafedbb0   # v0.1.0, the version of the Windows kp_live too
PATCH="$DIR/packaging/windows/kepyur/kepyur-windows.patch"
PY="$DIR/.venv/bin/python"; [ -x "$PY" ] || PY=python3
configured() {   # config.ini [video] kepyur_folder: where the app looks for kp_live (nothing when it cannot be read)
    (cd "$DIR" && "$PY" -c "import os, sys; sys.path.insert(0, 'lib'); import los_settings
print(os.path.expanduser(los_settings.value('video', 'kepyur_folder')))" 2>/dev/null | tail -n 1) || true
}
KEPYUR="${KEPYUR_DIR:-$(configured)}"
KEPYUR="${KEPYUR:-$HOME/kepyur}"
KP="$KEPYUR/build/desktop/kp_live"
MARK="$KEPYUR/.made-by-uavmap"   # in a folder this script made: what it was built from
ETC="${UAVMAP_ETC:-/etc}" SYS="${UAVMAP_SYS:-/sys/bus/usb/devices}" NET="${UAVMAP_NET:-/sys/class/net}"   # others: for the tests
RULE="$ETC/udev/rules.d/70-uavmap-video.rules"   # before 73-seat-late.rules, or "uaccess" does nothing
NODRIVER="$ETC/modprobe.d/uavmap-video.conf"
DRIVERS="rtw88_8822bu 88x2bu"   # Linux's own, and the one from GitHub (DKMS) many people install
CARDS="2357:0115 2357:012d 2357:0138 0bda:b812"   # as video_feed.CARDS

step() { echo; echo "== $*"; }
as_root() { if [ -n "$UAVMAP_ETC" ] || [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
ask() {   # ask "question" default(y|n); without a keyboard: the default
    [ -t 0 ] || { [ "$2" = y ]; return; }
    if [ "$2" = y ]; then printf "%s [Y/n] " "$1"; else printf "%s [y/N] " "$1"; fi
    read -r answer || answer=
    case "${answer:-$2}" in y|Y|s|S) return 0;; *) return 1;; esac
}
find_card() {   # CARD = its folder in /sys, ID, SPEED
    for d in "$SYS"/*; do
        [ -r "$d/idVendor" ] && [ -r "$d/idProduct" ] || continue
        ID="$(cat "$d/idVendor"):$(cat "$d/idProduct")"
        case " $CARDS " in *" $ID "*) CARD="$d"; SPEED="$(cat "$d/speed" 2>/dev/null)"; return 0;; esac
    done
    CARD= ID= SPEED=
    return 1
}
card_net() {   # the network name of the card while a Wi-Fi driver has it (wlx...)
    for n in "$NET"/*; do
        [ -e "$n/device" ] || continue
        case "$(readlink -f "$n/device")/" in "$(readlink -f "$CARD")"/*) basename "$n"; return 0;; esac
    done
    return 1
}
card_node() { printf '/dev/bus/usb/%03d/%03d' "$(cat "$CARD/busnum")" "$(cat "$CARD/devnum")"; }
kp_ready() { [ -x "$KP" ] && grep -aq KP_FRAME_H "$KP"; }   # it knows uavmap's settings
built_from() { echo "$KEPYUR_COMMIT $(cksum < "$PATCH")"; }
kp_current() { [ ! -f "$MARK" ] || [ "$(cat "$MARK")" = "$(built_from)" ]; }   # not made here: not ours to judge

check() {   # what is ready; 0 = everything
    ok=0
    if kp_ready && ! kp_current; then echo "  OLD      kp_live was built for an older uavmap (it takes more of the processor than it has to). Build it again: sh $0"; ok=1
    elif kp_ready; then echo "  OK       kp_live: $KP"
    elif [ -x "$KP" ]; then echo "  MISSING  $KP is there, but without uavmap's settings (quality, black and white...)"; ok=1
    else echo "  MISSING  kp_live ($KP)"; ok=1; fi
    if [ -f "$RULE" ] && [ -f "$NODRIVER" ]; then echo "  OK       the card is set up for video on this computer"
    else echo "  MISSING  the card is still set up for Wi-Fi"; ok=1; fi
    if find_card; then
        if n="$(card_net)"; then echo "  MISSING  card $ID is in use by the Wi-Fi driver ($n)"; ok=1
        elif [ -w "$(card_node)" ]; then echo "  OK       card $ID is plugged in and yours"
        else echo "  MISSING  card $ID is plugged in, but you may not use it: unplug it and plug it in again"; ok=1; fi
        case "$SPEED" in 480|12) echo "           It is on USB 2 now: uavmap switches it to USB 3 when the video starts (blue USB 3 port)";; esac
    else echo "  -        no card plugged in (USB IDs: $CARDS)"; fi
    return $ok
}

build() {
    if kp_ready && kp_current; then echo "Already here: $KP"; return; fi
    if [ -e "$KEPYUR" ] && [ ! -f "$MARK" ] && [ -n "$(ls -A "$KEPYUR" 2>/dev/null)" ]; then
        echo "$KEPYUR is there already and this script did not make it, so it is left alone."
        echo "Its kp_live is missing, or does not know uavmap's settings. Rename that folder, or build in another one:"
        echo "  KEPYUR_DIR=~/kepyur-uavmap sh packaging/linux/2video_setup.sh"
        exit 1
    fi
    need=""
    for p in git:git cmake:cmake ninja:ninja-build g++:g++ pkg-config:pkg-config xxd:xxd mipsel-linux-gnu-as:binutils-mipsel-linux-gnu; do
        command -v "${p%%:*}" >/dev/null 2>&1 || need="$need ${p#*:}"
    done
    pkg-config --exists libusb-1.0 2>/dev/null || need="$need libusb-1.0-0-dev"
    if [ -n "$need" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            echo "Needed to build it:$need"
            as_root apt-get install -y --no-install-recommends $need || { as_root apt-get update && as_root apt-get install -y --no-install-recommends $need; }
        else
            echo "Install these first (names on Debian, Ubuntu and Mint):$need"; exit 1
        fi
    fi
    echo "Downloading Kepyur into $KEPYUR"
    mkdir -p "$KEPYUR"
    cd "$KEPYUR"
    [ -d .git ] || git init -q .
    echo "not finished" > "$MARK"   # from here on the folder is this script's: a stopped build goes on the next time
    git fetch -q --depth 1 "$KEPYUR_URL" "$KEPYUR_COMMIT"
    git checkout -q -f FETCH_HEAD
    git submodule --quiet update --init --force --depth 1 third_party/wifi-sdr
    git -C third_party/wifi-sdr submodule --quiet update --init --force --depth 1 external/devourer
    git clean -fdq -- native   # files an older patch added (checkout leaves them, and the patch adds them again)
    git apply "$PATCH"
    # one job per processor thread, and no more than the memory allows (about 700 MB each)
    jobs=$(nproc 2>/dev/null || echo 1)
    mem=$(awk '/^MemAvailable/ {print int($2 / 700000)}' /proc/meminfo 2>/dev/null || echo 1)
    [ "${mem:-1}" -ge 1 ] || mem=1
    [ "$jobs" -le "$mem" ] || jobs=$mem
    echo "Building (1 to 10 minutes)…"
    LOGFILE="$KEPYUR/build.log"
    # -march=native: this computer's processor, all of it. It is made here and only runs here.
    if ! { CFLAGS=-march=native CXXFLAGS=-march=native cmake -S native -B build/desktop -G Ninja -DKEPYUR_RADIO=ON \
           && ninja -j "$jobs" -C build/desktop kp_live wsdr_usbmode; } > "$LOGFILE" 2>&1; then
        tail -n 15 "$LOGFILE"
        echo "It could not be built (all of it: $LOGFILE). It needs Ubuntu 22.04, Mint 21 or newer."
        exit 1
    fi
    cd "$DIR"
    built_from > "$MARK"
    kp_ready || { echo "Something is wrong: $KP does not know uavmap's settings."; exit 1; }
    echo "Built: $KP"
}

give_card() {
    if find_card && n="$(card_net)" && ip route show default 2>/dev/null | grep -qw "dev $n"; then
        echo "This card ($n) is your internet connection now. After this it is no Wi-Fi card any more."
        ask "Go on?" n || { echo "Nothing changed. Connect another way, then run this again."; exit 1; }
    fi
    tmp="$(mktemp -d)"
    {
        echo "# uavmap: FPV video receiver (Realtek RTL8812BU). The card belongs to whoever is logged in."
        echo "# Made by packaging/linux/2video_setup.sh; its \"undo\" removes it."
        for id in $CARDS; do
            echo "SUBSYSTEM==\"usb\", ENV{DEVTYPE}==\"usb_device\", ATTR{idVendor}==\"${id%:*}\", ATTR{idProduct}==\"${id#*:}\", MODE=\"0660\", GROUP=\"plugdev\", TAG+=\"uaccess\""
        done
    } > "$tmp/rule"
    {
        echo "# uavmap: no Wi-Fi driver for the FPV video card (every USB card with the RTL8812BU chip)."
        echo "# Made by packaging/linux/2video_setup.sh; its \"undo\" removes it."
        for m in $DRIVERS; do echo "blacklist $m"; done
    } > "$tmp/nodriver"
    if cmp -s "$tmp/rule" "$RULE" && cmp -s "$tmp/nodriver" "$NODRIVER"; then echo "Already set up."
    else
        as_root install -D -m 644 "$tmp/rule" "$RULE"
        as_root install -D -m 644 "$tmp/nodriver" "$NODRIVER"
        echo "Written: $RULE, $NODRIVER"
    fi
    rm -r "$tmp"
    reload
}
reload() {   # at once, without a restart
    [ -z "$UAVMAP_ETC" ] || return 0
    if [ -f "$NODRIVER" ]; then for m in $DRIVERS; do as_root modprobe -r "$m" 2>/dev/null || true; done; fi
    as_root udevadm control --reload 2>/dev/null || true
    if find_card; then
        as_root udevadm trigger --action=add "$CARD" 2>/dev/null || true
        as_root udevadm settle --timeout=5 2>/dev/null || true
    fi
}

case "${1:-setup}" in
check)
    check && echo "Ready: the camera button at the top of the flight panel starts the video."
    exit ;;
ready)   # for 1install.sh: no output
    kp_ready && kp_current && [ -f "$RULE" ] && [ -f "$NODRIVER" ]
    exit ;;
update)   # for 1install.sh: a kp_live this script made, from an older patch, is built again; nothing else
    if [ -f "$MARK" ] && ! kp_current; then
        step "kp_live: uavmap's changes to it are newer, building it again"
        build
    fi
    exit ;;
plugged)
    find_card
    exit ;;
undo)
    as_root rm -f "$RULE" "$NODRIVER"
    reload
    echo "Done. Unplug the card and plug it in again: it is a normal Wi-Fi card."
    echo "kp_live stays in $KEPYUR (delete that folder if you do not want it)." ;;
setup)
    step "1/3 The receiver program (kp_live)"
    build
    step "2/3 The card"
    give_card
    if [ "$KEPYUR" != "$(configured)" ]; then   # where the app (and the next "update") looks for it
        if (cd "$DIR" && "$PY" -c "import sys; sys.path.insert(0, 'lib'); import los_settings; los_settings.set_option('video', 'kepyur_folder', sys.argv[1])" "$KEPYUR"); then
            echo "config.ini [video] kepyur_folder = $KEPYUR"
        else
            echo "Put this in config.ini, section [video]: kepyur_folder = $KEPYUR"
        fi
    fi
    step "3/3 Check"
    if check; then
        echo
        find_card || echo "Plug the card into a blue USB 3 port."
        echo "Ready. In uavmap: Telemetry > Video receiver… > Channel = the MHz of your VTX."
        echo "Then the camera button at the top of the flight panel."
    else
        echo
        echo "Unplug the card, plug it in again (blue USB 3 port), then: sh packaging/linux/2video_setup.sh check"
    fi ;;
*)
    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
    exit 2 ;;
esac
