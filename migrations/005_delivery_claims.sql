-- Opaque claim tokens: a new claim replaces the token, so an ack carrying an old one is detectable.
alter table reservations add column reminder_claim_token text;
alter table outbox_messages add column claim_token text;

create index reservations_reminders_due
    on reservations (reminder_due_at)
    where status = 'confirmed' and reminder_sent_at is null;

create index outbox_unsent on outbox_messages (id) where sent_at is null;
