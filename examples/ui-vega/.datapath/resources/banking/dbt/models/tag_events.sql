{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"field" TEXT NOT NULL,
"tag_id" TEXT NOT NULL,
"value" TEXT NOT NULL
