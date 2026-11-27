{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"container_uuid" TEXT NOT NULL,
"field" TEXT NOT NULL,
"record_uuid" TEXT NOT NULL,
"value" TEXT
