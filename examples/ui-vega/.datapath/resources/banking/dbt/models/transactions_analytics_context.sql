{{ config(materialized='view') }}

SELECT t.*,
  substr(occurred_at, 1, 10) AS analytics_day,
  substr(occurred_at, 1, 7) AS analytics_month,
  CASE WHEN merchant_rule_status = 'matched' THEN merchant END AS analytics_merchant,
  CASE WHEN json_array_length(group_tag_ids) = 0 THEN json_array('Без категории')
    ELSE (
      SELECT json_group_array(coalesce(tag.name, 'Без категории'))
      FROM json_each(t.group_tag_ids) g LEFT JOIN {{ ref('tags_current') }} tag ON tag.tag_id = g.value
    ) END AS analytics_categories,
    CASE
      WHEN value = 0 OR provider_id IN ('acceptance-bank-a', 'acceptance-bank-b') THEN NULL
      WHEN value > 0 AND transaction_type = 'Received bank transfer' THEN 'Доходы'
      WHEN transaction_type IN ('Balance transfer', 'Internal Transfer', 'Outgoing bank transfer',
        'Received bank transfer', 'Top-up', 'Cash withdrawal') THEN 'Движение средств'
      WHEN value > 0 AND transaction_type IN ('Refund', 'Online payment', 'Utility Bills',
        'POS Payment', 'Card payment') THEN 'Возвраты'
      WHEN value > 0 THEN 'Доходы'
      ELSE 'Расходы'
    END AS analytics_flow
FROM {{ ref('transactions_tagged') }} t
