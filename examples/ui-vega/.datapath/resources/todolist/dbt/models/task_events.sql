{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
entity_uuid TEXT,
field TEXT NOT NULL,
value TEXT NOT NULL
