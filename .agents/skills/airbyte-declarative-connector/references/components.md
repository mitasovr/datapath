# Map the protocol to the runtime

Use this as a shortlist, then inspect the exact shipped schema and implementation. These are candidate components, not compatibility promises.

| API pattern | Candidate components and proof obligation |
| --- | --- |
| Flat JSON or nested records | HttpRequester, SimpleRetriever, RecordSelector and DpathExtractor. Check object vs array vs root path, envelope validation, and whether filters/transformations run before cursor observation. |
| Auth header, Basic, OAuth or session exchange | Pick the matching authenticator; prove the encoded login/exchange and token placement, expiry handling and check permissions. |
| Offset or page index | DefaultPaginator with OffsetIncrement or PageIncrement; verify page size injection and raw vs extracted item counts that drive advancement. |
| Body token, Link header, full next URL | CursorPagination with RequestOption or RequestPath. Check header lookup, nested path and request merge semantics. A token in a URL path can need different handling from a query parameter. |
| Incremental timestamp/epoch | DatetimeBasedCursor; verify cursor_datetime_formats versus request datetime_format and time slicing, lookback and cursor granularity. Request bounds, emitted state and the source record timestamp can require distinct formats. |
| Durable response bookmark | Check whether the pinned release supports a response-based token cursor such as SyncTokenCursor. Inspect initialization, token injection, completion, emitted state and compatibility with pagination and substreams. A component name or schema declaration cannot prove persistence on empty pages. |
| Configured scopes, dependent IDs or batched IDs | ListPartitionRouter, SubstreamPartitionRouter or GroupingPartitionRouter. Verify actual wiring under the retriever, partition fields and parameter context at each nesting level. |
| Quotas and transient errors | HTTPAPIBudget when supported plus response filters and backoff strategies. Check whether budgets match request paths/methods, whether composite filters short-circuit, and how waits/failures are surfaced. |
| Binary or async export | Decoder/retriever appropriate to the actual bytes or job protocol. Test redirects, fetch authorization and parser behavior for a broken artifact. |
| Flattening or typing | AddFields/RemoveFields or other supported transforms. Check explicit output types and extraction → transform → removal order. Do not use a fake cursor or key just to make discovery pass. |

Check the actual interpolation context at the use site. A variable available to a paginator need not exist in the requester, filter, auth exchange, or child partition. Test expanded references/anchors and overrides: replacing an inherited nested mapping can silently discard base parameters, auth, or errors. Test optional parameters present and omitted. Validate both where the manifest is edited and where it runs if those loaders or runtime versions differ.

A field advertised to the destination for version ordering can differ from the field or token used for extraction state. Verify each separately. In particular, a terminal bookmark injector may add the saved token to every request while a paginator adds a different token for page two. Test the exact first and later requests on both initial and resumed jobs; designate one owner or verify the runtime's suppression/override rules.

To identify the shipped behavior, resolve the executable image to its digest, obtain the CDK version/source revision from that image, and inspect the component schema bundled with it. Follow the component factory into the requester, paginator, router/retriever and cursor actually constructed. Then run a configured read using the same image or prove the in-process test version matches. Upstream main, the manifest version and Builder preview are separate evidence. For record-dependent auxiliary fetching, consider an in-stream expander if supported; prove whether it emits only the intended child grain, handles zero rows and propagates errors before the outer checkpoint.
