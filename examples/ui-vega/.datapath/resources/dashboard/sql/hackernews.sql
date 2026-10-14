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

create or replace view public.hackernews_news_by_day as
select
  to_char(time at time zone 'UTC', 'YYYY-MM-DD') as day,
  count(*)::integer as news_count
from hackernews.hackernews_top
where title is not null
group by 1;

comment on view public.hackernews_news_by_day is
  'Daily counts for stories currently returned by the Hacker News top table.';
