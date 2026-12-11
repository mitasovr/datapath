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
    set (iban, account_uid) = (
        select iban, account_uid from card_resolved where unique_key = new.unique_key
    )
    where unique_key = new.unique_key and new.field = 'iban';
end
{% endset %}
{{ config(materialized='table', pre_hook='drop trigger if exists card_apply_edit', post_hook=apply_card_edit) }}

select * from {{ ref('card_resolved') }}
