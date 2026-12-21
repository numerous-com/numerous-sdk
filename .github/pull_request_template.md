## Summary

<!-- Describe what this PR changes and why. -->

## User Documentation

- [ ] Updated relevant docs in `docs/**` (or no user-facing CLI/SDK/config behavior changed).

## Release Note

<!--
1–3 user-facing bullets for CHANGELOG.md and the GitHub Release, or NONE if users see no change.
Imperative, present tense; name the command, flag or API. Put code, flags and <placeholders>
in backticks: the changelog renders unescaped HTML, so a bare <name> disappears.

Good: * Add `--docker-image` to `numerous init` to deploy a prebuilt image.
Bad:  * Refactor deploy code
      * Address review comments

When squash-merging to `main`, replace GitHub's pre-filled commit list in the commit body with
these bullets, or leave the body empty for NONE: `python-semantic-release` builds CHANGELOG.md
and the GitHub Release from it.
-->

```release-note

```

## Verification

<!--
What you checked beyond CI, and what you saw. CI results are already on this PR, so don't paste
`make sdk-test`, `make cli-test`, `Pkg.test()` or conformance runs here.

Useful:
- Commands run against a real Numerous organization (`numerous deploy`, an SDK script), with the
  output, or before/after for anything users see.
- For a bug fix: how you reproduced it before the change, and that it's gone after.
- Checks CI doesn't run (release tooling, packaging, other OSes), with the command and result.
- What you did not verify, and why.

"Not tested beyond CI" is a valid answer.
-->
