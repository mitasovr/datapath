{{ config(materialized='view') }}

select * from {{ ref('todo_field_history') }} where effective_version is not null
