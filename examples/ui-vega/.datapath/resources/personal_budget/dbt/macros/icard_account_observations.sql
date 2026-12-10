{% macro icard_account_observations() %}
with holders as (
    select source, upload_id, min(name) as holder_name
    from raw_holders
    group by source, upload_id
    having count(distinct name) = 1
), fields as (
    select source, upload_id, created_at, nullif(trim(value), '') as value,
           case rtrim(trim(label), ':')
               when 'Account number' then 'account_number'
               when 'Номер на сметката' then 'account_number'
               when 'Account name' then 'name'
               when 'Име на сметката' then 'name'
               when 'Account currency' then 'currency'
               when 'Валута на сметката' then 'currency'
               when 'IBAN' then 'iban'
           end as field
    from raw_fields
    where created_at is not null
), accounts as (
    select source, upload_id, created_at,
           max(value) filter (where field = 'name') as name,
           max(value) filter (where field = 'account_number') as account_number,
           upper(max(value) filter (where field = 'currency')) as currency,
           nullif(upper(replace(replace(max(value) filter (where field = 'iban'),
                                       ' ', ''), char(160), '')), '') as iban
    from fields
    group by source, upload_id, created_at
), keyed as (
    select accounts.*, holders.holder_name,
           case when iban is not null then json_array('icard', 'iban', iban)
                else json_array('icard', 'account_number', account_number) end as unique_key
    from accounts
    left join holders using (source, upload_id)
    where iban is not null or account_number is not null
)
select json_array(unique_key, source, upload_id) as observation_id,
       created_at, 'icard' as bank, name, account_number, iban, currency, holder_name
from keyed
{% endmacro %}
