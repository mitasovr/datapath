# Codex sessions and rate limits

[Source package](../connectors/source-codex/) is an independent Airbyte Python CDK
distribution. It is installed through the [instance registry](resource-events.md#python-source-registry).
The resource only references its ID. No PyPI publication is needed.

On macOS, sign in to Codex for the user running Datapath. This example uses the
Codex CLI bundled with ChatGPT at
`/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex`
and the OS user's default `~/.codex` profile. A custom CODEX_HOME is unsupported.
The CLI may contact the account service and maintain its own local state.

Install the `source-codex` wheel following the [registry instructions](resource-events.md#python-source-registry).
The resource uses one connection and one queue job per manual **Refresh**.

## Session details

The [resource](../examples/ui-vega/.datapath/resources/codex/index.json) sets
`connections.codex.config.start_date` to `2026-12-01`. This optional date is
inclusive from midnight UTC. The connector queries the local user's
`~/.codex/state_5.sqlite` in read-only mode. It includes non-subagent sessions
updated since the boundary and filters their timestamped events by the same
boundary. Earlier creation dates, thread metadata and child relationships
may still be visible. Without a date all available sessions are included.

The `sessions` stream supplies the current list on every refresh. The incremental
`session_history` stream stores a version per session in Airbyte state, based on
file identity, size, modification time, metadata, agent links and date. The source
reads a complete replacement for each new or changed session from its local
JSONL file under `sessions` or `archived_sessions`. Sessions with missing or
unsafe files remain visible with metadata only. Deleting a session removes
it from the next successful list. Changing the connection configuration or
reinstalling its wheel resets the checkpoint.

Opening `/codex?session=<uuid>` reads the matching saved version through
GraphQL. Each replacement contains four groups of records.

| Group | Data |
| --- | --- |
| `threads` | Model, project, branch, revision, client, timestamps and available account-independent metadata |
| `turns` | Turn ID, time, status, duration, model and effort when present |
| `items` | User and assistant messages, command labels and masked command text, file actions, skill references, tools and agent events |
| `token_usage` | Token counts per response, grouped by turn for display |

The turn chart stacks cached and uncached input, output excluding reasoning,
and reasoning. Unclassified tokens cover missing breakdowns. The cache line
divides summed cached input by summed input per turn and skips missing
counters and zero input. Select a bar for totals, a circle for events or a
diamond for context compaction. The connector keeps compaction markers
without the summary or replacement history.

The session chart sums timestamped response totals in chronological order.
It uses elapsed time along the horizontal axis. A marker sits at the first event
in a cluster, at the cumulative total recorded by that time. A numbered marker
opens all nearby events. Filter by event type to narrow the selection.
The event card shows the token count of the whole turn when available.
Individual tool costs cannot be derived from these samples. Events without a
timestamp remain available in the Timeline tab. If no token samples have a
timestamp, the chart shows the events alone.

Structured completion events take precedence over replay messages.
Fallback records may be incomplete on older clients and forked or compacted
threads. Inferred skill paths and patch references are hints. Failed reads,
mentions and skill requests do not prove execution. Token usage prefers
explicit usage records over token-count events to avoid counting both sources.
Events over 8 MiB, partial lines and malformed JSON are skipped.

**Command details.** Use **Show command details** in the event card, Timeline
or Tools. The optional summary shows a recognized curl request or Git
subcommand. The separate `masked_command` field contains shell source or a
shell-quoted reconstruction of argv. Long commands are paginated in the UI.
The connector scans locally with detect-secrets 1.5.0, with online verification
and inline allowlisting disabled. Additional rules cover common flags, headers,
credentials, assignments, webhooks and private keys. Detected values become
`[REDACTED]`. If scanning fails, command text and summary are omitted.
Raw patch tool inputs and malformed fallback payloads are not commands.

**Privacy.** Refreshing the list persists message text and activity for all selected sessions in the
resource database. Older snapshots remain on disk. Readers can query imported
sessions, including through GraphQL. A thread filter is not authorization.
Only install on a trusted instance and use trusted resource projects.
The connector excludes raw tool output, standalone patch bodies, private reasoning
and system/developer roles. Redaction of common credentials is best effort.
Commands, including embedded scripts, URLs, request bodies and inline patches,
and messages can still contain sensitive data. Expanding a command only changes
its visibility in the UI. Review before sharing.

## Git worktrees

The Worktree column links to a verified Git working directory. The session
directory comes first when it belongs to a repository. Click the extra count
to see all detected directories, their paths, the branch at the last sync and
observed activity. Datapath asks for confirmation before handing a folder
URI to VS Code on the browser machine. The path must exist there too.

The connector reads Git metadata without running Git or shell commands.
It groups nested directories by working tree root. Command counts use
recorded execution directories. A shell command can change directory after
launch. Turn context also contributes to the activity window. Where the
rollout is unavailable the connector uses command metadata from the optional
read-only `thread_history_1.sqlite` projection, which can be incomplete.
A dash indicates no verified local Git root. The resource stores absolute
worktree paths and current branch names, visible to its readers.

**Git status** is sampled once per worktree on each refresh, including when
session history is unchanged. The connector uses pygit2 locally. It never
fetches, pushes or runs Git commands. Changes include staged, unstaged and
untracked files. Ignored untracked files do not count. Only the status and
counts are recorded, without filenames or diffs.

The unpushed count includes commits reachable from HEAD and absent from every
local remote-tracking branch. This works with detached HEAD and branches
without an upstream. It is an estimate based on the last fetch, independent
of a specific push destination. Shallow repositories, repositories without
remote refs and unborn branches show a reason instead of a zero.

## Limits

A refresh posts `codex_refresh` with feed `sync`. The list, history changes and
limits are saved together. A failed request keeps the last successful snapshot
and its timestamp visible. The remaining percentage is 100 minus the reported
used percentage. Reset times are displayed in browser local time.

The two quota streams use full refresh. `limits` supplies current values.
`usage_history` scans local and archived sessions for weekly observations
from the configured start date, defaulting to the last 15 days. It ignores symlinks,
incomplete or oversized lines and unrelated events. Only timestamp and weekly
quota fields from event_msg/token_count are emitted. The connector keeps both
ends of constant usage intervals. Logs can have gaps and may span accounts
when the user changes login. No account identifiers are collected.

The resource combines the latest successful historical stream with all saved
manual observations from the unified connection within the configured period. It uses observation time
for the chart and computes the trend before reducing dense series for SVG.
A decrease signals a reset, except for a one-point correction above zero
when the reported reset time differs by no more than a minute. The first nonzero sample after that drop
starts a seven-day interval. With no observed reset, the first nonzero sample
in history is the estimated start. The shaded day shows the preceding 24
hours. The uniform reference runs from 0 to 100 percent in seven days.
The forecast extrapolates the mean change between the first and latest
measurements in the interval, stopping at 100 percent or the end of the week.
The server-reported reset is displayed independently of this estimate.

Discovery is static. Check and reads selecting `limits`
start a short-lived [Codex app server](https://developers.openai.com/codex/app-server/)
over stdio and request `account/rateLimits/read`. Limit stream output is limited to
bucket ID, window, used percentage, duration, reset time and observation time. Account IDs,
credentials and balances are excluded. Any trusted resource on the instance
can request this account's limits. The resource snapshot is shared with its readers.
