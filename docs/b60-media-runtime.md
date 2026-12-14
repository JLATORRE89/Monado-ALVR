# Arc Pro B60 — isolated VAAPI media runtime (2026-12-13)

## Why
The Arc A750 was replaced by an Arc Pro B60 (Battlemage `8086:e211`, `xe` kernel driver) on
2026-11-12. Ubuntu noble's `intel-media-va-driver` 24.1.0 predates Battlemage/xe support:
`vaInitialize` fails with error 18, so the VAAPI encoder cannot open (and, before companion step 19,
`monado-service` then crashed with SIGSEGV on the first frame). The workstation's AI services
(OpenVINO, ComfyUI, Ollama, Open WebUI, GPU worker) share the B60 and depend on the system GPU
stack, so the newer driver is **not** installed system-wide.

## What
`scripts/install-xr-media-runtime.sh` unpacks five pinned packages from Intel's graphics repository
(`https://repositories.intel.com/gpu/ubuntu noble/intel-omix/0.4 unified`) with `dpkg-deb -x`
(no root, no dpkg database, no system files) into
`/ai/intel-xr-prototype/local/media-runtime/ihd-26.3.2_libva-2.24.1` (`current` symlink):

| Package | Version | .deb SHA-256 |
|---|---|---|
| intel-media-va-driver-non-free | 26.3.2-1~24.04~ppa1 | 9412a087a822389db5e8f7280ba53c1577f6084be4df2299a33a4fa69a9a673a |
| libigdgmm12 | 22.10.1-1~24.04~ppa1 | 2c68fcb150cba1b679063266cdf0054f26f18af90de71d6d3b614eaf95c98f80 |
| libva2 | 2.24.1-1~24.04~ppa2 | d595468abb16a13e4fafcffa86c3823b89244d13a2b8552a0bc562654a00feaa |
| libva-drm2 | 2.24.1-1~24.04~ppa2 | 9ff823ab9b7295bcde673f553663a8142219d3b0badf7a03d4247abc052cdf0e |
| libva-x11-2 | 2.24.1-1~24.04~ppa2 | e9e3a97dd36bf5bb028e7cc72da35dd7434895d838fb89cfb948e54404e4bbc6 |

The first four are the AI stack's tested copy (`~/aistack-transcode-stage/media-runtime`, manifest
`system_packages_modified: false`); library hashes match its manifest. `libva-x11-2` was added
(`apt-get download`, hash equal to the signed repository index): Debian pins each libva frontend to
its exact libva (`libva2 (>= 2.24.1), (<< 2.24.1.1)`), FFmpeg's libavutil links libva-x11, and
mixing the system 2.22 frontend with libva 2.24 would share `VADisplayContext`/`VADriverContext`
layouts across versions. The installer writes `manifest.json` (packages, .deb and library
SHA-256, provenance) and keeps each package's `usr/share/doc/*/copyright`.

`config/systemd/intel-xr-monado.service.d/10-media-runtime.conf` (installed with
`--install-dropin` to `~/.config/systemd/user/intel-xr-monado.service.d/`) sets, for this
service only: `LD_LIBRARY_PATH`, `LIBVA_DRIVERS_PATH`, `LIBVA_DRIVER_NAME=iHD`.

## Verification (2026-12-13)
- `vainfo` (isolated runtime, renderD128): iHD 26.3.2; H.264/HEVC Main/Main10/AV1 EncSlice.
- Real encode outside Monado (ffmpeg 6.1 system build, testsrc2 1600x900@72, 360 frames, no
  B-frames, Annex-B like production): h264_vaapi 30 Mbit/s 54.9 dB PSNR (min frame 53.7),
  hevc_vaapi 30 Mbit/s 56.9 dB (min 56.1), hevc CQP 16 58.6 dB; all 360 frames decode in
  software; VAAPI hardware decode framemd5 == software decode. (A first run in Matroska with
  default B-frames showed ~32 dB: comparison misalignment from the 1 ms timebase at 72 fps
  — 362 decoded vs 360 encoded — not encoder corruption.)
- Live service: `/proc/<pid>/maps` shows libva, libva-drm, libva-x11, libigdgmm and iHD all from
  `local/media-runtime/ihd-26.3.2_libva-2.24.1`. Journal: ENCODER_INIT_BITRATE 76 Mbit/s 72 fps
  HEVC, VAAPI_INPUT map_renderer_output; with hello_xr attached ~4000 frames encoded (IDR +
  P-frames, CBR 131944 B/frame), no INTEL-XR-FAULT, no kernel xe errors, RSS flat ~201 MB,
  CPU 2-4 %. All 13 AI services kept their PIDs; OpenVINO and ComfyUI endpoints 200.
- NOT verified: headset streaming over USB/Wi-Fi on the B60; Arc A750 with iHD 26.3.2 (hardware
  not installed; DG2 remains supported by the media driver upstream).

## Rollback
```
rm ~/.config/systemd/user/intel-xr-monado.service.d/10-media-runtime.conf
systemctl --user daemon-reload && systemctl --user restart intel-xr-monado.service
```
(On the B60 the encoder then stays unavailable — ENCODER_DISABLED, no crash, thanks to step 19.)
The runtime directory can be deleted afterwards; no system package was changed. To roll back
the binary as well: `backups/claude-b60-2026-12-13/monado-service.pre-step19` (sha256 a246f9cf…).

## Licences
See `docs/third-party-runtime-components.md`.
