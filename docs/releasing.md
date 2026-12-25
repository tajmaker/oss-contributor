# Releasing to PyPI

A GitHub release with a tag such as `v0.1.0` starts
[`publish.yml`](../.github/workflows/publish.yml). It checks the tag against the
version, runs the tests, builds the package and uploads it. PyPI recognizes the
workflow through [trusted publishing](https://docs.pypi.org/trusted-publishers/),
so no token is stored. Releases tagged `preview-*` publish nothing.

## Once, by the owner

1. Create a PyPI account, confirm the email address and turn on two-factor
   authentication.
2. Open **Publishing** in the account sidebar and add a pending publisher for GitHub:

   | Field | Value |
   | --- | --- |
   | PyPI project name | `oss-contributor` |
   | Owner | `tajmaker` |
   | Repository name | `oss-contributor` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

   This does not reserve the name. The first upload does.
3. Optional: in the GitHub repository, under **Settings → Environments**, create
   `pypi` and add yourself as a required reviewer. Each upload then waits for your
   approval.

## Each release

1. Set `version` in `pyproject.toml`, run `uv lock`, and name the version in
   `CHANGELOG.md`. Merge once CI is green.
2. Publish a GitHub release from that commit with the tag `v` plus the version.
3. When the workflow is done, check the result from an empty directory:

   ```sh
   uvx oss-contributor@latest --help
   ```

A published version cannot be replaced, only yanked. Fix a mistake with a new version.
