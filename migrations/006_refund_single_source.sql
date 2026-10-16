-- `payments.refund_due` becomes the only stored truth for money we owe back. The reservation-level
-- flag is dropped (it is derived from the payments at read time), after moving each flag onto the
-- payment that carries the money. Safe to run twice: everything is guarded by the column's existence.

do $$
begin
    if exists (
        select 1 from information_schema.columns
         where table_schema = current_schema()
           and table_name = 'reservations' and column_name = 'refund_due'
    ) then
        -- 1. Cancelled after payment, or confirmed with a drifted flag: the confirming deposit is owed,
        --    unless MercadoPago already reported it refunded.
        update payments p
           set refund_due = true, updated_at = now()
          from reservations r
         where r.refund_due
           and r.status in ('cancelled', 'payment_orphaned', 'payment_mismatch', 'refunded')
           and p.reservation_id = r.id
           and p.mp_payment_id = r.confirming_payment_id
           and p.status not in ('refunded', 'charged_back');

        -- 2. Flagged with no confirming payment and nothing flagged yet: the earliest approved payment.
        update payments p
           set refund_due = true, updated_at = now()
          from reservations r
         where r.refund_due
           and r.confirming_payment_id is null
           and not exists (
               select 1 from payments q where q.reservation_id = r.id and q.refund_due)
           and p.id = (
               select min(q.id) from payments q
                where q.reservation_id = r.id and q.status = 'approved');

        -- 3. A flag that no payment can carry would vanish: stop instead of forgetting a refund.
        if exists (
            select 1 from reservations r
             where r.refund_due
               and not exists (select 1 from payments p where p.reservation_id = r.id)
        ) then
            raise exception 'migration 006: reservations flagged refund_due have no payment row; '
                            'record the payment before migrating';
        end if;

        alter table reservations drop column refund_due;
    end if;
end
$$;

-- Money received for a reference that matches no reservation (S-1) has no reservation to point at.
alter table payments
    alter column reservation_id drop not null,
    add column if not exists external_reference text,
    add column if not exists mp_updated_at timestamptz;

-- Every payment is tied to a reservation or, failing that, to the reference it arrived with.
do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'payments_has_reference') then
        alter table payments add constraint payments_has_reference
            check (reservation_id is not null or external_reference is not null);
    end if;
end
$$;
