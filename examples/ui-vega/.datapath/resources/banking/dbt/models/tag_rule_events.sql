{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"deleted" TEXT NOT NULL,
"match_field" TEXT,
"pattern" TEXT NOT NULL,
"provider_id" TEXT NOT NULL,
"rule_id" TEXT NOT NULL,
"tag_id" TEXT NOT NULL
