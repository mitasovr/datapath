{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL,
"created_at" TEXT NOT NULL,
"child_tag_id" TEXT NOT NULL,
"deleted" TEXT NOT NULL,
"link_id" TEXT NOT NULL,
"parent_tag_id" TEXT NOT NULL
