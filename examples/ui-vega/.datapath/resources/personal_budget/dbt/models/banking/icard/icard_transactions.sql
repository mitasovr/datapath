{{ config(materialized='view') }}

{% set transaction_blocks = [
    ref('icard_xls_transactions'),
    ref('icard_monthly_pdf_transactions')
] %}
{% for block in transaction_blocks %}
{% if not loop.first %}union all{% endif %}
select row_id, field_unique_key, event_id, upload_id, uploaded_at, source_row,
       version, source, field, value_json
from {{ block }}
{% endfor %}
