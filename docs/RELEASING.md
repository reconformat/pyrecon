# Releasing pyrecon

Releases go to PyPI as [`pyrecon`](https://pypi.org/project/pyrecon/) through
[trusted publishing](https://docs.pypi.org/trusted-publishers/): GitHub Actions gets a short-lived
token from PyPI, so no API token is stored in the repository.

## One-time setup

The `pyrecon` project already exists on PyPI: 0.3.0 was uploaded in 2014 by Michael Tiller. Only an
owner of that project can add a publisher, so if you are not yet an owner, ask an existing owner to
add you (project → Settings → Collaborators, role Owner) or to add the publisher below themselves.

1. An owner of `pyrecon` on PyPI adds a trusted publisher: <https://pypi.org/manage/project/pyrecon/settings/publishing/>
   → Add a new publisher → GitHub, with exactly:
   - Owner: `reconformat`
   - Repository name: `pyrecon`
   - Workflow name: `release.yml`
   - Environment name: `pypi`

   No API token is created or stored anywhere.
2. Optionally create the environment `pypi` in the GitHub repository (Settings → Environments) and
   require a reviewer, so each release waits for approval. If it does not exist, GitHub creates it
   the first time `release.yml` runs.
3. Optionally do the same on [TestPyPI](https://test.pypi.org) with environment `testpypi`, then run
   the workflow by hand (Actions → Release → Run workflow, "TestPyPI" ticked) to try a release first.
   A manual run never creates a GitHub release.

## Each release

1. Set `version` in `pyproject.toml` (e.g. `0.4.0`) and give `CHANGELOG.md` a `## 0.4.0` section
   (the heading must be exactly that: the release notes are taken from it). Merge to `master`.
2. Tag and push: `git tag v0.4.0 && git push origin v0.4.0`.
3. `release.yml` checks the tag matches the version, tests the built wheel, publishes to PyPI and
   creates a GitHub release with the files attached.
4. Set `version` to the next `.dev0` (e.g. `0.4.1.dev0`) on `master`.

If publishing fails (for example, the trusted publisher was not added yet), fix the cause and re-run
the failed jobs of the same workflow run. Do not move the tag. PyPI never accepts the same version
twice, so once a version is on PyPI, a fix needs a new version.

## 0.4.0

`master` is ready to tag: `pyproject.toml` says `0.4.0` and `CHANGELOG.md` has the `0.4.0` section.
After the one-time setup:

```
git checkout master && git pull
git tag v0.4.0
git push origin v0.4.0
```
