#!/usr/bin/env bash
#
# Product-local Dockerfile pin wrapper for sql-to-arc (NOT on the Devinfra sync
# allowlist). Refreshes the Microsoft ODBC apk triplet in
# docker/Dockerfile.sql_to_arc, then runs the synced Alpine/PyPI updater.
#
# The Microsoft driver is not an Alpine package: MSODBCSQL_APK / MSODBCSQL_URL /
# MSODBCSQL_SHA256 are coupled build args. There is no index for "latest" — the
# human chooses the download URL (or a local apk copy). Do not edit
# scripts/update-dockerfile-pins.sh for this shape.
#
# Usage (from repo root or any cwd):
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh <msodbcsql-url-or-apk-path>
#
# No argument: re-download the current MSODBCSQL_URL from the Dockerfile, refresh
# the SHA256, then run the synced Alpine/PyPI updater. To bump to a newer driver,
# pass the new Microsoft URL (human-chosen — this script does not scrape
# Microsoft for "latest").
#
# Examples:
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh \
#     'https://download.microsoft.com/download/<guid>/msodbcsql18_18.x.y.z-1_amd64.apk'
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh /tmp/msodbcsql18_18.x.y.z-1_amd64.apk
#
# With a URL: downloads the apk, sets MSODBCSQL_APK (basename), MSODBCSQL_URL
# (the URL), and MSODBCSQL_SHA256 (sha256 of the bytes).
# With a local file: sets MSODBCSQL_APK and MSODBCSQL_SHA256 from that file and
# keeps MSODBCSQL_URL only when its basename already matches the apk name
# (otherwise pass the Microsoft URL so all three args stay consistent).
#
# Then always runs: ./scripts/update-dockerfile-pins.sh
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOCKERFILE="${REPO_ROOT}/docker/Dockerfile.sql_to_arc"
SHARED_UPDATER="${REPO_ROOT}/scripts/update-dockerfile-pins.sh"

usage() {
  echo "Usage: $0 [<msodbcsql-url-or-apk-path>]" >&2
  echo "  No arg: refresh pins from the current MSODBCSQL_URL in the Dockerfile." >&2
  echo "  Arg:    Microsoft download URL or a local .apk path (driver bump)." >&2
  echo "  See script header for details." >&2
}

is_http_url() {
  [[ "$1" =~ ^https?:// ]]
}

dockerfile_arg_value() {
  local arg_name="$1"
  local line
  line="$(grep -E "^ARG[[:space:]]+${arg_name}=" "${DOCKERFILE}" | head -1 || true)"
  if [[ -z "${line}" ]]; then
    echo "ERROR: ${DOCKERFILE} has no ARG ${arg_name}=…" >&2
    return 1
  fi
  printf '%s\n' "${line#*=}"
}

replace_dockerfile_arg() {
  local arg_name="$1"
  local new_value="$2"
  local escaped
  # Escape for sed replacement side (| delimiter).
  escaped="$(printf '%s' "${new_value}" | sed -e 's/[|&\\]/\\&/g')"
  if ! grep -qE "^ARG[[:space:]]+${arg_name}=" "${DOCKERFILE}"; then
    echo "ERROR: ${DOCKERFILE} has no ARG ${arg_name}=…" >&2
    return 1
  fi
  sed -i -E "s|^(ARG[[:space:]]+${arg_name}=).*|\1${escaped}|" "${DOCKERFILE}"
}

sha256_file() {
  local path="$1"
  # sha256sum prints "<hash>  <path>"; take the hash only.
  sha256sum "${path}" | awk '{print $1}'
}

if [[ $# -gt 1 ]]; then
  usage
  exit 1
fi

if [[ ! -f "${DOCKERFILE}" ]]; then
  echo "ERROR: missing ${DOCKERFILE}" >&2
  exit 1
fi

if [[ ! -f "${SHARED_UPDATER}" ]]; then
  echo "ERROR: missing synced updater ${SHARED_UPDATER}" >&2
  exit 1
fi

# No arg → re-pin from the URL already in the Dockerfile (human already chose it).
SOURCE="${1:-}"
if [[ -z "${SOURCE}" ]]; then
  SOURCE="$(dockerfile_arg_value MSODBCSQL_URL)"
  echo "No argument: using current MSODBCSQL_URL from Dockerfile"
fi

tmp_dir="$(mktemp -d)"
cleanup() {
  rm -rf "${tmp_dir}"
}
trap cleanup EXIT

apk_path=""
apk_name=""
apk_url=""

if is_http_url "${SOURCE}"; then
  apk_url="${SOURCE}"
  apk_name="$(basename "${SOURCE%%\?*}")"
  if [[ -z "${apk_name}" || "${apk_name}" == "/" ]]; then
    echo "ERROR: could not derive apk basename from URL: ${SOURCE}" >&2
    exit 1
  fi
  apk_path="${tmp_dir}/${apk_name}"
  echo "Downloading Microsoft ODBC apk…"
  curl -fsSL -o "${apk_path}" "${apk_url}"
elif [[ -f "${SOURCE}" ]]; then
  apk_path="${SOURCE}"
  apk_name="$(basename "${SOURCE}")"
  current_url="$(dockerfile_arg_value MSODBCSQL_URL)"
  current_url_base="$(basename "${current_url%%\?*}")"
  if [[ "${current_url_base}" != "${apk_name}" ]]; then
    echo "ERROR: local apk name '${apk_name}' does not match basename of current MSODBCSQL_URL ('${current_url_base}')." >&2
    echo "Pass the Microsoft download URL so MSODBCSQL_APK, MSODBCSQL_URL, and MSODBCSQL_SHA256 stay one set." >&2
    exit 1
  fi
  apk_url="${current_url}"
  echo "Using local apk ${apk_path} (keeping MSODBCSQL_URL)"
else
  echo "ERROR: not a URL or existing file: ${SOURCE}" >&2
  usage
  exit 1
fi

if [[ ! "${apk_name}" =~ \.apk$ ]]; then
  echo "ERROR: expected an .apk artifact, got: ${apk_name}" >&2
  exit 1
fi

digest="$(sha256_file "${apk_path}")"
echo "MSODBCSQL_APK=${apk_name}"
echo "MSODBCSQL_URL=${apk_url}"
echo "MSODBCSQL_SHA256=${digest}"

replace_dockerfile_arg MSODBCSQL_APK "${apk_name}"
replace_dockerfile_arg MSODBCSQL_URL "${apk_url}"
replace_dockerfile_arg MSODBCSQL_SHA256 "${digest}"
echo "Updated Microsoft ODBC pins in ${DOCKERFILE}"

echo "Running synced Alpine/PyPI pin updater…"
"${SHARED_UPDATER}"
