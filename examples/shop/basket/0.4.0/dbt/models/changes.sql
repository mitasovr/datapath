{{ config(materialized='datapath_table', sequence='basket_revision') }}

uuid VARCHAR PRIMARY KEY,
created_at VARCHAR NOT NULL,
event_order BIGINT NOT NULL DEFAULT nextval('basket_revision'),
product_id VARCHAR NOT NULL,
operation VARCHAR NOT NULL,
product_name VARCHAR,
quantity INTEGER,
CHECK (
    (operation = 'add' AND product_name IS NOT NULL AND quantity IS NOT NULL AND quantity BETWEEN 1 AND 999)
    OR (operation IN ('decrease', 'remove') AND product_name IS NULL AND quantity IS NULL)
)
