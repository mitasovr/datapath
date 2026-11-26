{{ config(materialized='view') }}

WITH classified AS (
  SELECT analytics_month AS month, analytics_day AS day, currency, abs(value) AS amount,
    analytics_flow AS flow, transaction_type, group_tag_ids,
    coalesce(analytics_merchant, 'Продавец не определён') AS merchant
  FROM {{ ref('transactions_analytics_context') }}
  WHERE analytics_flow IS NOT NULL
), allocated AS (
  SELECT c.month, c.day, c.currency, c.flow,
    coalesce(tag.name, 'Без категории') AS category, c.merchant,
    c.amount / CAST(max(1, json_array_length(c.group_tag_ids)) AS REAL) AS amount,
    c.amount AS category_amount
  FROM classified c
  LEFT JOIN json_each(c.group_tag_ids) AS g
  LEFT JOIN {{ ref('tags_current') }} tag ON tag.tag_id = g.value
  WHERE c.flow = 'Расходы'
  UNION ALL
  SELECT month, day, currency, flow,
    CASE WHEN flow = 'Движение средств' THEN transaction_type ELSE '' END,
    '', amount, 0.0
  FROM classified WHERE flow <> 'Расходы'
)
SELECT month, day, currency, flow, category, merchant, sum(amount) AS amount,
  sum(category_amount) AS category_amount
FROM allocated
GROUP BY month, day, currency, flow, category, merchant
