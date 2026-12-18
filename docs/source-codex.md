# Codex rate limits

[Source package](../examples/source-codex/) is an independent Airbyte Python CDK
distribution. It is installed through the [instance registry](resource-events.md#python-source-registry).
The resource only references its ID. No PyPI publication is needed.

On macOS, sign in to Codex for the user running Datapath. This example uses the
Codex CLI bundled with ChatGPT at
`/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex`
and the OS user's default `~/.codex` profile. A custom CODEX_HOME is unsupported.
The CLI may contact the account service and maintain its own local state.

From the repository root with the shared PyAirbyte environment installed, run

```sh
work=$(mktemp -d)
cp examples/source-codex/pyproject.toml examples/source-codex/source_codex.py "$work/"
.datapath-data/airbyte-env/bin/python -m pip wheel --no-deps "$work" -w "$work"
datapath connectors install source-codex --wheel "$work/source_codex-0.2.0-py3-none-any.whl" --instance local
datapath connectors list --instance local
```

Open `/codex` and click **Refresh**. One `codex_refresh` request with feed
`all` produces two independent queue jobs. The session job uses the original
request UUID and the limits job appends `:limits`. Existing single-feed
requests keep their original keys. Each sync stores a full snapshot.
A failed request keeps the last successful snapshot and its timestamp visible.
The remaining percentage is 100 minus the reported used percentage. Reset
times are displayed in browser local time. No additional quota is inferred
for absent windows. Session history uses an independent SQLite connection.

The configured catalog selects two full-refresh streams. `limits` supplies
current values. `usage_history` reads weekly Codex observations over the
last 15 days from local sessions and archived sessions. It ignores symlinks,
incomplete or oversized lines and unrelated events. Only timestamp and weekly
quota fields from event_msg/token_count are emitted. The connector keeps both
ends of constant usage intervals. Logs can have gaps and may span accounts
when the user changes login. No account identifiers are collected.

The resource combines the latest successful historical stream with all saved
manual observations, including legacy snapshots. It uses observation time
for the chart and computes the trend before reducing dense series for SVG.
A decrease signals a reset, except for a one-point correction above zero
when the reported reset time differs by no more than a minute. The first nonzero sample after that drop
starts a seven-day interval. With no observed reset, the first nonzero sample
in history is the estimated start. The shaded day shows the preceding 24
hours. The uniform reference runs from 0 to 100 percent in seven days.
The forecast extrapolates the mean change between the first and latest
measurements in the interval, stopping at 100 percent or the end of the week.
The server-reported reset is displayed independently of this estimate.

The source accepts no configuration. Discovery is static. Check and reads selecting `limits`
start a short-lived [Codex app server](https://developers.openai.com/codex/app-server/)
over stdio and request `account/rateLimits/read`. The output is limited to
bucket ID, window, used percentage, duration, reset time and observation time. Account IDs,
credentials and balances are excluded. Any trusted resource on the instance
can request this account's limits. The resource snapshot is shared with its readers.
