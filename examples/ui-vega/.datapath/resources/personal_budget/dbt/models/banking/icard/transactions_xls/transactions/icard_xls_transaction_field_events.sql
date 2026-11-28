{{ config(materialized='view') }}

SELECT transaction_record.unique_id AS row_id,
       json_array(transaction_record.unique_id, attribute.key) AS field_unique_key,
       json_array(upload_id, source_row, attribute.key) AS event_id,
       upload_id, uploaded_at, source_row,
       uploaded_at AS version,
       'icard_transactions_xls' AS source,
       attribute.key AS field,
       json_quote(attribute.value) AS value_json
FROM {{ ref('icard_xls_unpacked_transactions') }} AS transaction_record,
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
     )) AS attribute
WHERE attribute.type <> 'null'
