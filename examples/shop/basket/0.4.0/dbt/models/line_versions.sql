-- Each removal starts a new period for this product, even within a batch.
with periods as (
    select *, count(*) filter (where operation = 'remove') over (
        partition by product_id order by event_order rows unbounded preceding
    ) as period_id
    from {{ ref('changes') }}
), balances as (
    select *, sum(case operation when 'add' then quantity when 'decrease' then -1 else 0 end) over (
        partition by product_id, period_id order by event_order rows unbounded preceding
    ) as balance
    from periods
)
-- Discard excess decreases on an empty line so later additions start at zero.
select product_id, product_name, event_order,
       balance - least(0, min(balance) over (
           partition by product_id, period_id order by event_order rows unbounded preceding
       )) as quantity
from balances
