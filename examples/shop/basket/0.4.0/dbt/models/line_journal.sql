with cells as (
    {{ datapath_browse.to_journal('line_versions', row_id='product_id', version='event_order',
                                   fields=['product_name', 'quantity']) }}
)
-- Only additions supply a name. Keep the last label when the quantity decreases.
select * from cells where field <> 'product_name' or value_json <> 'null'
