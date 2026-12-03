{{ config(materialized='view') }}

{{ datapath_browse.browse('uploaded_files', 'uuid', qualify_schema=false) }}
union all
{{ datapath_browse.browse('ready_events', 'unique_key', qualify_schema=false) }}
union all
{{ datapath_browse.browse('duplicate_uploads', 'uuid', qualify_schema=false) }}
