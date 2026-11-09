WITH RECURSIVE ancestry(child_tag_id, parent_tag_id) AS (
  SELECT child_tag_id, parent_tag_id FROM tag_links_current
  UNION
  SELECT ancestry.child_tag_id, link.parent_tag_id
  FROM ancestry
  JOIN tag_links_current link ON link.child_tag_id = ancestry.parent_tag_id
)
SELECT 'Tag rule references a missing tag' AS message
FROM tag_rules_current rule
LEFT JOIN tags_current tag ON tag.tag_id = rule.tag_id
WHERE tag.tag_id IS NULL
UNION ALL
SELECT 'Operation-type and fallback rules must target a group'
FROM tag_rules_current rule
JOIN tags_current tag ON tag.tag_id = rule.tag_id
WHERE rule.match_field <> 'merchant' AND tag.tag_kind <> 'group'
UNION ALL
SELECT 'Tag link references a missing tag'
FROM tag_links_current link
LEFT JOIN tags_current child ON child.tag_id = link.child_tag_id
LEFT JOIN tags_current parent ON parent.tag_id = link.parent_tag_id
WHERE child.tag_id IS NULL OR parent.tag_id IS NULL
UNION ALL
SELECT 'Tag link parent must be a group'
FROM tag_links_current link
JOIN tags_current parent ON parent.tag_id = link.parent_tag_id
WHERE parent.tag_kind <> 'group'
UNION ALL
SELECT 'Tag link already exists'
FROM tag_links_current
GROUP BY child_tag_id, parent_tag_id
HAVING count(*) > 1
UNION ALL
SELECT 'Tag link creates a cycle'
FROM ancestry
WHERE child_tag_id = parent_tag_id
