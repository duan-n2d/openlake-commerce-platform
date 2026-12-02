-- Aggregate each fact independently to avoid multiplying revenue by clickstream rows.
with orders as (
    select
        customer_id,
        count(distinct order_id) as lifetime_orders,
        sum(captured_revenue) as lifetime_revenue,
        max(order_date) as last_order_date
    from {{ ref('fact_order') }}
    group by customer_id
),
activity as (
    select
        customer_id,
        count(distinct session_id) as known_sessions,
        max(occurred_at) as last_activity_at
    from {{ ref('fact_clickstream') }}
    group by customer_id
)
select
    c.customer_id,
    c.email,
    c.full_name,
    c.loyalty_tier,
    c.city,
    c.state,
    coalesce(o.lifetime_orders, 0) as lifetime_orders,
    coalesce(o.lifetime_revenue, 0) as lifetime_revenue,
    o.last_order_date,
    coalesce(cs.known_sessions, 0) as known_sessions,
    cs.last_activity_at
from {{ ref('dim_customer') }} c
left join orders o on c.customer_id = o.customer_id
left join activity cs on c.customer_id = cs.customer_id
