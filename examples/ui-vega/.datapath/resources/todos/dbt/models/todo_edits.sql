{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
row_id TEXT NOT NULL,
field TEXT NOT NULL,
version TEXT NOT NULL,
source TEXT NOT NULL,
value_json TEXT,
"override" TEXT
