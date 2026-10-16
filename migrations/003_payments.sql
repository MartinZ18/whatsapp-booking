alter table reservations
    add column mp_preference_id text,
    add column payment_link text;

-- One row per MercadoPago payment; the UNIQUE key makes redelivered notifications idempotent.
create table payments (
    id              bigint generated always as identity primary key,
    reservation_id  uuid not null references reservations (id),
    mp_payment_id   text not null unique,
    status          text not null,
    amount          numeric(12, 2) not null,
    currency        text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

create index payments_reservation on payments (reservation_id);

-- Messages the channel layer (n8n) must deliver. A reservation gets each kind at most once.
create table outbox_messages (
    id              bigint generated always as identity primary key,
    reservation_id  uuid not null references reservations (id),
    kind            text not null check (kind in (
        'payment_confirmed', 'payment_orphaned', 'payment_mismatch', 'refunded')),
    payload         jsonb not null,
    created_at      timestamptz not null default now(),
    claimed_at      timestamptz,
    sent_at         timestamptz,
    unique (reservation_id, kind)
);
