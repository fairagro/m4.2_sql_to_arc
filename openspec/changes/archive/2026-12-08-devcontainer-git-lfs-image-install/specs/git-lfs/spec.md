# Spec Delta

## Purpose

Product Git LFS overlay: install and refresh product-owned LFS hooks without installing the `git-lfs` package at setup
time, assuming the binary is already provided by the Dev Container image (or an equivalent host install).

## ADDED Requirements

### Requirement: Setup Fails Closed Without git-lfs Binary

`scripts/setup-git-lfs.sh` MUST require `git-lfs` on `PATH` before configuring hooks. It MUST NOT install the package
via `apt`, `brew`, or any other package manager. When the binary is missing, the script MUST exit non-zero with an error
that tells the operator to use a Dev Container image that includes Git LFS (or install `git-lfs` on the host) and MUST
NOT leave partial hook installs from that run.

#### Scenario: Binary present

- **WHEN** `git-lfs` is on `PATH` and the operator runs `./scripts/setup-git-lfs.sh`
- **THEN** the script configures the product LFS hooks as today
- **AND** it does not invoke a package manager to install Git LFS

#### Scenario: Binary absent

- **WHEN** `git-lfs` is not on `PATH`
- **AND** the operator runs `./scripts/setup-git-lfs.sh`
- **THEN** the script exits non-zero before installing product LFS hooks
- **AND** the error message states that the binary must come from the Dev Container image (or a host install)

### Requirement: Dev Container Provides git-lfs Before postCreate Overlay

A Dev Container started from the synced product image MUST have `git-lfs` on `PATH` before product `postCreate` drop-ins
run `setup-git-lfs.sh`. Product docs MUST describe build-time image install, not on-demand apt inside the setup script.

#### Scenario: Fresh container before postCreate LFS drop-in

- **WHEN** a developer opens the Dev Container built from the synced image that includes the Git LFS pin
- **THEN** `command -v git-lfs` succeeds before `scripts/devcontainer-post-create.d/50-git-lfs.sh` runs
- **AND** product Git LFS documentation does not instruct operators to rely on apt/brew inside `setup-git-lfs.sh`
