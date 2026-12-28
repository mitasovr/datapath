# Check a local resource graph

Run this read-only check from the repository root.

```sh
datapath resources resolve --catalog examples/resource-catalog --root shop --json
```

With a source checkout, use `python3 runtime/cli/datapath.py` in place of
`datapath`. The [example catalog](../examples/resource-catalog) contains four
UI-less packages. Both `cart` and `payments` require `auth` at `1.3.0`.
The result contains `auth` once. Change `--root shop` to `--root cart` to
resolve just `auth` and `cart`.

## Author a package

Put one `index.json` in each immediate child directory of the catalog.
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

The local catalog supports one release per ID. Discovery needs readable
JSON objects with unique keys and unique valid IDs throughout the catalog.
The resolver checks versions, dependency declarations and namespace claims
only for the selected root and its transitive dependencies. Removing one
path to a shared resource keeps it reachable through any remaining path.

## Read the result

Success exits with code 0. The JSON object contains `root` and `resources`
sorted by ID. Each entry gives the ID, package version, directory relative
to the catalog and direct dependency map. Without `--json`, the CLI prints
the root and a list of resolved packages.

A graph error exits with code 1. With `--json`, read the `error` string.
Missing releases and cycles include the path from the root. Incompatible
requirements include both paths, even if the first pin is unavailable.

```text
Conflicting versions: shop -> cart -> auth 1.3.0 and shop -> payments -> auth 1.3.1
```

Managed DuckDB journals and resources with REST mounts claim `dp_<id>`.
Each REST mount also claims its schema. Read-only DuckDB files and SQLite
resources have no managed schema claim. Comparisons ignore case across
the entire graph. Conflicts name the owners and paths. The reserved names
are `project`, `main`, `temp`, `information_schema`, `pg_catalog` and `system`.
Table names can repeat across schemas.

## Scope

This command checks declared dependencies and database namespaces offline.
It checks REST mount references without opening connector files.
It does not load UI assets, run SQL, infer dependencies, install releases,
resolve ranges, contact a registry or start an instance.

Existing projects such as `examples/basic` keep their `project.json`
membership, default resource, routes, grants and data paths. Each resource
requires both `manifestVersion` and `version`. To update an older `index.json`,
move the numeric format number to `manifestVersion` and put the package's
SemVer in `version`. Remove the old `resourceVersion` key. The only supported
format is `1`. Leave `project.json` and `routes.json` unchanged.

Project validation and compilation check the package fields. Use
`resources resolve` explicitly to check the graph. A dependency grants
no access. The project launcher still expects UI and queries. Management
ZIP uploads also require UI and queries and exclude `dependencies`.
