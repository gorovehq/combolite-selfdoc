"""Coverage-guided fuzz harness for the ADR parser (atheris) — selfdoc#33.

The scheduled / on-demand half of the `topic-testing` adversarial mandate. The fast,
deterministic property suite (`tests/test_parser_fuzz.py`, Hypothesis) runs per-commit and
is the merge gate; this coverage-guided target is **not** per-commit (non-deterministic,
needs libFuzzer/clang) and lives outside the pytest tree (`fuzz/`, not `tests/`).

It asserts the same fail-closed contract: for arbitrary bytes, ``parse_adr_text`` returns a
record or raises only its typed ``AdrParseError`` — any other exception is a crash atheris
reports. Save the crashing input as a fixture and add a committed deterministic regression
test (the master regression mandate), so the gap can never silently reopen.

Run (needs the ``fuzz`` extra: ``pip install -e '.[fuzz]'``). libFuzzer *writes* new entries
into the corpus directory, so seed a copy — never point it at ``docs/adr`` directly:

    mkdir -p fuzz/corpus && cp docs/adr/[0-9]*.md fuzz/corpus/   # seed a copy (keep docs/adr clean)
    python fuzz/fuzz_parser.py -max_total_time=60 fuzz/corpus    # fuzz; corpus grows here (ignored)

This is not wired to hosted CI: the account-wide hosted-CI spend hold is in force, and
adding/enabling a scheduled workflow is a gated action — run it locally or on demand.
"""

from __future__ import annotations

import sys

import atheris

with atheris.instrument_imports():
    from combolite_selfdoc.parser import AdrParseError, parse_adr_text


def test_one_input(data: bytes) -> None:
    """Feed one fuzzer input to the parser; only ``AdrParseError`` is an allowed failure."""
    fdp = atheris.FuzzedDataProvider(data)
    text = fdp.ConsumeUnicodeNoSurrogates(len(data))
    try:
        parse_adr_text(text, "fuzz")
    except AdrParseError:
        return  # the one allowed, typed failure mode


def main() -> None:
    """Set up and run the atheris fuzzer over :func:`test_one_input`."""
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
