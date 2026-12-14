#!/usr/bin/env bash
# Nuclide Research - AZA Terminal Android SDK & Build-Tools Preflight / Fetcher (G-02)
# Usage:
#   bash fetch_sdk.sh           # Fetch/verify .sdk/android-34/android.jar and .sdk/r8.jar
#   bash fetch_sdk.sh --check   # Read-only preflight check (zero network writes)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_DIR="$SCRIPT_DIR/.sdk"
ANDROID_DIR="$SDK_DIR/android-34"
ANDROID_JAR="$ANDROID_DIR/android.jar"
R8_JAR="$SDK_DIR/r8.jar"
MANIFEST="$SDK_DIR/SDK_MANIFEST.sha256"

PLATFORM_URL="https://dl.google.com/android/repository/platform-34-ext12_r01.zip"
R8_URL="https://dl.google.com/dl/android/maven2/com/android/tools/r8/8.7.18/r8-8.7.18.jar"

CHECK_ONLY=0
if [[ "${1:-}" == "--check" ]]; then
  CHECK_ONLY=1
fi

# Resolve optional ANDROID_HOME / ANDROID_SDK_ROOT build-tools onto PATH
add_build_tools_to_path() {
  local root
  for root in "${ANDROID_BUILD_TOOLS_DIR:-}" "$SDK_DIR/build-tools" "${ANDROID_HOME:-}/build-tools" "${ANDROID_SDK_ROOT:-}/build-tools" "$HOME/Android/Sdk/build-tools"; do
    if [[ -n "$root" && -d "$root" ]]; then
      if [[ -x "$root/aapt" || -x "$root/zipalign" || -x "$root/apksigner" ]]; then
        export PATH="$root:$PATH"
      else
        local latest
        latest="$(ls -1d "$root"/* 2>/dev/null | sort -V | tail -n 1 || true)"
        if [[ -n "$latest" && -d "$latest" ]]; then
          export PATH="$latest:$PATH"
        fi
      fi
    fi
  done
}

add_build_tools_to_path

is_valid_zip() {
  local f="$1"
  [[ -s "$f" ]] && python3 -m zipfile -t "$f" >/dev/null 2>&1
}

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  MISSING=0
  for tool in javac java keytool python3 aapt zipalign apksigner; do
    if command -v "$tool" >/dev/null 2>&1; then
      echo "[OK]   tool: $tool -> $(command -v "$tool")"
    else
      echo "[MISS] tool: $tool"
      MISSING=1
    fi
  done
  if is_valid_zip "$ANDROID_JAR"; then
    echo "[OK]   sdk:  $ANDROID_JAR ($(wc -c < "$ANDROID_JAR") bytes)"
  else
    echo "[MISS] sdk:  $ANDROID_JAR"
    MISSING=1
  fi
  if is_valid_zip "$R8_JAR"; then
    echo "[OK]   sdk:  $R8_JAR ($(wc -c < "$R8_JAR") bytes)"
  else
    echo "[MISS] sdk:  $R8_JAR"
    MISSING=1
  fi
  if [[ "$MISSING" -ne 0 ]]; then
    echo "HINT: Install host Android build-tools (e.g. Debian/Ubuntu: sudo apt install aapt zipalign apksigner, or set ANDROID_HOME/ANDROID_BUILD_TOOLS_DIR) and run: bash $SCRIPT_DIR/fetch_sdk.sh" >&2
    exit 1
  fi
  echo "Android APK toolchain preflight: READY"
  exit 0
fi

mkdir -p "$ANDROID_DIR"

if ! is_valid_zip "$ANDROID_JAR"; then
  echo "Fetching Android API 34 platform SDK..."
  TMP_ZIP="$SDK_DIR/platform-34.zip.tmp"
  rm -f "$TMP_ZIP" "${ANDROID_JAR}.tmp"
  curl -fSL --retry 3 --retry-delay 2 -o "$TMP_ZIP" "$PLATFORM_URL"

  python3 - "$TMP_ZIP" "${ANDROID_JAR}.tmp" <<'PY'
import sys
import zipfile

zip_path, out_path = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(zip_path, "r") as zf:
    candidates = [
        name for name in zf.namelist()
        if name.endswith("/android.jar") or name == "android.jar"
    ]
    if not candidates:
        raise RuntimeError("No android.jar found inside platform archive")
    target = candidates[0]
    with zf.open(target, "r") as src, open(out_path, "wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)
print(f"Extracted {target} -> {out_path}")
PY

  rm -f "$TMP_ZIP"
  if ! is_valid_zip "${ANDROID_JAR}.tmp"; then
    rm -f "${ANDROID_JAR}.tmp"
    echo "ERROR: Extracted android.jar failed ZIP validation" >&2
    exit 1
  fi
  mv -f "${ANDROID_JAR}.tmp" "$ANDROID_JAR"
else
  echo "Using cached $ANDROID_JAR"
fi

if ! is_valid_zip "$R8_JAR"; then
  echo "Fetching R8/D8 compiler..."
  rm -f "${R8_JAR}.tmp"
  curl -fSL --retry 3 --retry-delay 2 -o "${R8_JAR}.tmp" "$R8_URL"
  if ! is_valid_zip "${R8_JAR}.tmp"; then
    rm -f "${R8_JAR}.tmp"
    echo "ERROR: Downloaded r8.jar failed ZIP validation" >&2
    exit 1
  fi
  mv -f "${R8_JAR}.tmp" "$R8_JAR"
else
  echo "Using cached $R8_JAR"
fi

if ! is_valid_zip "$ANDROID_JAR" || ! is_valid_zip "$R8_JAR"; then
  echo "ERROR: SDK artifacts failed final validation" >&2
  exit 1
fi

(cd "$SDK_DIR" && sha256sum android-34/android.jar r8.jar > "$MANIFEST")
echo "SDK ready: $ANDROID_JAR ($(wc -c < "$ANDROID_JAR") bytes), $R8_JAR ($(wc -c < "$R8_JAR") bytes)"
echo "SHA-256 manifest: $MANIFEST"
