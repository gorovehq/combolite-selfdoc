# Security Policy

## Reporting a vulnerability

**Do not open a public issue for a security vulnerability.** Report it privately through
GitHub's **"Report a vulnerability"** flow on this repository's **Security** tab (private
security advisories), so it can be triaged and fixed under embargo before disclosure.

Please include: affected version/commit, a description and impact, and steps to reproduce
(a minimal proof of concept if possible).

## What to expect

- Triage and acknowledgement of the report.
- A fix developed under embargo, then a patched release and an advisory crediting the reporter
  (unless anonymity is requested).
- Coordinated disclosure — details are published with or after the fix, not before.

## Scope

This is a self-documenting developer tool that stores combolite's own ADRs in a combolite
database. It handles no production user data. Security-relevant surfaces: the ADR / grant-source
**parsers** (untrusted-input boundaries — fuzzed and 100%-covered), the **enclave** confidential
lane, and the optional **API-embedder** egress (http(s)-scheme-restricted). The combolite engine
itself lives in a separate repository; report engine issues there.
