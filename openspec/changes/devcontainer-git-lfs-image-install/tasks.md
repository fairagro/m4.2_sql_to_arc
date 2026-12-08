# Tasks

## 1. Prerequisite gate (Devinfra sync)

- [x] 1.1 Confirm synced Dev Container image includes `git-lfs` on PATH (Devinfra
      [#438](https://github.com/fairagro/m4.2_middleware_devinfra/issues/438) landed + product sync), verify with
      `command -v git-lfs && git lfs version` in a rebuilt container (or document the temporary verification image used)
      — **temp verify:** current workspace container has `git-lfs/3.6.1` at `/usr/bin/git-lfs` (deb package, not yet a
      synced Dockerfile pin); Devinfra #438 still **OPEN** — do not merge product fail-closed until sync lands

## 2. Fail-closed product setup

- [x] 2.1 Remove apt/brew install fallback from `scripts/setup-git-lfs.sh`; when `git-lfs` is missing, exit non-zero
      with an error that points at the Dev Container image (or host install), and verify by inspecting the script that
      no package-manager install path remains
- [x] 2.2 Update `docs/git-lfs.md` so binary ownership is build-time image / operator host install (not on-demand apt in
      setup), and verify the doc no longer describes apt/brew inside `setup-git-lfs.sh`

## 3. Integration check

- [x] 3.1 With `git-lfs` on PATH, run `./scripts/setup-git-lfs.sh` and verify hooks install as today
      (`pre-push.d/10-git-lfs` + LFS `post-*`, dispatcher restored)
- [x] 3.2 With `git-lfs` temporarily shadowed/absent on PATH, run `./scripts/setup-git-lfs.sh` and verify non-zero exit
      before product hook copies
- [x] 3.3 Run `uv run ruff format --check --config ruff.toml middleware/` only if Python files changed; otherwise skip
      and note N/A (this change is shell/docs) — **N/A** (shell/docs only)

## Workflow follow-up

- Draft PR linking #393 (and Devinfra #438 as prerequisite).
- Archive the change after review/merge requirements are satisfied (`/opsx-archive`).
