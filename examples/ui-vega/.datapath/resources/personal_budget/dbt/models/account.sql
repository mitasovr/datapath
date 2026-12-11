{% set apply_account_edit %}
create trigger if not exists account_apply_edit
after insert on account_edits
begin
    insert into account_field_events
        (unique_key, unique_key_field, event_id, source, upload_id, created_at,
         field, value_json, "override", version)
    select unique_key, unique_key_field, event_id, source, upload_id, created_at,
           field, value_json, "override", version
    from account_edit_events
    where event_id = json_array('account_edit', new.uuid);

    update account
    set comment = case when new."override" = 'set' then new.value end
    where unique_key = new.unique_key and new.field = 'comment';
end
{% endset %}
{{ config(materialized='table', post_hook=apply_account_edit) }}

{% set fields = ['bank', 'name', 'account_number', 'iban', 'currency', 'holder_name', 'comment'] %}

with wide as (
    {{ datapath_browse.wide('account_field_events',
        row_id='unique_key', field='field', version='version', value='value_json',
        order_by='event_id', column_order=fields) }}
)
select wide.unique_key, identities.account_uid
       {% for field in fields %}, json_extract({{ field }}, '$') as {{ field }}{% endfor %}
from wide
join {{ ref('account_identities') }} as identities on identities.unique_key = wide.unique_key
