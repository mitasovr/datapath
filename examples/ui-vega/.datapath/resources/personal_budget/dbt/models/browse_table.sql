{{ config(materialized='view') }}

{{ datapath_browse.browse('budget_statement_imports', 'uuid') }}
union all
{{ datapath_browse.browse('budget_statement_violations', ['uuid', 'message']) }}
