-- Refund obligations are tracked per payment, and a reservation remembers which payment confirmed it.

alter table reservations add column confirming_payment_id text;

alter table payments add column refund_due boolean not null default false;

-- Reservations confirmed before this migration were confirmed by their approved payment.
update reservations r
   set confirming_payment_id = (
       select p.mp_payment_id from payments p
        where p.reservation_id = r.id and p.status = 'approved'
        order by p.id limit 1)
 where r.status = 'confirmed';

-- Operator query: payments whose money must still be returned.
create index payments_refund_due on payments (id) where refund_due;

-- A reservation gets each reservation-level message once; payment-level messages are once per payment.
alter table outbox_messages
    add column payment_id bigint references payments (id),
    drop constraint outbox_messages_reservation_id_kind_key;

create unique index outbox_one_per_reservation_kind
    on outbox_messages (reservation_id, kind) where payment_id is null;

create unique index outbox_one_per_payment_kind
    on outbox_messages (payment_id, kind) where payment_id is not null;
