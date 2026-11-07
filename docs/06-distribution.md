# Distribution and release

Status: release infrastructure implemented and verified locally; nothing has
been published.

## Published artifacts

The following is the intended published set. No public artifact currently exists.

A Datapath version consists of four images and an archive with the same semantic version:

- `<dockerhub-namespace>/datapath-steampipe` for Steampipe and plugin lifecycle;
- `<dockerhub-namespace>/datapath-frontend` for the static UI runtime and GraphQL gateway;
- `<dockerhub-namespace>/datapath-form-api` for forms and file processing;
- `<dockerhub-namespace>/datapath-sqlite-connector` for SQLite queries;
- a GitHub release archive installed by the `datapath` Homebrew formula.

The release archive also contains the version-matched `datapath-runtime` Agent
Skill and the CLI adapters documented in [11-agent-skill.md](./11-agent-skill.md).

Hasura Engine and the PostgreSQL NDC connector continue to use their pinned
upstream images. A contract version inside a resource is independent from the
Datapath product version.

## GitHub configuration

Create the four public Docker Hub repositories and a GitHub repository named
`homebrew-tap`. Add the following GitHub Actions configuration to the Datapath
repository:

| Kind | Name | Value |
| --- | --- | --- |
| Variable | `DOCKERHUB_USERNAME` | Docker Hub login used by the workflow |
| Variable | `DOCKERHUB_NAMESPACE` | Namespace containing the four image repositories |
| Secret | `DOCKERHUB_TOKEN` | Docker Hub access token with push permission |
| Variable | `HOMEBREW_TAP_REPOSITORY` | GitHub repository such as `owner/homebrew-tap` |
| Secret | `HOMEBREW_TAP_TOKEN` | Fine-grained token with contents write access to the tap |

The repository uses the Elastic License 2.0 and still needs legal review and a
public Git remote before the first release. See
[07-licensing.md](./07-licensing.md).

## Release process

1. Update `VERSION` in `runtime/cli/datapath.py`.
2. Run the complete CI suite locally and merge it to `main`.
3. Create and push an immutable tag such as `v0.1.0`.
4. The release workflow reruns CI on the tagged commit and checks the version,
   then builds multi-platform images for `linux/amd64` and
   `linux/arm64`, publishes SBOM and provenance, creates a GitHub release archive,
   and updates `Formula/datapath.rb` in the configured tap.
5. Verify a clean installation with `brew install owner/tap/datapath` and run
   the example project.

Do not move or recreate a published version tag. Publish a new patch version for
any correction.

## Local release checks

```sh
python3 scripts/check_version.py 0.1.0
python3 runtime/cli/datapath.py validate --project examples/ui-vega/.datapath
python3 -m pip install -r requirements-test.txt
python3 scripts/test_python.py
cargo test --workspace --locked --manifest-path runtime/rust/Cargo.toml
pnpm --dir runtime/frontend test:coverage
pnpm --dir runtime/frontend typecheck
pnpm --dir runtime/frontend build
python3 scripts/test_docker_acceptance.py
python3 scripts/test_release_archive.py
```

The release workflow is intentionally parameterized and contains no account
names or credentials. It cannot publish until the variables and secrets above
are configured.

## Verified locally

- all four Datapath Docker images build successfully;
- the frontend production image starts with compiled runtime JSON;
- Steampipe, NDC, Hasura Engine, the gateway, and GraphQL pass an end-to-end
  smoke test in an isolated named instance;
- the Homebrew formula generator produces valid Ruby syntax;
- workflow files parse as YAML;
- CLI validation, Python tests, frontend type checking, and production builds
  pass.
- a named development instance supports persistent port configuration, restart,
  service logs, watcher status, and a verified GraphQL endpoint.
- coverage reports are produced in JSON, XML, LCOV, HTML, and combined Markdown
  formats as described in [10-testing.md](./10-testing.md).
- the Homebrew-style release archive is installed into an empty prefix and
  verified against locally preloaded, release-versioned Docker images.

## Remaining release blockers

- complete legal review and designate the copyright holder;
- configure the public GitHub remote;
- create Docker Hub image repositories and credentials;
- create and authorize the Homebrew tap;
- test candidate promotion and rollback with actually published images on clean
  machines;
- run the workflows on GitHub and perform clean-machine installation tests;
- document support policy, upgrade behavior, rollback, logs, and recovery.

The complete implementation status and recommended work order are tracked in
[00-development-status.md](./00-development-status.md).
