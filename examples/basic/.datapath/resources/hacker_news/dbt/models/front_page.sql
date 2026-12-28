select s.*, coalesce(cast(e.is_read as integer), 0) as is_read
from {{ ref('live_stories') }} s
left join {{ ref('read_state') }} e on s.id = e.row_id
