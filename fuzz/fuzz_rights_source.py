"""Coverage-guided fuzz harness for the can_read_target grant source (atheris) — selfdoc#33.

Companion to ``fuzz/fuzz_parser.py``. ADR-0028 added a second untrusted-input boundary,
``rights_source.parse_target_grants`` (the ``docs/rights/targets.md`` parser), so the
coverage-guided gate covers it too — the ``topic-testing`` mandate fuzzes *every* boundary, not
only the one that existed when the gate was first wired (ADR-0021).

Same fail-closed contract the Hypothesis property suite proves (``tests/test_parser_fuzz.py``):
for arbitrary bytes, ``parse_target_grants`` returns a ``TargetGrant`` list or raises only its
typed ``RightsSourceError`` — any other exception is a crash atheris reports. Save the crashing
input as a fixture under ``tests/fuzz_corpus/rights_source/`` and let
``tests/test_fuzz_regressions.py`` replay it (the master regression mandate: a finding becomes a
committed deterministic regression test, so the gap can never silently reopen).

Run (needs the ``fuzz`` extra: ``pip install -e '.[fuzz]'``). libFuzzer *writes* new entries into
the corpus directory, so seed a copy — never point it at ``docs/rights`` directly::

    scripts/fuzz.sh rights_source 60        # seeds a corpus copy + fuzzes for 60s

Not wired to hosted CI: the account-wide hosted-CI spend hold is in force, and adding/enabling a
scheduled workflow is a gated action — run it locally or on demand.
"""

from __future__ import annotations

import sys

import atheris

with atheris.instrument_imports():
    from combolite_selfdoc.rights_source import RightsSourceError, parse_target_grants


def test_one_input(data: bytes) -> None:
    """Feed one fuzzer input to the parser; only ``RightsSourceError`` is an allowed failure."""
    fdp = atheris.FuzzedDataProvider(data)
    text = fdp.ConsumeUnicodeNoSurrogates(len(data))
    try:
        parse_target_grants(text)
    except RightsSourceError:
        return  # the one allowed, typed failure mode


def main() -> None:
    """Set up and run the atheris fuzzer over :func:`test_one_input`."""
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
