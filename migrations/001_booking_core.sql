-- Booking core. No free-text clinical fields: only name, phone, service and slot are stored.

create table customers (
    id          bigint generated always as identity primary key,
    phone_e164  text not null unique,
    name        text not null,
    created_at  timestamptz not null default now()
);

create table resources (
    id      bigint generated always as identity primary key,
    name    text not null,
    active  boolean not null default true
);

create table services (
    id    bigint generated always as identity primary key,
    name  text not null
);

create table reservations (
    id                   uuid primary key default gen_random_uuid(),
    customer_id          bigint not null references customers (id),
    resource_id          bigint not null references resources (id),
    service_id           bigint not null references services (id),
    starts_at            timestamptz not null,
    ends_at              timestamptz not null,
    status               text not null check (status in (
        'pending_payment', 'confirmed', 'cancelled', 'expired',
        'payment_orphaned', 'payment_mismatch', 'refunded')),
    hold_expires_at      timestamptz,
    refund_due           boolean not null default false,
    reminder_due_at      timestamptz,
    reminder_claimed_at  timestamptz,
    reminder_sent_at     timestamptz,
    created_at           timestamptz not null default now(),
    updated_at           timestamptz not null default now(),
    check (ends_at > starts_at)
);

-- The database, not the application, guarantees one live booking per slot.
create unique index reservations_one_live_per_slot
    on reservations (resource_id, starts_at)
    where status in ('pending_payment', 'confirmed');

-- At most one unpaid hold per customer.
create unique index reservations_one_pending_per_customer
    on reservations (customer_id)
    where status = 'pending_payment';

create index reservations_hold_deadline
    on reservations (hold_expires_at)
    where status = 'pending_payment';
