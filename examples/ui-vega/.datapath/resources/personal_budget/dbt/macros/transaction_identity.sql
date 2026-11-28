{% macro canonical_transaction_date(value) -%}
strftime('%Y-%m-%dT%H:%M', {{ value }})
{%- endmacro %}

{% macro canonical_transaction_amount(value) -%}
printf('%.15g', {{ value }})
{%- endmacro %}

{% macro canonical_transaction_currency(value) -%}
upper(trim({{ value }}))
{%- endmacro %}

{% macro canonical_transaction_key(date, amount, currency, occurrence) -%}
{{ canonical_transaction_date(date) }} || '|' ||
{{ canonical_transaction_amount(amount) }} || '|' ||
{{ canonical_transaction_currency(currency) }} || '|' || {{ occurrence }}
{%- endmacro %}
