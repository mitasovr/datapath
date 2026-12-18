{{ config(materialized='datapath_table') }}

request_id TEXT PRIMARY KEY NOT NULL,
sync TEXT NOT NULL,
status TEXT NOT NULL,
records TEXT,
state TEXT,
finished_at TEXT NOT NULL
