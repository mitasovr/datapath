# Third-party notices

Datapath is distributed under the Elastic License 2.0. Third-party components
retain their own licenses. Inclusion in a Datapath release does not relicense a
third-party component.

## Runtime services

| Component | Version used by the current runtime | License | Source |
| --- | --- | --- | --- |
| Hasura GraphQL Engine v3 | image pinned by digest | Apache-2.0 | <https://github.com/hasura/graphql-engine/tree/master/v3> |
| nginx | 1.28.3, image pinned by digest | BSD-2-Clause | <https://github.com/nginx/nginx> |

The Hasura image is downloaded from its upstream registry.

## Frontend libraries

The production frontend includes libraries under permissive licenses, including:

| Component family | License |
| --- | --- |
| React and React DOM | MIT |
| Zod | MIT |

## Runtime Node.js libraries

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Ajv | 8.17.1 | MIT | <https://github.com/ajv-validator/ajv> |
| better-sqlite3 | 12.4.1 | MIT | <https://github.com/WiseLibs/better-sqlite3> |
| Busboy | 1.6.0 | MIT | <https://github.com/mscdex/busboy> |
| ExcelJS | 4.4.0 | MIT | <https://github.com/exceljs/exceljs> |
| Kysely | 0.28.8 | MIT | <https://github.com/kysely-org/kysely> |
The release SBOM contains the exact dependency versions. Package-level license
files and notices remain authoritative. Before every public release, the SBOM and
license inventory must be reviewed for changes.

## Future optional components

PyAirbyte and many Airbyte connectors use the Elastic License 2.0; connector
licenses may differ. They are not part of the current runtime. Any future
PyAirbyte adapter must preserve its license and notices, inventory each selected
connector, and avoid exposing Airbyte as a hosted or managed service.
