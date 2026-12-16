# Agent skill distribution

Datapath ships one canonical open Agent Skills package at
`skills/datapath-runtime`. The release archive and Homebrew formula install this
package beside the runtime. It teaches an AI assistant how to author, validate,
run, and diagnose Datapath resources while leaving deterministic validation and
lifecycle operations to the CLI.

For any resource UI request, the package includes a standalone
[React authoring reference](../skills/datapath-runtime/references/react-resource-ui.md).
In this repository use [$create-react-resource-ui](../.agents/skills/create-react-resource-ui/SKILL.md)
and [the capability matrix](24-resource-ui.md#react-capabilities).
Build only React in ResourceWorker. Report isolation limits to the author.

## Installation

Inspect every supported integration:

```sh
datapath agent status
```

Status distinguishes host discovery from CLI availability. A desktop
application or its user configuration directory can be detected even when its
command is not present in the current shell `PATH`; skill installation does not
require the assistant CLI executable.

Install the skill for detected assistants in user scope:

```sh
datapath agent install
```

Install it for a specific assistant or every supported adapter:

```sh
datapath agent install codex
datapath agent install claude
datapath agent install cursor
datapath agent install all --yes
```

User scope uses a symbolic link by default, so a Homebrew upgrade updates the
skill without creating independent copies. Project scope uses a copy suitable
for version control:

```sh
datapath agent install all --scope project --project /path/to/repository --yes
```

The current adapter locations are:

| Assistant | User scope | Project scope |
| --- | --- | --- |
| Codex | `~/.codex/skills/datapath-runtime` | `.agents/skills/datapath-runtime` |
| Claude Code | `~/.claude/skills/datapath-runtime` | `.claude/skills/datapath-runtime` |
| Cursor | `~/.cursor/skills/datapath-runtime` | `.cursor/skills/datapath-runtime` |

Use `--method copy` or `--method link` to override the scope default. The CLI
never replaces or removes an unmanaged path. Copied installations contain a
small ownership marker so `status`, upgrades, and removal remain safe.

Remove only CLI-managed installations with:

```sh
datapath agent uninstall codex
datapath agent uninstall all --scope project --project /path/to/repository --yes
```

## Packaging boundary

The skill contains instructions and focused references, not a second compiler
or Docker controller. It calls the public CLI, edits resource sources and builds their UI assets,
and explicitly avoids generated runtime state. This keeps behavior consistent
across assistants and makes the same package installable through ecosystem Agent
Skills tooling in addition to `datapath agent install`.

Repository CI validates skill metadata, referenced files, CLI ownership rules,
release-archive inclusion, and a complete install/status/uninstall round trip.
