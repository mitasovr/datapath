{{ config(materialized='view') }}

select statement.uuid as upload_id, cell.key + 1 as source_row,
       cell.value ->> '$[0]' as label, cell.value ->> '$[1]' as value
from {{ ref('icard_uploaded_statements') }} as statement
cross join json_each(statement.file, '$.tables[0].rows') as cell
where cell.key in (4, 5)
  and cell.value ->> '$[1]' is not null
