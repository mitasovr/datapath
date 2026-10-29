# Mobile binding contract

## Decision

Mobile clients use direct Rust bindings to the shared resource runtime. Swift
and future Kotlin code own platform lifecycle and adapter concerns, while Rust
owns resource semantics, persistence transitions, identifiers, validation, and
business logic.

The public boundary is a versioned C ABI. ABI version changes whenever a caller
must change its memory, lifecycle, or data-layout assumptions. Additive symbols
that preserve those assumptions may remain within one version. Every platform
adapter checks the ABI version before creating a runtime.

## Runtime ownership

The platform supplies an existing writable storage root and receives one opaque
runtime handle. The handle has one owner. Shutdown is idempotent and stops or
checkpoints operations; destroy releases the handle and makes every later use
invalid. Swift wraps this ownership in `DirectDatapathRuntime` and releases the
handle in `deinit` after shutdown.

Rust-owned strings and buffers always have paired release functions. Callbacks
may borrow data only for their documented invocation. A callback that needs the
data later must copy it before returning.

## Asynchronous operations

Long-running work returns an opaque operation handle. The caller may subscribe
to progress, request cancellation, await a terminal result, and release the
operation. Progress is monotonic within a stage and includes a stable stage
identifier; it is advisory rather than a persistence record. Cancellation is
cooperative and idempotent. A completed durable commit is never reported as
cancelled, and cancellation never rolls back a commit that was already
acknowledged.

Application backgrounding requests checkpoint-and-suspend. Foreground resume
reopens the same storage root and reconstructs pending work from the durable
queue rather than relying on an in-memory operation handle.

## Errors

Every synchronous failure returns a stable numeric code and an owned UTF-8
message. Async terminal results use the same structured error model. Platform
wrappers map known codes into native error cases and preserve unknown code and
message pairs without guessing their meaning.

Invalid UTF-8, null pointers, missing or unwritable roots, incompatible ABI
versions, stale handles, invalid state transitions, and cancellation races must
be safe failures. They must not panic across the FFI boundary.

## Swift mapping

Swift keeps the runtime in a reference type with one private opaque pointer.
Native async methods bridge operation completion into structured concurrency;
task cancellation invokes the Rust cancellation symbol. Progress is exposed as
an `AsyncSequence` or an equivalent bounded stream. Swift supplies App Group
paths, security-scoped file access, Vision/PDFKit extractors, and background
execution time. It does not create event UUID conventions or queue transitions.

## Future Android mapping

Do not build Android application code before Android implementation begins.
The preferred first evaluation is UniFFI because it can generate typed Kotlin
ownership and error wrappers from the same Rust facade. JNI remains the fallback
when callbacks, zero-copy buffers, or Android lifecycle integration require a
narrower handwritten boundary.

Either route must preserve the same opaque runtime and operation ownership,
structured error codes, cancellation semantics, progress stages, storage-root
capability, and durable recovery behavior used by Swift. Kotlin supplies app
files or no-backup directories, content-URI access, WorkManager integration,
and Android document extractors. It must not duplicate resource business logic.

The evaluation procedure is:

1. expose the stable Rust facade independently of Swift types;
2. generate a small UniFFI Kotlin fixture when Android implementation begins;
3. verify create, error release, one async operation, cancellation, progress,
   shutdown, and process-restart recovery;
4. use JNI only for capabilities the fixture proves UniFFI cannot meet;
5. keep generated bindings out of the authoritative runtime implementation.

## Verification

Repository policy tests require this document and its link from the canonical
runtime boundary. Rust ABI tests cover ownership, invalid arguments, structured
errors, repeated shutdown, and operation races. Swift smoke tests compile and
run the native wrapper. Android verification is intentionally deferred until
Android implementation begins; this document defines its compatibility target,
not a claim that an Android client already exists.
