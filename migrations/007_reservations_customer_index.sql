-- Customer listings (active_views) filter reservations by customer and a future start time.
create index reservations_customer_starts
    on reservations (customer_id, starts_at);
