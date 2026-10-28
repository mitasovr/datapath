# Mobile runtime benchmark decision

## Decision

The release mobile composition uses direct Rust bindings to the shared resource
runtime. Embedded Hasura, Axum listeners, and the multithreaded Tokio runtime
remain a desktop composition and an iOS feasibility/reference harness; they are
not required dependencies of the shipping mobile runtime.

This keeps resource semantics in the same Rust implementation on every
platform while avoiding a local GraphQL and NDC network stack when Swift can
call the same typed operations directly. A later product requirement may add an
optional local HTTP composition, but it must pass this gate independently.

## Reproducible harness

The iOS prototype exposes `run_runtime_benchmark` and the
`runtime_benchmark` CLI. The report is versioned JSON and records SQLite
initialization, listener setup, metadata and Hasura initialization, a repeated
GraphQL workload, and clean shutdown. The integration tests run repeated
samples, verify the returned rows, validate the report, and reject zero-sized
runs.

Run the host reference benchmark with:

```sh
cd /path/to/datapath-ios/runtime
cargo run --release --bin runtime_benchmark -- 10 25
```

Build the measured simulator artifact with the Release configuration described
in the iOS repository README. Measurements must use a clean app launch for a
cold sample and must retain the raw JSON report.

## 2026-10-28 simulator and host baseline

Environment: Apple Silicon host, Rust 1.99.1, Xcode 26.6, arm64 iOS Simulator
Release build. The host reference run used ten runtime lifecycles with 25
GraphQL requests per lifecycle and three rows per response.

| Measurement | Result |
| --- | ---: |
| First startup | 13.286 ms |
| Warm startup median, samples 2-10 | 2.465 ms |
| Workload median, 25 requests | 632.341 ms |
| Workload median per request | 25.294 ms |
| Workload maximum per request | 26.504 ms |
| Shutdown median | 13.987 ms |
| Release simulator app binary | 39,880,016 bytes |
| Release simulator app bundle | 38,956 KiB |
| Rust static library before final dead stripping | 139,940,880 bytes |

These timings prove that the embedded Hasura prototype is responsive on the
host. They do not outweigh its binary and dependency cost, and they do not show
that loopback GraphQL adds value to the native application. Direct Rust
bindings therefore remain the selected release boundary.

## Release budgets

The reference harness guards these upper bounds until direct-binding
measurements replace them:

- cold runtime readiness: 50 ms on the reference host and 250 ms on a supported
  physical device;
- representative request latency: 40 ms median and 75 ms p95;
- clean shutdown: 50 ms on the reference host and 250 ms on device;
- final stripped iOS application binary: 45 MiB maximum before application
  assets;
- steady-state runtime memory: 100 MiB maximum on the oldest supported device.

Budget regressions require an explicit decision update rather than silently
moving the limit.

## Physical-device gate

Physical-device memory, background transitions, and energy are not yet measured.
They must not be inferred from host or Simulator results. Before the
first release candidate, run on the oldest supported iPhone and one current
iPhone:

1. collect ten cold launches and ten warm runtime restarts;
2. record peak and steady resident memory with Instruments;
3. run 100 representative operations and record median and p95 latency;
4. background during an active operation, terminate once, relaunch, and verify
   durable recovery without duplicated events;
5. record a ten-minute Energy Log workload and check for sustained high CPU,
   networking, wakeups, or thermal escalation;
6. archive the JSON output, Instruments traces, device model, OS version, build
   commit, and pass/fail result against the release budgets.

DP-FD6B5 remains incomplete until this physical-device evidence is attached to
the task journal. The architectural choice is nevertheless safe to use for the
next binding task because direct bindings are strictly lighter than the
measured reference composition and keep the optional server stack out of the
portable core.
