# Design: Git LFS

## Context

Product-owned LFS hooks live under `scripts/git-lfs-hooks/` and are installed by `scripts/setup-git-lfs.sh`. The
`git-lfs` binary lives in the Dev Container image (Devinfra pin + sync) or on the operator host — not in this script.

## Decisions

1. **Fail closed without the binary** — no apt/brew fallback in `setup-git-lfs.sh`.
2. **Image owns the binary; product owns hooks** — do not hand-edit synced `.devcontainer/Dockerfile` in this consumer.
3. **Host installs are operator-owned** — bare hosts must install `git-lfs` themselves before running setup.
