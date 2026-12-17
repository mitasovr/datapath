{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
period TEXT NOT NULL,
seats INTEGER NOT NULL
