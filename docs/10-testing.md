# Testing and coverage

CI runs Python, Rust, frontend, declaration, and Docker acceptance checks on
pull requests and pushes to `main`. The release workflow invokes the same CI
on the tagged commit before publishing any image.

## Run and compare the test suite

From the repository root, use Python 3.13, Rust 1.99, Node 22 with pnpm,
and a running Docker daemon. Set up the dependencies once:

```sh
python3.13 -m venv .venv-test
source .venv-test/bin/activate
python -m pip install -r requirements-test.txt -r requirements-browser-test.txt
pnpm --dir runtime/frontend install --frozen-lockfile
python -m playwright install chromium
```

On Linux CI images, use `python -m playwright install --with-deps chromium`
to install the system libraries as well. Run every local release check with:

```sh
python scripts/run_test_suite.py
```

Use `--profile fast` for Python, Rust, frontend, and declaration checks.
Use `--baseline path/to/report.json` to pin a comparison. By default the
runner compares against the preceding report for the same profile. Each run
saves Markdown, JSON and per-suite logs in `test-results/runs/`.

The release score is the percentage of required suites that passed. It does
not compensate for a failed or missing suite. A fast run can succeed as a
command while its release status remains incomplete. E2E suites count named
scenarios. Code coverage reports covered and total statements and branches
for Python and frontend and shows percentage-point and denominator changes.
The combined coverage covers those measured suites only. E2E reports scenario
coverage rather than line coverage. To measure Rust lines separately, install
`cargo-llvm-cov` and the matching LLVM tools, then add `--rust-coverage` to the
same command.

```sh
cargo install cargo-llvm-cov --locked
rustup component add llvm-tools-preview
python scripts/run_test_suite.py --rust-coverage
```

Run the browser scenarios alone with
`python scripts/test_docker_acceptance.py --browser`. They use an isolated
runtime and synthetic PDF and BIFF XLS. The browser checks known PDF and XLS
uploads, rejection of damaged PDF, and onboarding through a reviewed format
declaration with replay and automatic processing of a different file. The
same run exercises activation on a populated database and verifies that
failure during candidate migration leaves the previous runtime serving its
original rows. A separate Rust integration test verifies rollback and
idempotence against a real SQLite database. Testing an upgrade from an
independently published previous release still requires that release artifact.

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

## File processing and publication

Run the locked Rust workspace with the runtime toolchain (Rust 1.99):

```sh
cargo test --workspace --locked --manifest-path runtime/rust/Cargo.toml
```

| Boundary | Regression to protect | Where to verify |
| --- | --- | --- |
| Extraction | Native PDF geometry and Unicode, BIFF XLS, XLSX, CSV/TSV, malformed files, ambiguous formats, and cell provenance | Rust extractor and processing fixtures; use synthetic input with independent expected rows |
| Matching and recovery | Unknown files wait for an agent; missing identity waits for input; stale revisions cannot replay a job; expired leases and interrupted processing recover without a second publication | Rust processing and Form API integration tests |
| Stable publication | Rejected rows and failed assertions publish nothing; identical imports are idempotent; overlapping statements preserve real payment multiplicity; different owners remain separate | Rust contract/HTTP tests, SQLite view tests, and Docker acceptance |
| Banking read model | Debit/credit signs, time zone and DST boundaries, source labels, rule precedence, and raw import history | Python tests against declared SQL and Rust HTTP tests; Docker verifies actual GraphQL rows |
| Web and configuration | Sort links survive browser history; merchant preview follows SQLite LIKE; refresh recovers from a failed queue request; a late detail response cannot change the selected file; a valid config revision reloads | Frontend DOM tests and source watcher tests |
| Release artifact | A clean install resolves every resource and can run entirely from the four versioned images and its own archive | Archive portability test and release archive acceptance |

Keep separate acceptance cases for first-time source onboarding (unknown file,
reviewed declarations, replay, and a *different* subsequent file), a browser
upload through the packaged UI, and upgrading a populated instance from the
previous supported version. Exercise both published architectures before
declaring them supported. Test fixtures must contain synthetic or reviewed
anonymized data, including PDF layout tokens and expected evidence.

## Docker acceptance environment

The acceptance test creates an isolated temporary user data directory and
project copy, chooses an unused port, and builds and starts a named runtime.
It uploads synthetic inventory and banking CSV files through the gateway and
checks exact published rows through GraphQL. It checks duplicate uploads, two
independent bank subjects, summer time, rejection of an invalid inventory batch
and an oversized file, then checks that data survives a watched update and
restart. It removes its containers, volumes, and files:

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
`namespace/image:version` convention, starts the installed runtime with those
preloaded images, verifies inventory and banking publication through GraphQL,
and cleans up the instance and images:

```sh
python3 scripts/test_release_archive.py
```

Normal `start` and `restart` operations reuse locally available images. Docker
Compose fetches an image when it is missing; explicit `--pull-images` and
`--build-images` options provide controlled refresh and rebuild behavior.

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
