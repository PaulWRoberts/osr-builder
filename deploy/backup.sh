#!/usr/bin/env bash
# Nightly backup of the AOSE state directory.
#
# The hosted SQLite database is snapshotted online; drafts, settings and the
# whitelist join it in a full tarball. Local rotation protects
# against app bugs and accidental deletion; set AOSE_BACKUP_S3 in .env for
# off-instance copies that survive losing the instance.
#
# Install:
#     chmod +x deploy/backup.sh
#     crontab -e
#     0 3 * * * /srv/aose/aose-builder/deploy/backup.sh >> /var/log/aose-backup.log 2>&1

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
state_dir="${AOSE_BACKUP_SOURCE:-$here/data}"
backup_dir="${AOSE_BACKUP_DIR:-/srv/aose/backups}"
retain_days="${AOSE_BACKUP_RETAIN_DAYS:-14}"
# Every deploy takes a backup as well as the nightly cron, so also cap the
# count: only the newest AOSE_BACKUP_KEEP tarballs stay on the instance.
keep="${AOSE_BACKUP_KEEP:-10}"
backup_python="${AOSE_BACKUP_PYTHON:-python3}"
env_file="$here/../.env"

if [[ ! -d "$state_dir" ]]; then
	echo "state dir not found: $state_dir" >&2
	exit 1
fi

# Read only the one setting we need, rather than sourcing .env wholesale —
# .env holds container-side paths that would clobber this script's variables.
s3_dest="${AOSE_BACKUP_S3:-}"
if [[ -z "$s3_dest" && -f "$env_file" ]]; then
	s3_dest="$(sed -n 's/^AOSE_BACKUP_S3=//p' "$env_file" | tail -n 1)"
fi

mkdir -p "$backup_dir"
archive="$backup_dir/aose-$(date -u +%Y%m%d-%H%M%S).tar.gz"

"$backup_python" "$here/backup_state.py" "$state_dir" "$archive"
echo "wrote $archive"

find "$backup_dir" -name 'aose-*.tar.gz' -mtime "+$retain_days" -delete
# Names sort by time (aose-YYYYmmdd-HHMMSS), so the oldest come first.
mapfile -t archives < <(find "$backup_dir" -maxdepth 1 -name 'aose-*.tar.gz' -printf '%f\n' | sort)
if (( ${#archives[@]} > keep )); then
	for old in "${archives[@]:0:${#archives[@]}-keep}"; do
		rm -f -- "$backup_dir/$old"
	done
	echo "kept the newest $keep backups"
fi

if [[ -n "$s3_dest" ]]; then
	aws s3 cp "$archive" "$s3_dest/" --only-show-errors
	echo "uploaded to $s3_dest"
fi
