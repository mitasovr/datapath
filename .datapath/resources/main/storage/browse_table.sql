-- Generated from the main resource dbt project and datapath_browse.
  select cast(null as text) as kind,
         cast(null as text) as table_name,
         cast(null as text) as column_name,
         cast(null as integer) as column_ordinal,
         cast(null as text) as declared_type,
         cast(null as text) as row_key,
         cast(null as integer) as row_ordinal,
         cast(null as text) as cell_type,
         cast(null as text) as cell_value,
         cast(null as text) as relation_type,
         cast(null as text) as relation_sql,
         cast(null as integer) as row_count
   where 0
    union all
    select 'table', 'task_events', null, null, null, null, null, null, null,
           type, sql, (select count(*) from main."task_events")
      from main.sqlite_schema
     where name = 'task_events' and type in ('table', 'view')
    union all
    select 'column', 'task_events', name, cid, type, null, null, null, null, null, null, null
      from pragma_table_xinfo('task_events')
     where hidden <> 1
    union all
    select 'cell', 'task_events', column_name, column_ordinal, null,
           row_key, row_ordinal, typeof(cell), case typeof(cell)
    when 'blob' then hex(cell)
    when 'real' then case
      when cell > 1.7976931348623157e308 then 'Infinity'
      when cell < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', cell) end
    else cast(cell as text)
  end, null, null, null
      from (
        select columns.name as column_name, columns.cid as column_ordinal,
               physical_rows.row_key, physical_rows.row_ordinal,
               case columns.name
                 when 'uuid' then physical_rows.value_0
                 when 'created_at' then physical_rows.value_1
                 when 'task_uuid' then physical_rows.value_2
                 when 'field' then physical_rows.value_3
                 when 'value' then physical_rows.value_4
               end as cell
          from (
            select json_array(
    json_array(typeof(r."uuid"), case typeof(r."uuid")
    when 'blob' then hex(r."uuid")
    when 'real' then case
      when r."uuid" > 1.7976931348623157e308 then 'Infinity'
      when r."uuid" < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', r."uuid") end
    else cast(r."uuid" as text)
  end)
  ) as row_key,
                   row_number() over (order by
                     r."uuid",
                     json_array(
    json_array(typeof(r."uuid"), case typeof(r."uuid")
    when 'blob' then hex(r."uuid")
    when 'real' then case
      when r."uuid" > 1.7976931348623157e308 then 'Infinity'
      when r."uuid" < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', r."uuid") end
    else cast(r."uuid" as text)
  end)
  ) collate binary
                   ) as row_ordinal,
                   r."uuid" as value_0,
                   r."created_at" as value_1,
                   r."task_uuid" as value_2,
                   r."field" as value_3,
                   r."value" as value_4
              from main."task_events" r
          ) physical_rows
          cross join pragma_table_xinfo('task_events') columns
         where columns.hidden <> 1
      )
    union all
    select 'table', 'task_browser_snapshot', null, null, null, null, null, null, null,
           type, sql, (select count(*) from main."task_browser_snapshot")
      from main.sqlite_schema
     where name = 'task_browser_snapshot' and type in ('table', 'view')
    union all
    select 'column', 'task_browser_snapshot', name, cid, type, null, null, null, null, null, null, null
      from pragma_table_xinfo('task_browser_snapshot')
     where hidden <> 1
    union all
    select 'cell', 'task_browser_snapshot', column_name, column_ordinal, null,
           row_key, row_ordinal, typeof(cell), case typeof(cell)
    when 'blob' then hex(cell)
    when 'real' then case
      when cell > 1.7976931348623157e308 then 'Infinity'
      when cell < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', cell) end
    else cast(cell as text)
  end, null, null, null
      from (
        select columns.name as column_name, columns.cid as column_ordinal,
               physical_rows.row_key, physical_rows.row_ordinal,
               case columns.name
                 when 'uuid' then physical_rows.value_0
                 when 'task_id' then physical_rows.value_1
                 when 'title' then physical_rows.value_2
                 when 'status' then physical_rows.value_3
                 when 'description' then physical_rows.value_4
                 when 'related_uuid' then physical_rows.value_5
                 when 'parent_uuid' then physical_rows.value_6
                 when 'planned_start' then physical_rows.value_7
                 when 'planned_end' then physical_rows.value_8
                 when 'source' then physical_rows.value_9
                 when 'deleted' then physical_rows.value_10
                 when 'kind' then physical_rows.value_11
                 when 'order_key' then physical_rows.value_12
               end as cell
          from (
            select json_array(
    json_array(typeof(r."uuid"), case typeof(r."uuid")
    when 'blob' then hex(r."uuid")
    when 'real' then case
      when r."uuid" > 1.7976931348623157e308 then 'Infinity'
      when r."uuid" < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', r."uuid") end
    else cast(r."uuid" as text)
  end)
  ) as row_key,
                   row_number() over (order by
                     r."uuid",
                     json_array(
    json_array(typeof(r."uuid"), case typeof(r."uuid")
    when 'blob' then hex(r."uuid")
    when 'real' then case
      when r."uuid" > 1.7976931348623157e308 then 'Infinity'
      when r."uuid" < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', r."uuid") end
    else cast(r."uuid" as text)
  end)
  ) collate binary
                   ) as row_ordinal,
                   r."uuid" as value_0,
                   r."task_id" as value_1,
                   r."title" as value_2,
                   r."status" as value_3,
                   r."description" as value_4,
                   r."related_uuid" as value_5,
                   r."parent_uuid" as value_6,
                   r."planned_start" as value_7,
                   r."planned_end" as value_8,
                   r."source" as value_9,
                   r."deleted" as value_10,
                   r."kind" as value_11,
                   r."order_key" as value_12
              from main."task_browser_snapshot" r
          ) physical_rows
          cross join pragma_table_xinfo('task_browser_snapshot') columns
         where columns.hidden <> 1
      )
