#!/bin/sh
# Workers, Postgres and Redis must not reach the internet; web must reach Google (OIDC).
# Exit 1 on any violation.
set -u
probe='import sys, urllib.request
try:
    urllib.request.urlopen(sys.argv[1], timeout=5); print("open")
except Exception as e:
    print("blocked", type(e).__name__)'
fail=0
check() {  # service expectation url
    got=$(docker compose exec -T "$1" python -c "$probe" "$3" 2>&1 | tail -1)
    case "$got" in
        "$2"*) echo "ok    $1 $got ($3)" ;;
        *) echo "FAIL  $1 expected $2, got: $got ($3)"; fail=1 ;;
    esac
}
check worker-fast blocked https://www.google.com
check worker-heavy blocked https://www.google.com
check worker-fast blocked http://1.1.1.1
check web open https://accounts.google.com/.well-known/openid-configuration
for svc in postgres redis; do
    if docker compose exec -T "$svc" sh -c 'wget -q -T 5 -O /dev/null http://1.1.1.1' >/dev/null 2>&1; then
        echo "FAIL  $svc can reach the internet"; fail=1
    else
        echo "ok    $svc blocked"
    fi
done
exit $fail
