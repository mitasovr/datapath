{{ config(materialized='view') }}

SELECT rule.rule_id, rule.pattern, rule.provider_id, tag.name AS tag_name, tag.tag_kind, rule.match_field
FROM {{ ref('tag_rules_current') }} rule
JOIN {{ ref('tags_current') }} tag ON tag.tag_id = rule.tag_id
