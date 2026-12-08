# Design

## Context

See proposal.md — Why. Today `scripts/setup-git-lfs.sh` apt/brew-installs `git-lfs` when missing. Shared
`.devcontainer/Dockerfile` (synced) does not install it. Hooks live on the bind-mounted repo; the binary lives in the
image → rebuild without `postCreate` breaks checkout.

Image install is owned by Devinfra ([#438](https://github.com/fairagro/m4.2_middleware_devinfra/issues/438)) and reaches
this repo only via sync. This change’s apply slice is the product fail-closed script + `docs/git-lfs.md`.

## Goals / Non-Goals

**Goals:**

- Fail closed in the product LFS entrypoint when the binary is missing
- Document the build-time / image contract for operators of this repo
- Keep hook ownership (`scripts/git-lfs-hooks/`, `pre-push.d/10-git-lfs`) unchanged

**Non-Goals:**

- Hand-editing synced `.devcontainer/Dockerfile` or `docs/devcontainer.md` in this consumer
- Changing LFS-tracked patterns or the shared pre-push dispatcher

## Decisions

1. **Devinfra image pin first, product fail-closed second** Merging fail-closed before the synced image includes
   `git-lfs` would break Dev Container `postCreate` for everyone. Tasks gate product code on sync landing (or an
   explicit temporary local image that already has the binary for verification only).

2. **No package-manager fallback in `setup-git-lfs.sh`** Alternatives considered: keep apt “just in case” (rejects the
   issue); soft-warn and continue (leaves broken hooks). Fail closed matches `filter.lfs.required` reality.

3. **Host installs are operator-owned** Manual `./scripts/setup-git-lfs.sh` on a bare host still works if the operator
   installed `git-lfs` themselves; the script does not install it.

## Risks / Trade-offs

- [Risk] Apply merges before Devinfra sync → Mitigation: tasks order + PR checklist “image has git-lfs”
- [Risk] Synced `docs/devcontainer.md` still says “eligible, not required” until Devinfra updates it → Mitigation:
  product `docs/git-lfs.md` is authoritative for this overlay; follow-up sync closes the shared wording gap

## Migration Plan

1. Land Devinfra #438 and sync into sql-to-arc.
2. Apply this change (script + `docs/git-lfs.md`).
3. Rebuild Dev Container; confirm `git-lfs` on PATH before/during postCreate LFS drop-in.
