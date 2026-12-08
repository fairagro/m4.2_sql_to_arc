# Proposal

## Why

After a Dev Container image rebuild that does not re-run `postCreate`, bind-mounted Git LFS hooks remain while the
`git-lfs` binary is gone from the container filesystem. Checkout and rebase then fail closed (`filter.lfs.required`).
On-demand `apt-get install` inside `scripts/setup-git-lfs.sh` papered over that gap and must not remain the contract for
required tools.

## What Changes

- **Prerequisite (Devinfra, not this apply):** pin and install `git-lfs` in the shared Dev Container image at build time
  (`versions.env` + `.devcontainer/Dockerfile`), then sync into this repo
  ([devinfra#438](https://github.com/fairagro/m4.2_middleware_devinfra/issues/438)).
- **Product script:** `scripts/setup-git-lfs.sh` MUST NOT install the package; it configures product LFS hooks only and
  fails if `git-lfs` is absent.
- **Product docs:** `docs/git-lfs.md` describes build-time image install + fail-closed setup (not on-demand apt).
- Synced `docs/devcontainer.md` / Dockerfile wording lands via Devinfra sync — do not hand-edit synced trees here.

## Capabilities

### New Capabilities

- `git-lfs`: Product Git LFS overlay — hook install entrypoint behaviour and expectation that the `git-lfs` binary comes
  from the Dev Container image (or an already-provisioned host), not from apt/brew inside the setup script.

### Modified Capabilities

- (none)

## Impact

- `scripts/setup-git-lfs.sh`, `docs/git-lfs.md`
- Depends on Devinfra image pin + product sync before apply is safe to merge
- Host clones without `git-lfs` must install the binary themselves; the script fails with a clear error instead of
  apt/brew

## Non-goals

- Patching only this repo’s synced `.devcontainer/Dockerfile`
- Making Git LFS required on hosts that never use the Dev Container
- Changing which paths are LFS-tracked (`.gitattributes`)
