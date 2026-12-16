#!/usr/bin/env bash
#
# Product-local Dockerfile pin wrapper for sql-to-arc (NOT on the Devinfra sync
# allowlist). Refreshes the Microsoft ODBC apk triplet in
# docker/Dockerfile.sql_to_arc, then runs the synced Alpine/PyPI updater.
#
# The Microsoft driver is not an Alpine package: MSODBCSQL_APK / MSODBCSQL_URL /
# MSODBCSQL_SHA256 are coupled build args. Do not edit
# scripts/update-dockerfile-pins.sh for this shape.
#
# Usage (from repo root or any cwd):
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh
#   ./scripts/update-sql-to-arc-dockerfile-pins.sh <msodbcsql-url-or-apk-path>
#
# No argument: resolve the newest amd64 Alpine msodbcsql18 apk URL from Microsoft's
# official download page, download it, verify the matching .sig with Microsoft's
# packaging key, and write all three ARG pins. Pass a URL or local .apk to pin a
# specific artifact instead (local apk still needs a matching MSODBCSQL_URL so the
# .sig can be fetched).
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
# Official package list (Alpine .apk links). Not an Alpine APKINDEX — Microsoft
# hosts versioned blobs under opaque download GUIDs.
MSODBCSQL_DOWNLOAD_DOCS_URL="https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server?view=sql-server-ver17"
MICROSOFT_ASC_URL="https://packages.microsoft.com/keys/microsoft.asc"

usage() {
  echo "Usage: $0 [<msodbcsql-url-or-apk-path>]" >&2
  echo "  No arg: pin the newest amd64 Alpine msodbcsql18 from Microsoft download docs." >&2
  echo "  Arg:    Microsoft download URL or a local .apk path." >&2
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

# Verify apk authenticity with the matching .sig (same download GUID) and
# packages.microsoft.com microsoft.asc — mirrors Microsoft Alpine install docs.
verify_msodbcsql_apk() {
  local apk_path="$1"
  local apk_url="$2"
  local sig_url sig_path gnupg_home status_file

  if [[ -z "${apk_url}" ]] || ! is_http_url "${apk_url}"; then
    echo "ERROR: need a Microsoft download URL to fetch the .sig for verification" >&2
    return 1
  fi
  if ! command -v gpg >/dev/null 2>&1; then
    echo "ERROR: gpg is required to verify the Microsoft ODBC apk signature" >&2
    return 1
  fi

  sig_url="${apk_url%.apk}.sig"
  sig_path="${tmp_dir}/$(basename "${sig_url%%\?*}")"
  status_file="${tmp_dir}/gpg-verify.err"
  gnupg_home="${tmp_dir}/gnupg"
  mkdir -m 700 "${gnupg_home}"

  echo "Verifying Microsoft ODBC apk signature (${sig_url})…"
  curl -fsSL -o "${sig_path}" "${sig_url}"
  curl -fsSL -o "${tmp_dir}/microsoft.asc" "${MICROSOFT_ASC_URL}"
  gpg --batch --homedir "${gnupg_home}" --import "${tmp_dir}/microsoft.asc" >/dev/null 2>&1
  if ! gpg --batch --homedir "${gnupg_home}" --verify "${sig_path}" "${apk_path}" >"${status_file}" 2>&1; then
    cat "${status_file}" >&2
    echo "ERROR: gpg verification failed for ${apk_path}" >&2
    return 1
  fi
  # Good signatures still print to stderr; keep a one-line confirmation.
  if grep -q "Good signature" "${status_file}"; then
    echo "gpg: Good signature for $(basename "${apk_path}")"
  else
    cat "${status_file}" >&2
  fi
}

# Newest amd64 Alpine driver URL from Microsoft's download docs page.
resolve_latest_msodbcsql_url_from_docs() {
  local html
  local latest=""
  echo "Resolving newest amd64 Alpine msodbcsql18 from Microsoft download docs…" >&2
  html="$(curl -fsSL "${MSODBCSQL_DOWNLOAD_DOCS_URL}")" || {
    echo "ERROR: failed to fetch ${MSODBCSQL_DOWNLOAD_DOCS_URL}" >&2
    return 1
  }
  latest="$(
    printf '%s\n' "${html}" \
      | grep -oE 'https://download\.microsoft\.com/download/[0-9a-fA-F/-]+/msodbcsql18_[0-9.]+-1_amd64\.apk' \
      | sort -u \
      | sed -E 's|.*/(msodbcsql18_[0-9.]+-1_amd64\.apk)$|\1\t&|' \
      | sort -V -k1,1 \
      | tail -1 \
      | cut -f2-
  )"
  if [[ -z "${latest}" ]]; then
    echo "ERROR: no amd64 Alpine msodbcsql18 apk URL found on download docs page" >&2
    return 1
  fi
  printf '%s\n' "${latest}"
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

SOURCE="${1:-}"
if [[ -z "${SOURCE}" ]]; then
  SOURCE="$(resolve_latest_msodbcsql_url_from_docs)"
  echo "Using ${SOURCE}"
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

verify_msodbcsql_apk "${apk_path}" "${apk_url}"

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
