{% set apply_card_edit %}
create trigger if not exists card_apply_edit
after insert on card_edits
begin
    insert into card_field_events
        (unique_key, unique_key_field, event_id, source, upload_id, created_at,
         field, value_json, "override", version)
    select unique_key, unique_key_field, event_id, source, upload_id, created_at,
           field, value_json, "override", version
    from card_edit_events
    where event_id = json_array('card_edit', new.uuid);

    update card
    set iban = case when new."override" = 'set' then new.value end
    where unique_key = new.unique_key and new.field = 'iban';
end
{% endset %}
{{ config(materialized='table', post_hook=apply_card_edit) }}

{% set fields = ['bank', 'card_reference', 'iban', 'account_number'] %}

with wide as (
    {{ datapath_browse.wide('card_field_events',
        row_id='unique_key', field='field', version='version', value='value_json',
        order_by='event_id', column_order=fields) }}
)
select unique_key
       {% for field in fields %}, json_extract({{ field }}, '$') as {{ field }}{% endfor %}
from wide
