# Third-party runtime components (not vendored in this repository)

Components the Intel XR runtime loads from outside the system package set. Licence texts ship
with each copy in `usr/share/doc/<package>/copyright`.

| Component | Version | Upstream | Licence | Where | Used by |
|---|---|---|---|---|---|
| Intel Media Driver (iHD), non-free build | 26.3.2 | https://github.com/intel/media-driver | MIT (Expat) + BSD-3-Clause; non-free build includes prebuilt Intel media kernels (Debian ships it in multiverse/non-free) | `/ai/intel-xr-prototype/local/media-runtime/` | intel-xr-monado.service (VAAPI encode) |
| Intel Graphics Memory Management (gmmlib) | 22.10.1 | https://github.com/intel/gmmlib | MIT (Expat) | same | iHD |
| libva / libva-drm / libva-x11 | 2.24.1 | https://github.com/intel/libva | MIT (Expat) + X11-style permissive notice | same | FFmpeg VAAPI in monado-service |

Debian packaging files in these packages are GPL-2+; they are not used at runtime.
Provenance, hashes and rollback: `docs/b60-media-runtime.md`.
