{{ config(materialized='datapath_table', sequence='read_revision') }}

uuid VARCHAR PRIMARY KEY,
created_at VARCHAR NOT NULL,
event_order BIGINT NOT NULL DEFAULT nextval('read_revision'),
id VARCHAR NOT NULL,
is_read INTEGER NOT NULL CHECK (is_read IN (0, 1))
