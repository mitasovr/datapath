{% macro icard_unpack_transactions(rows, amount_expression, currency_expression, extra_fields=[]) %}
WITH RECURSIVE source_rows AS (
    SELECT *,
           substr(source_date, 7, 4) || '-' || substr(source_date, 4, 2) ||
               '-' || substr(source_date, 1, 2) || 'T' || substr(source_date, 12) AS iso_date,
           {{ amount_expression }} AS signed_amount,
           {{ currency_expression }} AS source_currency,
           instr(description, ',') AS first_comma
    FROM {{ rows }}
), comma_positions AS (
    SELECT upload_id, source_row, description, first_comma AS comma_position,
           instr(substr(description, first_comma + 1), ',') AS next_offset
    FROM source_rows
    WHERE first_comma > 0
    UNION ALL
    SELECT upload_id, source_row, description, comma_position + next_offset,
           instr(substr(description, comma_position + next_offset + 1), ',')
    FROM comma_positions
    WHERE next_offset > 0
), card_parts AS (
    SELECT src.upload_id, src.source_row,
           trim(substr(src.description, 1, first_comma - 1)) AS card_reference,
           trim(substr(src.description, first_comma + 1, comma_position - first_comma - 1)) AS merchant,
           trim(substr(src.description, comma_position + 1), ' ' || char(9, 10, 13)) AS amount_and_currency
    FROM source_rows AS src
    JOIN comma_positions AS pos USING (upload_id, source_row)
    WHERE pos.next_offset = 0 AND pos.comma_position > src.first_comma
), card_values AS (
    SELECT *,
           trim(substr(amount_and_currency, 1, length(amount_and_currency) - 4)) AS amount_text,
           substr(amount_and_currency, -3) AS currency_text
    FROM card_parts
), card_numbers AS (
    SELECT *, CASE WHEN substr(amount_text, 1, 1) IN ('-', '+')
                   THEN substr(amount_text, 2) ELSE amount_text END AS unsigned_amount_text
    FROM card_values
), card_operations AS (
    SELECT upload_id, source_row, replace(card_reference, '*', '') AS card_reference, merchant,
           {{ canonical_transaction_amount('CAST(amount_text AS REAL)') }} AS description_amount,
           {{ canonical_transaction_currency('currency_text') }} AS description_currency
    FROM card_numbers
    WHERE (card_reference GLOB '[*][0-9][0-9][0-9][0-9]'
           OR (length(card_reference) BETWEEN 8 AND 19
               AND card_reference GLOB '*[0-9]*'
               AND card_reference NOT GLOB '*[^0-9*xX]*'))
      AND merchant <> ''
      AND substr(amount_and_currency, -4, 1) = ' '
      AND currency_text GLOB '[A-Za-z][A-Za-z][A-Za-z]'
      AND unsigned_amount_text GLOB '[0-9]*'
      AND unsigned_amount_text NOT GLOB '*[^0-9.]*'
      AND length(amount_text) - length(replace(amount_text, '.', '')) <= 1
), canonical AS (
    SELECT src.*, card.card_reference, card.merchant, card.description_amount,
           card.description_currency,
           {{ canonical_transaction_date('iso_date') }} AS transaction_date,
           {{ canonical_transaction_amount('signed_amount') }} AS amount,
           {{ canonical_transaction_currency('source_currency') }} AS currency
    FROM source_rows AS src
    LEFT JOIN card_operations AS card USING (upload_id, source_row)
), numbered AS (
    SELECT *,
           row_number() OVER (
               PARTITION BY upload_id, transaction_date, amount, currency ORDER BY source_row
           ) AS occurrence
    FROM canonical
)
SELECT {{ canonical_transaction_key('iso_date', 'signed_amount', 'source_currency', 'occurrence') }} AS unique_id,
       upload_id, uploaded_at, source_row, transaction_date, amount, currency, occurrence,
       transaction_type, description, details, card_reference, merchant,
       description_amount, description_currency
       {% for field in extra_fields %}, {{ field }}{% endfor %}
FROM numbered
{% endmacro %}

{% macro icard_transaction_field_events(rows, source_name, extra_fields=[]) %}
SELECT transaction_record.unique_id AS row_id,
       json_array(transaction_record.unique_id, attribute.key) AS field_unique_key,
       json_array(upload_id, source_row, attribute.key) AS event_id,
       upload_id, uploaded_at, source_row,
       uploaded_at AS version,
       '{{ source_name }}' AS source,
       attribute.key AS field,
       json_quote(attribute.value) AS value_json
FROM {{ rows }} AS transaction_record,
     json_each(json_object(
         'unique_id', unique_id,
         'transaction_date', transaction_date,
         'amount', amount,
         'currency', currency,
         'occurrence', occurrence,
         'transaction_type', transaction_type,
         'description', description,
         'details', details,
         'card_reference', card_reference,
         'merchant', merchant,
         'description_amount', description_amount,
         'description_currency', description_currency
         {% for field in extra_fields %}, '{{ field }}', {{ field }}{% endfor %}
     )) AS attribute
WHERE attribute.type <> 'null'
{% endmacro %}
