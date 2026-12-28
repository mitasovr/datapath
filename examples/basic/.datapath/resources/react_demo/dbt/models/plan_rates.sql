{{ config(materialized='table') }}

select 'monthly' as period, 'Monthly' as label, 12 as price
union all
select 'yearly', 'Yearly', 120
