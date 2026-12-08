{{ config(materialized='view') }}

{% set publishers = [ref('pdf_extraction_events')] %}
{% for publisher in publishers %}
{% if not loop.first %}UNION ALL{% endif %}
SELECT event, unique_key, payload
FROM {{ publisher.identifier }}
{% endfor %}
