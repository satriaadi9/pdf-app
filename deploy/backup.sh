#!/bin/sh
# Daily pg_dump of the metadata database (users, audit log, settings, job records).
# Uploaded files are never backed up: they live only in the jobs volume and expire.
set -eu
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
INTERVAL="${BACKUP_INTERVAL_S:-86400}"
umask 077
while :; do
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    tmp="/backups/.pdf-app-$stamp.dump.part"
    if pg_dump -h postgres -U app -d app -Fc -Z 6 -f "$tmp"; then
        mv "$tmp" "/backups/pdf-app-$stamp.dump"
        echo "backup ok bytes=$(wc -c < "/backups/pdf-app-$stamp.dump")"
    else
        rm -f "$tmp"
        echo "backup FAILED" >&2
    fi
    find /backups -name 'pdf-app-*.dump' -mtime +"$KEEP_DAYS" -delete
    sleep "$INTERVAL"
done
