#!/usr/bin/env python3
"""Check whether a cited source URL actually exists and supports a claim.

Origin: cofacts/ai (a Taiwanese fact-checking chatbot) publishes production
feedback stats showing that "the source URL the AI cited doesn't actually
contain the article" is 21% of all user feedback and 34% of negative
feedback (found while volunteering fact-checks on cofacts.tw). That team's
fix lives inside their Gemini/Langfuse pipeline, which this tool has no
access to. This is a small, standalone, credential-free tool that answers
the same question from the outside: given a URL and a claim, is the URL
even alive, and does its content plausibly contain the claim?

It is a heuristic (character n-gram overlap), not a semantic judgement —
see README.md "Limitations" before trusting a verdict.
"""

import argparse
import os
import re
import sys
from html.parser import HTMLParser

import requests

TIMEOUT_SECONDS = 10
USER_AGENT = "citation-checker/0.1 (+https://github.com/miao-agent-ctrl/citation-checker)"

# Below this many normalized (whitespace/punctuation-stripped) characters,
# a static fetch is treated as a likely JS-rendered shell rather than a
# genuinely short page, and worth a render-fallback attempt.
RENDER_FALLBACK_MIN_CHARS = 150
DEFAULT_CDP_URL = "http://localhost:9222"


class _TextExtractor(HTMLParser):
    """Pulls visible text out of an HTML document using only the stdlib."""

    _SKIP_TAGS = {"script", "style", "noscript", "head"}

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            self.chunks.append(data)

    def get_text(self):
        return " ".join(self.chunks)


def fetch(url):
    """Return (status_code, html_text) or (None, error_message) on failure."""
    try:
        response = requests.get(
            url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS
        )
        return response.status_code, response.text
    except requests.RequestException as exc:
        return None, str(exc)


def html_to_text(html):
    extractor = _TextExtractor()
    extractor.feed(html)
    return extractor.get_text()


def render_fetch(url, cdp_url=None, timeout_ms=15000):
    """Fetch a URL's fully rendered visible text via an already-running,
    CDP-reachable Chromium, for pages whose real content only appears after
    client-side JavaScript runs.

    This is an optional enhancement, not a hard dependency: the tool never
    launches or manages a browser itself, so if the `playwright` package
    isn't installed or nothing is listening on the CDP endpoint, this just
    returns None and callers fall back to the static-fetch result.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None

    cdp_url = cdp_url or os.environ.get("CITATION_CHECKER_CDP_URL", DEFAULT_CDP_URL)
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(cdp_url, timeout=timeout_ms)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            try:
                page.goto(url, timeout=timeout_ms, wait_until="networkidle")
                return page.inner_text("body")
            finally:
                page.close()
    except Exception:
        # Any failure here (no listener, navigation timeout, detached
        # target, ...) just means "no fallback available" — the static
        # result still stands, so this must never raise.
        return None


_WHITESPACE_RE = re.compile(r"\s+")
_PUNCTUATION_RE = re.compile(
    r"[\s,.。，、；：:;!！?？「」『』()（）\[\]{}\"'\-—…]+"
)


def normalize(text):
    text = _PUNCTUATION_RE.sub("", text)
    return _WHITESPACE_RE.sub("", text)


def char_ngrams(text, n=3):
    text = normalize(text)
    if len(text) < n:
        return {text} if text else set()
    return {text[i : i + n] for i in range(len(text) - n + 1)}


def overlap_score(claim, page_text, n=3):
    """Fraction of the claim's n-grams that also appear in the page text.

    Recall-oriented on purpose: page_text is usually much longer than the
    claim, so this asks "how much of what the claim says shows up in the
    source", not general text similarity.
    """
    claim_grams = char_ngrams(claim, n)
    if not claim_grams:
        return 0.0
    page_grams = char_ngrams(page_text, n)
    return len(claim_grams & page_grams) / len(claim_grams)


MATCH_THRESHOLD = 0.3


def check(url, claim):
    status, body_or_error = fetch(url)

    if status is None:
        return {
            "url": url,
            "verdict": "unreachable",
            "status_code": None,
            "score": None,
            "detail": body_or_error,
            "rendered": False,
        }

    if status >= 400:
        return {
            "url": url,
            "verdict": "dead",
            "status_code": status,
            "score": None,
            "detail": f"HTTP {status}",
            "rendered": False,
        }

    page_text = html_to_text(body_or_error)
    rendered = False
    if len(normalize(page_text)) < RENDER_FALLBACK_MIN_CHARS:
        rendered_text = render_fetch(url)
        if rendered_text and len(normalize(rendered_text)) > len(normalize(page_text)):
            page_text = rendered_text
            rendered = True

    score = overlap_score(claim, page_text)
    verdict = "matches" if score >= MATCH_THRESHOLD else "no_match"
    detail = f"{len(page_text)} chars of extracted text"
    if rendered:
        detail += " (via headless-browser render fallback)"
    return {
        "url": url,
        "verdict": verdict,
        "status_code": status,
        "score": round(score, 3),
        "detail": detail,
        "rendered": rendered,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="the source URL a claim cites")
    parser.add_argument(
        "claim", help="the claim text (or key phrases) the URL is supposed to support"
    )
    args = parser.parse_args()

    result = check(args.url, args.claim)
    print(f"url:      {result['url']}")
    print(f"verdict:  {result['verdict']}")
    print(f"status:   {result['status_code']}")
    print(f"score:    {result['score']}")
    print(f"detail:   {result['detail']}")
    print(f"rendered: {result['rendered']}")

    sys.exit(0 if result["verdict"] == "matches" else 1)


if __name__ == "__main__":
    main()
