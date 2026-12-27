# Packages and the container image

This is for the owner of the project. Nothing in this file is published by the code itself.

## Homebrew and WinGet

`tools/packages.py` writes the Homebrew formula and the WinGet manifests of one release into
`packaging/`. It does not upload anything. The steps:

1. Publish the release to PyPI. Copy the address of the source archive (`.tar.gz`) from PyPI.
2. Run `python tools/packages.py --url ADDRESS --file PATH_TO_THE_ARCHIVE`. The sha256 is computed
   from the local copy; the address must be the one PyPI serves, and it must be `https`.
3. For WinGet, add `--windows-url` and `--windows-file` for the Windows zip that holds `anka.exe`.
   No such zip is built by this project yet (see `docs/limits.md`), so WinGet files are written only
   when that zip exists.
4. Homebrew: the formula needs its Python resources. Add them with
   `brew update-python-resources` in a tap before the formula is handed in.
5. Handing the files in needs the owner's accounts: a Homebrew tap or core pull request, and a
   WinGet pull request under the owner's GitHub account. Nobody else can do these steps.

The tests in `tests/unit/test_release_files.py` check the form of what the script writes: one https
address, a 64-character sha256, the version in both files, and the WinGet schema fields.

## The container image

`.github/workflows/container.yml` builds the image from `Dockerfile` when a tag `v*` is pushed, and
pushes it to the registry of the repository (`ghcr.io/OWNER/anka-code`), as `VERSION` and `latest`.
The job runs only in the owner's repository (`if: github.repository == ...`), so a fork does nothing.
It needs no secret: the job's own token, with `packages: write`, is used to log in.
The image is checked with `anka --help` before it is pushed. The workflow has not run on GitHub yet.
