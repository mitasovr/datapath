# Check and launch a local resource graph

Run this read-only check from the repository root.

```sh
datapath resources resolve --catalog examples/resource-catalog --root shop --json
```

With a source checkout, use `python3 runtime/cli/datapath.py` in place of
`datapath`. The [example catalog](../examples/resource-catalog) contains four
UI-less packages. Both `cart` and `payments` require `auth` at `1.3.0`.
The result contains `auth` once. Change `--root shop` to `--root cart` to
resolve just `auth` and `cart`.

## Launch an application

Pass the root directory directly. Supply a separate store even when the
root declares no dependencies. The runtime reads exactly
`<store>/<id>/<version>/index.json` for each requirement. A version directory
can be a symlink to a local checkout. Multiple versions can coexist in the
store. An application must agree on one version per ID. The compiler does
not install copies of the package directories. It generates runtime artifacts
and references the original dbt sources. Keep those sources available and
restart after editing them.

For example, set up a fresh store and validate the budget with its uploader.

```sh
resources="$PWD/examples/basic"
store="$PWD/.datapath-data/resource-store"
mkdir -p "$store/uploader"
ln -s "$resources/uploader" "$store/uploader/0.1.0"
datapath validate --resource "$resources/personal_budget" --resource-store "$store" --json
```

Create the link only once. To launch a new, independent installation use
a dedicated work directory and a free port.

```sh
datapath start --resource "$resources/personal_budget" --resource-store "$store" \
  --work-dir "$PWD/.datapath-data/budget-app" --instance budget --port 8080 --base-path /budget
```

The budget opens at `/budget/`. The example's existing `/uploader` link
cannot open the uploader. Dependencies have no automatic page URLs. The
budget would need to expose uploads through its own UI.
The remaining basic examples stay outside the instance. See
[resource lifecycle](09-source-lifecycle.md) for interactive use and restarts.

## Author a package

For the offline flat-catalog diagnostic, put one `index.json` in each immediate child directory.
The root is a manifest ID. Directory names can differ from IDs.
For example, [shop/index.json](../examples/resource-catalog/shop/index.json)
declares its two direct requirements.

```json
{
  "manifestVersion": 1,
  "id": "shop",
  "version": "1.0.0",
  "dependencies": {
    "cart": "2.0.0",
    "payments": "1.4.0"
  }
}
```

- `manifestVersion` is the integer manifest format version. Keep it at `1`.
- `version` is the package release. Use an exact SemVer string
  such as `1.4.0` or `2.0.0-rc.1+local`. Exact matches include build metadata.
- `dependencies` maps direct resource IDs to exact releases. Omit it or use
  `{}` for a standalone resource. IDs match `[a-z][a-z0-9_]*`.
  A wrapper can declare only its identity, versions and dependencies.

The offline flat catalog supports one release per ID. Discovery needs readable
JSON objects with unique keys and unique valid IDs throughout the catalog.
The resolver checks versions, dependency declarations and namespace claims
only for the selected root and its transitive dependencies. Removing one
path to a shared resource keeps it reachable through any remaining path.

## Read the result

Success exits with code 0. The JSON object contains `root` and `resources`
sorted by ID. Each entry gives the ID, package version, directory relative
to the catalog and direct dependency map. Without `--json`, the CLI prints
the root and a list of resolved packages.

When reachable UI packages declare slot names, the result also includes
`slotRegistry`. The application compiler writes the same field to the host's
versioned `frontend/index.json`. Each exact name maps to two lists of resource
IDs. For example, a shop declaring `ui.slots.hosts` and a basket declaring
`ui.slots.provides` for the same name produce this entry.

```json
{"product.actions": {"hosts": ["shop"], "providers": ["basket"]}}
```

Each role is an optional array of unique, nonblank strings. A resource can
declare both roles. Shared dependencies appear once. Membership grants no
data access and sets no rendering order. This index describes possible
matches only. It does not start Workers or register placements.

The CLI includes `warnings` when needed. `validate --resource` reports them
in `diagnostics`. Both commands still succeed if there are no errors.

- `DP108` lists provider paths once per name without a host. Suggested
  spellings do not create matches. A host without providers is valid.
- `DP109` shows a possible cycle through named slots. Conditional placements
  may never form the cycle at runtime.

A graph error exits with code 1. With `--json`, read the `error` string.
Invalid slot declarations are errors. Missing releases and dependency
cycles include the path from the root. Incompatible
requirements include both paths, even if the first pin is unavailable.

```text
Conflicting versions: shop -> cart -> auth 1.3.0 and shop -> payments -> auth 1.3.1
```

Manifest resolution reserves `dp_<id>` for each non-SQLite resource so
a REST mount cannot shadow a model or seed that is discovered later.
Only active projects need a physical schema. Each top-level `restMounts`
entry also claims its schema. SQLite resources have no managed schema claim. Comparisons ignore case across
the entire graph. Conflicts name the owners and paths. The reserved names
are `project`, `main`, `temp`, `information_schema`, `pg_catalog` and `system`.
Table names can repeat across schemas.

## Scope

`resources resolve` checks dependencies, slot declarations and database namespaces offline.
It checks REST mount references without opening connector files.
It does not load UI assets, run SQL, infer dependencies, install releases,
resolve ranges, contact a registry or start an instance.

## Validation before activation

`validate --resource`, `start`, `restart`, `dev`, the compiler and
[Management API](25-resource-management-api.md) resolve the reachable graph.
A missing or mismatched release, invalid package identity, conflicting exact
pins, cycle or database namespace collision prevents activation. For example,
uploader 0.2.0 cannot satisfy a pin to 0.1.0. A dependency declaration
supplies no automatic Worker grants. The budget declares its SQLite attachment
separately. Project membership and neighboring folders cannot satisfy a pin.
