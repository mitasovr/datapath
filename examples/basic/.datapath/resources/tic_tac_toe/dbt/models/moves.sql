{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
previous TEXT NOT NULL,
cell TEXT NOT NULL
