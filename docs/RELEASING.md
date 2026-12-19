# Releasing pyrecon

Releases go to PyPI as [`pyrecon`](https://pypi.org/project/pyrecon/) through
[trusted publishing](https://docs.pypi.org/trusted-publishers/): GitHub Actions gets a short-lived
token from PyPI, so no API token is stored in the repository.

## One-time setup

1. An owner of the `pyrecon` project on PyPI adds a trusted publisher (project → Settings →
   Publishing → Add a new publisher → GitHub):
   - owner `reconformat`, repository `pyrecon`
   - workflow `release.yml`
   - environment `pypi`
2. In the GitHub repository settings, create the environment `pypi`. Optionally require a reviewer,
   so each release waits for approval.
3. Optionally do the same on [TestPyPI](https://test.pypi.org) with environment `testpypi`, then run
   the workflow by hand with "TestPyPI" ticked to try a release first.

## Each release

1. Set `version` in `pyproject.toml` (e.g. `0.4.0`) and add a section to `CHANGELOG.md`. Merge to
   `master`.
2. Tag and push: `git tag v0.4.0 && git push origin v0.4.0`.
3. `release.yml` checks the tag matches the version, tests the built wheel, publishes to PyPI and
   creates a GitHub release with the files attached.
4. Set `version` to the next `.dev0` (e.g. `0.4.1.dev0`) on `master`.
