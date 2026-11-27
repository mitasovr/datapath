{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"field" TEXT NOT NULL,
"file_uuid" TEXT NOT NULL,
"value" TEXT
