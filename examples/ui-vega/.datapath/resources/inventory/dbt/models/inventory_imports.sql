{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"items" TEXT NOT NULL
