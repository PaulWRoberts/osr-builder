#!/usr/bin/env bash
# Daily disk check (run on the EC2 box, by .github/workflows/disk-check.yml).
#
#     /srv/aose/aose-builder/deploy/disk_check.sh
#
# Prints free space on the checkout's disk and Docker's, what Docker and the
# backups use, and exits 1 when either disk has less than AOSE_DISK_WARN_MB
# (default 3072) free or is more than AOSE_DISK_WARN_PCT (default 85) percent
# full, so the workflow fails and GitHub emails a warning. It changes nothing.

set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
warn_mb="${AOSE_DISK_WARN_MB:-3072}"
warn_pct="${AOSE_DISK_WARN_PCT:-85}"
backup_dir="${AOSE_BACKUP_DIR:-/srv/aose/backups}"

docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then
	docker_cmd=(sudo -n docker)
fi
docker_root="$("${docker_cmd[@]}" info --format '{{.DockerRootDir}}' 2>/dev/null | tail -n 1)"
[[ "$docker_root" == /* && -d "$docker_root" ]] || docker_root=/

low=0
for path in "$repo" "$docker_root"; do
	read -r free pct < <(df -Pm "$path" 2>/dev/null | awk 'NR == 2 { gsub("%", "", $5); print $4, $5 }')
	free="${free:-0}"
	pct="${pct:-100}"
	echo "$path: ${free} MB free, ${pct}% used"
	if (( free < warn_mb || pct > warn_pct )); then
		echo "::warning::low disk on $path: ${free} MB free, ${pct}% used"
		low=1
	fi
done

echo
"${docker_cmd[@]}" system df 2>/dev/null || echo "(docker system df unavailable)"
[[ -d "$backup_dir" ]] && echo && du -sh "$backup_dir" 2>/dev/null

if (( low )); then
	cat <<'TIP'

Low on disk. To free space: sudo docker builder prune -af; sudo docker image prune -f;
and check the backups above (deploy/backup.sh keeps the newest AOSE_BACKUP_KEEP).
TIP
	exit 1
fi
echo
echo "disk ok"
