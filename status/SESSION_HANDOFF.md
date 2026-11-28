# Session handoff · Virtualenv dependency fix

The owner approved merging PR #30 at `fdada8fcb71995654a9af712351e14810c53d57d` and carrying PYSEC-2026-4402 into the next public PR. The behavior and release reviewers both passed that exact head and the release review retained the advisory. The verified merge on main is `07abb30d410d147701470561b901fd1d14a49e51`. Its first parent is `d0172b4a0e2455beeff281ec1979ed7b0ce97aef`, its second parent is the approved head, and its tree matches the approved tree `1ccd9a3a707037d9d90814f93b3198b52f8f1c3d`. [Merged PR #30](https://github.com/mthiessmeier/pacd-simulation/pull/30) · [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/fdada8fcb71995654a9af712351e14810c53d57d/status/SESSION_HANDOFF.md)

[PR #31](https://github.com/mthiessmeier/pacd-simulation/pull/31) is the public draft on `codex/deps-virtualenv-21-14-13`. Lock commit `541c01d2b24485eebe70df54f3afeec07c14ae60` raises virtualenv from 21.14.10 to 21.14.13, the maintainer's first patched release. It enters through pre-commit in the development group. The 72 other package records compare equal, including every artifact and dependency. The source archive and wheel match the official PyPI sizes and SHA-256 digests. [Upstream advisory](https://github.com/pypa/virtualenv/security/advisories/GHSA-cx6f-vjhg-g3cc) · [Release files](https://pypi.org/project/virtualenv/21.14.13/#files)

| Lock | SHA-256 |
|---|---|
| Merged main | `2ed6b7134df13ce28adaed91bbed4198251fb98e46618f98608cfb8db6047b69` |
| Proposed | `9f26007914de69326d048181ae199754c2085a9e203ca8e4511384038c415f63` |

The targeted resolution used `uv lock --upgrade-package virtualenv==21.14.13 --prerelease disallow --default-index https://pypi.org/simple` with uv 0.12.5 and CPython 3.13.15. Fresh installs in separate project environments reproduced the finding on main and returned zero known vulnerabilities on the updated lock. An additional environment reconstructed from the frozen lock and offline cache. The PR description records exact-head test results, independent review and the final local evidence index under `review/pr31`.

The next decision is the owner's disposition of the reviewed draft. Outstanding simulator requirements continue under the [remaining implementation plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md).
