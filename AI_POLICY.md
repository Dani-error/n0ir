# AI Usage Policy

AI coding assistants are **allowed** in this project (code, reverse
engineering, debugging, documentation, issues, pull requests). **Human
accountability, verification, and transparency are required.**

## 1. Human verification & responsibility
- Review and verify before submitting. Do not open a PR with unreviewed or
  untested AI output.
- You own what you submit, including verification and license compliance.
- Only a human may add a `Signed-off-by:` trailer; AI agents must not.

## 2. Disclosure (encouraged)
When AI meaningfully assists a change, disclose it — in the PR/issue or with an
`Assisted-by:` trailer, e.g. `Assisted-by: Claude Code`. Routine tooling (git,
compilers, editors, linters) need not be listed.

## 3. Licensing
All contributions must comply with this project's license (GPL-2.0-or-later).
Do not include Apple firmware/binaries or code copied from incompatible
licenses. Firmware is fetched from Apple's own servers at run time, never
committed (see `.gitignore`).

## 4. Hardware claims
- Read the code and docs first; don't file speculative issues from keyword
  searches or AI guesses.
- **Be honest about testing.** State clearly what was verified on real
  hardware versus only built or tested statically. "Boots" means it booted on a
  device, with evidence (logs, a photo, a serial dump) — not that it compiled.
