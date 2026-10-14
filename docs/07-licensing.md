# Licensing model

Status: adopted for the first public release; legal review is still required.

## Datapath license

Datapath source code is licensed under the Elastic License 2.0 (`Elastic-2.0`),
unless a file or directory states another license. ELv2 permits self-hosting,
internal production use, modification, and redistribution, subject to its terms.
It prohibits providing substantial Datapath functionality to third parties as a
hosted or managed service.

ELv2 is a source-available license, not an OSI-approved open-source license. The
project must use the terms `source-available` and `self-hostable` rather than
claiming that ELv2-licensed Datapath code is open source.

Datapath Cloud and commercial managed-service or OEM rights will use separate
proprietary agreements issued by the Datapath copyright holder.

## User-owned files and data

Datapath's license is intended to govern Datapath software, not a user's data or
ordinary project declarations merely processed by the software. User projects
retain their own chosen terms for resources, SQL, GraphQL operations, UI files,
visualization specifications, secrets, and data.

Before release, counsel should review an explicit output and project-file
clarification so that this intent is unambiguous without modifying the standard
ELv2 text.

## Contributions

External code contributions remain closed until a contributor agreement is
published. The agreement must permit the copyright holder to distribute accepted
contributions under ELv2 and under separate commercial licenses. A DCO alone is
not sufficient for this dual-licensing model.

The current contribution policy is documented in
[`08-contributing.md`](08-contributing.md).

The legal identity of the copyright holder, commercial licensing contact, and
contributor agreement jurisdiction must be filled in before accepting code.

## Trademark

ELv2 does not grant rights to Datapath names, logos, or marks beyond applicable
law. A dedicated trademark policy should be published before public launch. It
should allow truthful compatibility statements while preventing third-party
services from presenting themselves as official Datapath offerings.

## Third-party software

Third-party components keep their original licenses. The current inventory and
distribution notes are in [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).
The most important constraint is Steampipe, which is AGPL-3.0-only and is
redistributed as an unmodified executable inside the Datapath Steampipe image.

The image must include the complete AGPL license, the exact upstream source
location, and all required notices. The remaining Datapath files in the image are
separately licensed under ELv2. This aggregation and the planned commercial
distribution should receive legal review before release.

## PyAirbyte and Datapath Cloud

The planned PyAirbyte adapter is an internal ingestion implementation. Datapath
will not expose Airbyte's UI or API directly. Airbyte's published FAQ explicitly
allows applications such as analytics platforms to use Airbyte internally to
move customer data, while prohibiting resale of Airbyte itself as managed ELT.

Before launching Datapath Cloud, obtain written confirmation from Airbyte for the
specific architecture, particularly because Datapath declarations will select
and configure connectors. Store that confirmation with the project's compliance
records and repeat the review when the exposed ingestion functionality changes.

## Release requirements

Every public release must:

1. include `LICENSE` and `THIRD_PARTY_NOTICES.md` in source and binary artifacts;
2. generate and retain an SBOM for every Docker image;
3. preserve dependency license and copyright notices;
4. include Steampipe's complete AGPL license and exact corresponding-source
   notice in the Steampipe image;
5. review all runtime plugins and connectors because their licenses may differ;
6. avoid copying third-party documentation whose license does not allow it;
7. run an automated license-policy check once that check is implemented.

