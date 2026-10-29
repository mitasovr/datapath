# Testing and coverage

Datapath has three complementary test environments: Python runtime tests,
frontend contract tests, a source-checkout Docker environment, and an installed
release-archive environment. CI runs all four on every pull request and push to
`main`.

## Resource verification boundary

Datapath resources are strictly declarative. Executable tests and test helpers
belong to the repository test suites described below, never under
`.datapath/resources/**`. Repository-level tests may load resource fixtures,
validate and compile declarations, start an isolated runtime, execute indexed
GraphQL operations, and verify rendered output.

Prefer declarative contracts for resource-local invariants: JSON Schema for
accepted data, SQL views for read models, GraphQL documents for query shape,
Hasura OpenDD for the API surface, and Vega/json-render declarations for
presentation. The current declaration model has no general resource-local test
declaration. Propose such a capability separately when validation and external
runtime verification cannot preserve an important invariant; do not add a
script as an implicit extension of the resource format.

## Python runtime

Install the pinned test dependency and run the complete Python suite:

```sh
python3 -m pip install -r requirements-test.txt
python3 scripts/test_python.py
```

The suite covers the CLI, declaration validation, resource compilation, source
registration and watching, and candidate promotion and rollback. It currently
runs against Python 3.11, 3.13, and 3.14 in CI.

The initial quality gate is 55% total runtime coverage with branch measurement
enabled. The gate is deliberately modest because Docker orchestration still has
substantial process and failure-path behavior that is better exercised by the
acceptance environment. The threshold should only move upward as tests are
added; it must not be lowered to accommodate a regression.

## Frontend

Install dependencies, run coverage, and verify the production application:

```sh
pnpm --dir runtime/frontend install --frozen-lockfile
pnpm --dir runtime/frontend test:coverage
pnpm --dir runtime/frontend typecheck
pnpm --dir runtime/frontend build
```

The current unit-test scope is the stable declarations package and runtime
project loader. Its gates are 80% statements, functions, and lines, and 70%
branches. Rendering components should receive their own DOM tests when filters,
actions, and additional component types are introduced.

## Docker acceptance environment

The acceptance test creates an isolated temporary user data directory and
project copy, chooses an unused port, builds and starts a named runtime, verifies
GraphQL, triggers a watched resource update and candidate promotion, restarts
the runtime, and removes its containers, volumes, and files:

```sh
python3 scripts/test_docker_acceptance.py
```

Use `--keep` only when diagnosing a failure. The Docker environment is an
acceptance test and does not contribute synthetic line-coverage data.

## Release archive acceptance environment

The distribution acceptance test builds the same minimal archive consumed by
the Homebrew formula, extracts it into a temporary installation prefix, and
runs that installed CLI without Git metadata or repository-relative Python
paths. It builds locally tagged images using the final
`namespace/image:version` convention, disables network pulls for those preloaded
test images, starts the installed runtime, verifies GraphQL, and cleans up the
instance and images:

```sh
python3 scripts/test_release_archive.py
```

The `DATAPATH_IMAGE_PULL=never` override is intended for hermetic tests and
air-gapped environments where the correctly versioned images are already loaded.
Normal installed CLI operation continues to pull its versioned runtime images.

## Reports

Generated output is kept out of Git under `test-results/coverage`:

- `python/coverage.xml`: Cobertura-compatible Python report;
- `python/coverage.json`: detailed Python report;
- `python/html/index.html`: local Python report;
- `frontend/coverage-final.json`: detailed frontend report;
- `frontend/lcov.info`: LCOV-compatible frontend report;
- `frontend/index.html`: local frontend report;
- `summary.md`: combined CI summary.

CI retains the raw reports as artifacts and publishes the combined table to the
GitHub Actions job summary. These stable JSON, XML, and LCOV outputs are the
integration boundary for sending coverage history to a Datapath demo instance
later; test execution does not depend on that external service.

At the time this document was introduced, the measured baseline was 55.1% for
the complete Python runtime coverage calculation and 96.7% statements, 86.4%
branches, and 100% functions for the frontend contract and loader scope.
