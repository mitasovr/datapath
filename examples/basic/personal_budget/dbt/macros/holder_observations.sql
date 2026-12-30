{% macro holder_observations() %}
with recursive uppercase as (
    select upload_id, source_row, uploaded_at, name, 1 as position, '' as unique_key
    from observations
    where trim(name, ' ' || char(9, 10, 13, 160)) <> ''
    union all
    select upload_id, source_row, uploaded_at, name, position + 1,
           unique_key || case
               -- SQLite upper() handles ASCII. Include Cyrillic names in iCard exports.
               when unicode(substr(name, position, 1)) between 1072 and 1103
               then char(unicode(substr(name, position, 1)) - 32)
               when unicode(substr(name, position, 1)) between 1104 and 1119
               then char(unicode(substr(name, position, 1)) - 80)
               else upper(substr(name, position, 1))
           end
    from uppercase
    where position <= length(name)
)
select json_array(unique_key, upload_id, source_row) as observation_id,
       uploaded_at, uploaded_at as version,
       name, cast(null as text) as alias_for
from uppercase
where position > length(name)
{% endmacro %}
