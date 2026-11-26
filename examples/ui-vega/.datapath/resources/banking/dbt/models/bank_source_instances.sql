{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"name" TEXT NOT NULL,
"provider_id" TEXT NOT NULL,
"statement_timezone" TEXT,
"subject_id" TEXT NOT NULL
