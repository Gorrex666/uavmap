KP_LIVE FOR WINDOWS (FPV video in uavmap)

The Windows installer puts these files in uavmap's program folder. uavmap finds them by
itself. 64-bit Windows only.

  kp_live-avx2.exe   the fastest: processors with AVX2 (Intel 4th generation and newer,
                     AMD Ryzen)
  kp_live.exe        any other 64-bit PC (SSE4.2). uavmap changes to it by itself

Set up the card, once (TP-Link Archer T4U v3, T3U, T3U Plus or another RTL8812BU card)
  1. Plug it into a blue USB 3 port.
  2. Start Zadig (https://zadig.akeo.ie) > Options > List All Devices.
  3. Pick the card (the T4U v3 is USB ID 2357 0115) > WinUSB > Replace Driver.
The card then no longer works as a Wi-Fi card.


SOURCE AND LICENCE

kp_live is Kepyur, by gilankpam, GPL-2.0 (COPYING.kepyur.txt)
  Source:   https://github.com/gilankpam/kepyur  commit aa1d4ef (v0.1.0)
  Changes:  kepyur-windows.patch (December 2026): Windows build, uavmap's speed and picture
            settings, USB 3 switch, a picture at 5 MS/s, less processor work, the transmitter's sound
libusb 1.0.29 is linked in, LGPL-2.1 (COPYING.libusb.txt)
  Source:   https://github.com/libusb/libusb  tag v1.0.29
  Changes:  libusb-raw-io.patch (KP_RAW_IO=1: WinUSB RAW_IO)

To build them again: apply each patch to its source at that version. Compile with MinGW-w64
GCC 13 for x86_64-w64-mingw32, -O3, link-time optimisation, -march=x86-64-v2 (kp_live-avx2.exe
also with -mavx2 -mfma); libusb configured with --host=x86_64-w64-mingw32 --enable-static.
Then write the checksums of the two patches in built-from.txt (the tests compare them).
