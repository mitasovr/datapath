# Subsequent milestones

Status: tentative sequence without dates.

This document tracks technical delivery milestones. The longer-term backlog of
user-facing product scenarios is maintained in
[14-use-case-roadmap.md](./14-use-case-roadmap.md).

Distribution work originally assigned to M8 started during MVP 1 because the
runtime boundary depends on it. Dockerfiles, release CI, a GitHub release archive,
and a Homebrew formula template exist, but no public artifacts have been
published. Source registration, remote deployment, upgrades, and migrations
remain future work.

## M3 — Multiple PostgreSQL databases and permissions

Add multiple Hasura v3 sources, relationships, file-based permissions, and diagnostics for schemas and cross-source query boundaries. **Outcome:** a dashboard combines authorized data from two databases while configuration remains file-based.

## M4 — Production-ready live APIs through Steampipe

Extend the initial Steampipe runtime adapter and DSL to support authenticated external and local plugins, robust secret references, trust policy, rate limits, latency, pagination, and caching. **Outcome:** a user connects a chosen production API without an application-specific backend and without bundling the plugin with the runtime.

## M5 — Declarative ingestion through Airbyte/PyAirbyte

Add a resource DSL for choosing an external or local Airbyte connector, supplying parameters including environment references, configuring a destination, selecting a synchronization mode, and setting a schedule. Execute through Airbyte/PyAirbyte. A custom user connector remains in the project in native Airbyte format. Explicitly address destination configuration, incremental state, retries, schema drift, and observability. **Outcome:** external API data is materialized in PostgreSQL and exposed through Hasura.

## M6 — Sources without APIs

Add source-specific proxies or extractors for news sites and other web sources. Define a normalized record contract and adapters into Airbyte or Steampipe, including extraction rules, deduplication, refresh behavior, and access restrictions. **Outcome:** one site without an official API is connected declaratively through reproducible extraction.

## M7 — Rich interactions and applications

Add multiple pages, navigation, URL state, reusable dashboards, chart-click actions, richer inputs, and schema-aware refactoring. **Outcome:** a connected data application rather than one dashboard.

## M8 — Distribution and ecosystem completion

Complete the initial release scaffold by publishing Docker images and the
Homebrew tap, then add a skill catalog, source and chart templates, remote
deployment, signed or attested artifacts, upgrades, rollback, and migration
tooling. **Outcome:** a new user installs the tooling in an existing project and
quickly obtains the first visualization.

## Cross-cutting concerns

Secret safety, generated-spec sandboxing, observability, versioning, type validation, clean-environment tests, and compatibility with coding agents evolve with every milestone rather than being deferred until M8.

## Explicit non-goals

The project does not promise universal scraping of arbitrary websites, automatically correct semantics for arbitrary data, free access to arbitrary APIs, or a complete hosted SaaS product.
