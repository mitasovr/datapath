{{ datapath_browse.browse('front_page', 'id') }}
union all
{{ datapath_browse.browse('live_stories', 'id', parent='front_page') }}
union all
{{ datapath_browse.browse('read_state', 'row_id', parent='front_page') }}
union all
{{ datapath_browse.browse('read_journal', ['row_id', 'field', 'version'], parent='read_state') }}
union all
{{ datapath_browse.browse('read_events', 'uuid', parent='read_journal') }}
