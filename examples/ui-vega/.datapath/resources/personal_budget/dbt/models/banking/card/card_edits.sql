{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
unique_key TEXT NOT NULL,
field TEXT NOT NULL,
value TEXT,
"override" TEXT NOT NULL
