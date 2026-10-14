create or replace view public.hackernews_top_stories as
select
  id::text as id,
  title,
  "by" as author,
  score::integer as score,
  descendants::integer as comment_count,
  time as published_at,
  url
from hackernews.hackernews_top
where title is not null;

comment on view public.hackernews_top_stories is
  'Top Hacker News stories exposed by the Datapath example resource.';
