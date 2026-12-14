#!/usr/bin/env bash
# Install the isolated VAAPI media runtime used only by intel-xr-monado.service.
#
# The system intel-media-va-driver 24.1.0 (Ubuntu noble) cannot initialise the Arc Pro B60
# (Battlemage, xe kernel driver): vaInitialize returns 18. The workstation's AI services depend on
# the system GPU stack, so this runtime is NOT installed system-wide: the pinned packages below are
# unpacked (dpkg-deb -x, no root, no dpkg database) into $INTEL_XR_ROOT/local/media-runtime and a
# systemd drop-in points only the Monado service at them. See docs/b60-media-runtime.md.
#
#   bash scripts/install-xr-media-runtime.sh                 # unpack + verify (idempotent)
#   bash scripts/install-xr-media-runtime.sh --install-dropin   # also install the service drop-in
#   bash scripts/install-xr-media-runtime.sh --deb-dir DIR   # extra place to look for the .debs
#
# Packages are looked up in --deb-dir, the local cache and the AI stack's tested staging copy, and
# downloaded with `apt-get download` (no install) only when missing. Every .deb is checked against
# the pinned SHA-256 before it is unpacked. Nothing is restarted.
set -Eeuo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${INTEL_XR_ROOT:-$(cd "$HERE/../../.." && pwd)}"
BASE="$ROOT/local/media-runtime"
ID="ihd-26.3.2_libva-2.24.1"
DEST="$BASE/$ID"
CACHE="$BASE/debs"
DROPIN_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/intel-xr-monado.service.d"
DROPIN_SRC="$HERE/../config/systemd/intel-xr-monado.service.d/10-media-runtime.conf"
SEARCH=("$HOME/aistack-transcode-stage/media-runtime/debs")
INSTALL_DROPIN=0

while (($#)); do
  case "$1" in
    --install-dropin) INSTALL_DROPIN=1 ;;
    --deb-dir) SEARCH=("$2" "${SEARCH[@]}"); shift ;;
    *) echo "ERROR: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done

# package=version  sha256 (Intel graphics repository, noble/intel-omix/0.4/unified)
PINS=(
  "intel-media-va-driver-non-free=26.3.2-1~24.04~ppa1 9412a087a822389db5e8f7280ba53c1577f6084be4df2299a33a4fa69a9a673a"
  "libigdgmm12=22.10.1-1~24.04~ppa1 2c68fcb150cba1b679063266cdf0054f26f18af90de71d6d3b614eaf95c98f80"
  "libva2=2.24.1-1~24.04~ppa2 d595468abb16a13e4fafcffa86c3823b89244d13a2b8552a0bc562654a00feaa"
  "libva-drm2=2.24.1-1~24.04~ppa2 9ff823ab9b7295bcde673f553663a8142219d3b0badf7a03d4247abc052cdf0e"
  # libva frontends are pinned to their exact libva version (Depends: libva2 << 2.24.1.1);
  # FFmpeg's libavutil links libva-x11, so the system 2.22 frontend must not be mixed in.
  "libva-x11-2=2.24.1-1~24.04~ppa2 e9e3a97dd36bf5bb028e7cc72da35dd7434895d838fb89cfb948e54404e4bbc6"
)

mkdir -p "$CACHE"
debs=()
for pin in "${PINS[@]}"; do
  spec="${pin%% *}" sum="${pin##* }"
  name="${spec%%=*}" ver="${spec#*=}"
  file="${name}_${ver}_amd64.deb"
  if [[ ! -f "$CACHE/$file" ]]; then
    for d in "${SEARCH[@]}"; do
      if [[ -f "$d/$file" ]]; then cp -p "$d/$file" "$CACHE/$file"; break; fi
    done
  fi
  if [[ ! -f "$CACHE/$file" ]]; then
    echo "=== downloading $spec (apt-get download; nothing is installed)"
    (cd "$CACHE" && apt-get download "$spec")
  fi
  echo "$sum  $CACHE/$file" | sha256sum --check --quiet \
    || { echo "ERROR: SHA-256 mismatch for $file" >&2; exit 1; }
  debs+=("$CACHE/$file")
done
echo "debs verified: ${#debs[@]}"

# Unpack into a fresh directory, then swap it in, so a failed run never leaves a half runtime.
tmp="$(mktemp -d "$BASE/.unpack.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
for deb in "${debs[@]}"; do dpkg-deb -x "$deb" "$tmp/root"; done
rm -rf "$tmp/root/usr/share/doc-base" "$tmp/root/usr/share/lintian"

LIB="$tmp/root/usr/lib/x86_64-linux-gnu"
python3 - "$tmp" "$ID" "${PINS[@]}" <<'PY'
import hashlib, json, os, sys, datetime
tmp, rid, pins = sys.argv[1], sys.argv[2], sys.argv[3:]
lib = os.path.join(tmp, "root/usr/lib/x86_64-linux-gnu")
def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()
libs = {}
for dirpath, _, files in os.walk(lib):
    for f in sorted(files):
        p = os.path.join(dirpath, f)
        if not os.path.islink(p):
            libs[os.path.relpath(p, lib)] = sha(p)
manifest = {
    "id": rid,
    "purpose": "VAAPI runtime for intel-xr-monado.service only (Arc Pro B60 / Battlemage, xe KMD)",
    "source_repository": "https://repositories.intel.com/gpu/ubuntu noble/intel-omix/0.4 unified",
    "reused_from": os.path.expanduser("~/aistack-transcode-stage/media-runtime (AI stack, tested on this B60)"),
    "packages": [{"package": p.split()[0].split("=")[0], "version": p.split()[0].split("=")[1],
                  "deb_sha256": p.split()[1]} for p in pins],
    "libraries": libs,
    "licenses": "usr/share/doc/*/copyright (MIT/Expat, BSD-3-clause; libva also an X11-style permissive notice)",
    "system_packages_modified": False,
    "unpacked_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
}
json.dump(manifest, open(os.path.join(tmp, "manifest.json"), "w"), indent=2)
PY

if [[ -d "$DEST" ]] && diff -rq --no-dereference -x manifest.json "$tmp/root" "$DEST/root" >/dev/null 2>&1; then
  echo "[already installed] $DEST (identical)"
else
  [[ -d "$DEST" ]] && mv "$DEST" "$DEST.replaced.$(date +%Y%m%d%H%M%S)"
  mv "$tmp" "$DEST"
  chmod 755 "$DEST"
  echo "[installed] $DEST"
fi
ln -sfn "$ID" "$BASE/current"

# Self-check with the same variables the service uses.
L="$BASE/current/root/usr/lib/x86_64-linux-gnu"
LD_LIBRARY_PATH="$L" LIBVA_DRIVERS_PATH="$L/dri" LIBVA_DRIVER_NAME=iHD \
  vainfo --display drm --device /dev/dri/renderD128 2>&1 | grep -E "Driver version|vaInitialize failed" || true

if ((INSTALL_DROPIN)); then
  mkdir -p "$DROPIN_DIR"
  install -m 644 "$DROPIN_SRC" "$DROPIN_DIR/10-media-runtime.conf"
  echo "[installed] $DROPIN_DIR/10-media-runtime.conf (run: systemctl --user daemon-reload)"
fi
