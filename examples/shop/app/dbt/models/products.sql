select
    cast(sort_order as integer) as sort_order,
    product_id,
    product_name,
    cast(price as integer) as price,
    shape,
    color,
    background,
    cast(striped as integer) as striped,
    cast(featured as integer) as featured
from {{ ref('catalog') }}
