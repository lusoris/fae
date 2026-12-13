#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
# Download a pinned release archive and checksums file over HTTPS, verify the
# exact checksum line and sha256sum digest, extract only the named binary into
# a fresh RUNNER_TEMP bin folder, mark it 0755, and append that folder to
# GITHUB_PATH. Refuses any argument count other than five with exit status 2.
set -euo pipefail

if [[ "$#" -ne 5 ]]; then
  echo "usage: $0 <name> <release-base-url> <archive> <checksums-file> <archive-sha256>" >&2
  exit 2
fi

name="$1"
base="$2"
archive="$3"
checksums="$4"
archive_sha256="$5"

work_dir="$(mktemp -d "${RUNNER_TEMP}/${name}.XXXXXX")"
bin_dir="${work_dir}/bin"
mkdir -p "${bin_dir}"
curl --proto '=https' --tlsv1.2 -fsSL \
  --connect-timeout 15 --max-time 120 \
  -o "${work_dir}/${archive}" "${base}/${archive}"
curl --proto '=https' --tlsv1.2 -fsSL \
  --connect-timeout 15 --max-time 120 \
  -o "${work_dir}/${checksums}" "${base}/${checksums}"
grep -Fx -- "${archive_sha256}  ${archive}" \
  "${work_dir}/${checksums}" >/dev/null
(
  cd "${work_dir}"
  printf '%s  %s\n' "${archive_sha256}" "${archive}" | sha256sum -c -
)
tar --no-same-owner -xzf "${work_dir}/${archive}" \
  -C "${bin_dir}" "${name}"
chmod 0755 "${bin_dir}/${name}"
printf '%s\n' "${bin_dir}" >> "${GITHUB_PATH}"
