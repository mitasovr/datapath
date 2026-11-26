{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"provider_id" TEXT,
"source_instance_id" TEXT,
"statement_times" TEXT,
"statement_timezone" TEXT,
"subject_id" TEXT,
"tables" TEXT NOT NULL
