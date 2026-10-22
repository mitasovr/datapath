# Third-party notices

Datapath is distributed under the Elastic License 2.0. Third-party components
retain their own licenses. Inclusion in a Datapath release does not relicense a
third-party component.

## Runtime services

| Component | Version used by the current runtime | License | Source |
| --- | --- | --- | --- |
| Steampipe | 2.4.7 | AGPL-3.0-only | <https://github.com/turbot/steampipe/tree/v2.4.7> |
| Hasura GraphQL Engine v3 | image pinned by digest | Apache-2.0 | <https://github.com/hasura/graphql-engine/tree/master/v3> |
| Hasura NDC PostgreSQL | 3.1.0, image pinned by digest | Apache-2.0 | <https://github.com/hasura/ndc-postgres/tree/v3.1.0> |
| nginx | 1.28.3, image pinned by digest | BSD-2-Clause | <https://github.com/nginx/nginx> |

The Datapath Steampipe image contains an unmodified Steampipe executable. The
image includes the complete AGPL-3.0 license text and a source notice for the
exact Steampipe version. Datapath entrypoint and orchestration files in that
image remain under the Elastic License 2.0.

Hasura images are referenced and downloaded from their upstream registry. They
are not copied into either Datapath-owned image.

## Example integration

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Steampipe Hacker News plugin | 1.2.0 | Apache-2.0 for source code | <https://github.com/turbot/steampipe-plugin-hackernews/tree/v1.2.0> |

The plugin is installed dynamically from the Steampipe registry and is not
embedded in a Datapath image. Plugin documentation may use a different license
and is not redistributed by Datapath.

## Frontend libraries

The production frontend includes libraries under permissive licenses, including:

| Component family | License |
| --- | --- |
| json-render | Apache-2.0 |
| React and React DOM | MIT |
| Vega, Vega-Lite, and Vega Embed | BSD-3-Clause |
| Zod | MIT |
| D3 modules | ISC or BSD-3-Clause, depending on the module |

## Runtime Node.js libraries

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Ajv | 8.17.1 | MIT | <https://github.com/ajv-validator/ajv> |
| better-sqlite3 | 12.4.1 | MIT | <https://github.com/WiseLibs/better-sqlite3> |
| Busboy | 1.6.0 | MIT | <https://github.com/mscdex/busboy> |
| ExcelJS | 4.4.0 | MIT | <https://github.com/exceljs/exceljs> |
| Kysely | 0.28.8 | MIT | <https://github.com/kysely-org/kysely> |
| Docling | 2.70.0 | MIT | <https://github.com/docling-project/docling/tree/v2.70.0> |

The Form API image includes Docling and its local document-processing models.
Those packages and model artifacts retain their own license files and notices;
the release SBOM is the authoritative inventory for their exact versions.

The release SBOM contains the exact dependency versions. Package-level license
files and notices remain authoritative. Before every public release, the SBOM and
license inventory must be reviewed for changes.

## Future optional components

PyAirbyte and many Airbyte connectors use the Elastic License 2.0; connector
licenses may differ. They are not part of the current runtime. Any future
PyAirbyte adapter must preserve its license and notices, inventory each selected
connector, and avoid exposing Airbyte as a hosted or managed service.

