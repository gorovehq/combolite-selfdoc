# Read-grant targets (can_read_target)

Committed source for `can_read_target` grants (ADR-0022 slice 5 / ADR-0028 / seed #57).
Each `## <kind>:<name>` heading declares a grantable non-ADR target (`kind` = `repo` |
`enclave`); its `Readers:` line lists the developer handles (handles, not emails) granted
`can_read_target` on it. Access is **modeled, not enforced** — a reader here records intent;
enforcement is a governance consumer, never the engine.

`0xb007ab1e` is the sole first-party developer (git is the authorship record); the grants
below record that they may read every first-party `combolite-*` repository and the umbrella.

## repo:db-combolite
Readers: 0xb007ab1e

## repo:combolite-core
Readers: 0xb007ab1e

## repo:combolite-accelerator
Readers: 0xb007ab1e

## repo:combolite-studio
Readers: 0xb007ab1e

## repo:combolite-demo
Readers: 0xb007ab1e

## repo:combolite-tests
Readers: 0xb007ab1e

## repo:combolite-serve
Readers: 0xb007ab1e

## repo:combolite-selfdoc
Readers: 0xb007ab1e
