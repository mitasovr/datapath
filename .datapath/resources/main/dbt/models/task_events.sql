{{ config(materialized='datapath_table') }}

"uuid" TEXT PRIMARY KEY NOT NULL DEFAULT (lower(hex(randomblob(4))) || '-' ||
          lower(hex(randomblob(2))) || '-' ||
          '4' || substr(lower(hex(randomblob(2))), 2) || '-' ||
          substr('89ab', abs(random()) % 4 + 1, 1) ||
          substr(lower(hex(randomblob(2))), 2) || '-' ||
          lower(hex(randomblob(6)))),
"created_at" TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
"field" TEXT NOT NULL,
"task_uuid" TEXT,
"value" TEXT
