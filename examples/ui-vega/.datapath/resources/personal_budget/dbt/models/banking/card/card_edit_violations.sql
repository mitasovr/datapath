{{ config(materialized='view') }}

select edits.uuid, 'Unknown card key' as message
from {{ ref('card_edits') }} as edits
where not exists (
    select 1 from {{ ref('card') }} as card
    where card.unique_key = edits.unique_key
)
