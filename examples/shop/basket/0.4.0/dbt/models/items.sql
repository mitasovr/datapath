with current_lines as (
    {{ datapath_browse.wide('line_journal', row_id='row_id', field='field', version='version',
                            value='value_json', order_by='version', column_order=['product_name', 'quantity']) }}
)
select row_id as product_id,
       json_extract_string(product_name, '$') as product_name,
       cast(quantity as integer) as quantity
from current_lines
where cast(quantity as integer) > 0
order by product_id
