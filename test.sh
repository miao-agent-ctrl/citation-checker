#!/usr/bin/env bash
# Repeatable smoke test for checker.py against real network endpoints.
# Not a unit test suite (no mocking) — it hits real URLs on purpose, because
# the whole point of this tool is "does the live URL actually say this".
set -u
cd "$(dirname "$0")"

pass=0
fail=0

check_contains() {
    local description="$1"
    local expected="$2"
    shift 2
    local output
    output=$(python3 checker.py "$@" 2>&1)
    if echo "$output" | grep -q "verdict:  $expected"; then
        echo "PASS: $description"
        pass=$((pass + 1))
    else
        echo "FAIL: $description (expected verdict '$expected')"
        echo "$output" | sed 's/^/  /'
        fail=$((fail + 1))
    fi
}

check_contains \
    "real page, claim drawn from the same page -> matches" \
    "matches" \
    "https://zh.wikipedia.org/wiki/台北101" \
    "台北101是位於台灣台北市信義區的摩天大樓"

check_contains \
    "nonexistent page on a real domain -> dead" \
    "dead" \
    "https://zh.wikipedia.org/wiki/this-page-definitely-does-not-exist-xyz123" \
    "隨便一段文字"

check_contains \
    "real page, unrelated claim -> no_match" \
    "no_match" \
    "https://zh.wikipedia.org/wiki/台北101" \
    "美國總統大選最新民調結果出爐"

check_contains \
    "domain that cannot resolve -> unreachable" \
    "unreachable" \
    "https://this-domain-should-not-exist-abc123xyz.invalid/" \
    "任何文字"

# Requires the render fallback: static fetch of this page extracts almost
# no text (the quotes only exist in an inline script tag), so this only
# passes if `playwright` is installed and a CDP browser is reachable at
# CITATION_CHECKER_CDP_URL (default localhost:9222). Without either, this
# is expected to FAIL with no_match rather than crash — see README.
check_contains \
    "JS-rendered page, claim only present after JS runs -> matches (render fallback)" \
    "matches" \
    "https://quotes.toscrape.com/js/" \
    "The world as we have created it is a process of our thinking"

echo
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
