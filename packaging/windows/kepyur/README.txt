kp_live for Windows (FPV video in uavmap)

uavmap's Windows installer puts these files in its program folder (kepyur). The app
finds them by itself: no settings needed. A kp_live of your own still wins when
config.ini [video] program points at it.

- kp_live-avx2.exe: the fastest, for processors with AVX2 (Intel 4th gen and newer,
  AMD Ryzen). Without AVX2 it stops at once and uavmap uses kp_live.exe.
- kp_live.exe: any 64-bit PC (SSE4.2). Both need 64-bit Windows.
- kp_live switches the card to USB 3 by itself (blue USB 3 port).

One time, for the card (TP-Link 2357:0115): Zadig (https://zadig.akeo.ie), Options >
List All Devices, pick the card (USB ID 2357 0115), WinUSB, Replace Driver. The card
then stops working as a normal Wi-Fi card.

Source and licence
kp_live is Kepyur, by gilankpam, GPL-2.0 (COPYING.kepyur.txt):
  https://github.com/gilankpam/kepyur  commit aa1d4ef (v0.1.0)
with kepyur-windows.patch (Windows build, uavmap's speed settings, USB 3 switch,
5 MS/s that locks, and since 0.602 only the pictures and dots drawn that are shown;
after 0.603 5 MS/s with half the work),
cross-compiled with MinGW-w64 GCC 13, -O3, link-time optimisation.
libusb 1.0.29 is linked in, LGPL-2.1 (COPYING.libusb.txt):
  https://github.com/libusb/libusb  tag v1.0.29
with libusb-raw-io.patch (KP_RAW_IO=1, WinUSB RAW_IO).
To build them again: apply each patch to its source at that version and compile
for x86_64-w64-mingw32 with -O3 -march=x86-64-v2 (kp_live-avx2.exe also with -mavx2
-mfma), libusb configured with --host=x86_64-w64-mingw32 --enable-static.
