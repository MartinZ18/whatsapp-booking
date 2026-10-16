# n8n workflows

n8n is the channel layer of the booking service. It never writes state: every action goes through the
booking API (`X-API-Key` header, with one of two keys, see Credentials). Four workflows live in `workflows/`:

| File | Trigger | What it does |
|------|---------|--------------|
| `whatsapp-assistant.json` | WhatsApp Trigger (inbound messages) | AI Agent (Groq) lists, books, reschedules and cancels the sender's own reservations through HTTP tools and replies on WhatsApp |
| `reminders.json` | every 5 min | `POST /reminders/claim` (limit 20), sends a template per item, then `POST /reminders/{id}/sent` |
| `notifier.json` | every 1 min | `POST /outbox/claim` (limit 20), routes on `kind`, sends a template, then `POST /outbox/{id}/sent` |
| `expire-holds.json` | every 2 min | `POST /internal/expire-holds` |

## Import

1. Start the stack (`docker compose up`) and open n8n at `http://localhost:5678`.
2. Create the credentials listed below.
3. In n8n: **Workflows > Import from file**, once per JSON file.
4. Open each imported workflow and re-select the credential on every node that shows a warning icon
   (the files carry the placeholder id `REPLACE_AFTER_IMPORT`, never a real secret).
5. Create the WhatsApp templates (see below) and wait for Meta to approve them.
6. Activate the four workflows.

## Credentials

| Credential type in n8n | Name used in the files | Used by |
|------------------------|------------------------|---------|
| WhatsApp Business Cloud API (`whatsAppApi`) | `WhatsApp Cloud API` | every node that sends a message |
| WhatsApp Trigger API (`whatsAppTriggerApi`) | `WhatsApp Trigger` | the inbound trigger (needs the Meta app id and secret) |
| Groq (`groqApi`) | `Groq` | the chat model of the assistant |
| Header Auth (`httpHeaderAuth`), header name `X-API-Key`, value = the API's `API_KEY` (operator) | `Booking API Key` | the three scheduled workflows: `reminders.json`, `notifier.json`, `expire-holds.json` |
| Header Auth (`httpHeaderAuth`), header name `X-API-Key`, value = the API's `ASSISTANT_API_KEY` | `Booking Assistant Key` | the seven HTTP tools of `whatsapp-assistant.json` |

Why two keys: the assistant fills part of each tool URL with text from the model. n8n resolves dot
segments (`..`, `%2e%2e`) when it builds the request, so an injected id like `../../../reservations/<uuid>/cancel`
could climb out of `/customers/{phone}/...` into an operator route that has no ownership check. The assistant
key is therefore accepted only on `GET /availability`, `POST /reservations` and `/customers/{phone}/...`;
any other route answers `403 forbidden_for_assistant_key`, whatever the path looks like. The operator key
keeps full access and must never be given to the assistant workflow. With `APP_ENV=prod` the API refuses to
start unless `ASSISTANT_API_KEY` is set and differs from `API_KEY`.

## Environment variables

Set on the n8n container (the compose file already sets `BOOKING_API_URL`, `N8N_BLOCK_ENV_ACCESS_IN_NODE`,
`EXECUTIONS_DATA_SAVE_ON_SUCCESS` and passes `WHATSAPP_PHONE_NUMBER_ID` from your `.env`):

| Variable | Example | Purpose |
|----------|---------|---------|
| `BOOKING_API_URL` | `http://api:8000` | base URL of the booking API in the three scheduled workflows |
| `WHATSAPP_PHONE_NUMBER_ID` | `123456789012345` | sender phone number id used by every WhatsApp node |
| `N8N_BLOCK_ENV_ACCESS_IN_NODE` | `false` | n8n 2.x blocks `$env` in expressions by default; the workflows read the variables above through `$env`, so this must be `false` |

Two values are fixed in the assistant's HTTP tools because the tool nodes do not accept expression
placeholders in the URL: the base URL `http://api:8000` and the resource id `1` (the seeded demo
resource). To point at another API or resource, search and replace those strings in the six tool
nodes (`check_availability`, `book_appointment`, `list_my_reservations`, `get_reservation`,
`reschedule_appointment`, `cancel_appointment`, `get_new_payment_link`) and in the `resource_id` body
parameter of `book_appointment`. The service ids
(1 = initial consultation, 2 = follow-up) are listed in the system prompt of the `Reservation Assistant` node;
edit them there if the catalog differs.

## WhatsApp message templates

Business-initiated messages outside the 24 h customer window must use approved templates. Create all of
these in Meta Business Manager (WhatsApp Manager > Message templates). Category `UTILITY`, language
`Spanish (ARG)` = `es_AR`, body only (no header, footer or buttons). The template name and language
in the workflow nodes are `<name>|es_AR`.

| Name | Variables | Body text |
|------|-----------|-----------|
| `booking_reminder_24h` | 1 name, 2 service, 3 date, 4 time | `Hola {{1}}, le recordamos su turno de {{2}} el {{3}} a las {{4}} (horario de Mendoza). Si necesita reprogramarlo o cancelarlo, responda a este mensaje.` |
| `booking_confirmed` | 1 name, 2 date, 3 time | `Hola {{1}}, recibimos su pago y su turno quedó confirmado para el {{2}} a las {{3}} (horario de Mendoza). Le enviaremos un recordatorio un día antes.` |
| `booking_payment_orphaned` | 1 name, 2 date, 3 time | `Hola {{1}}, recibimos su pago, pero el turno del {{2}} a las {{3}} ya no estaba disponible. Una persona del equipo se comunicará con usted para gestionar la devolución o un nuevo horario.` |
| `booking_payment_mismatch` | 1 name, 2 date, 3 time | `Hola {{1}}, el importe del pago recibido para el turno del {{2}} a las {{3}} no coincide con la seña requerida, por lo que el turno no pudo confirmarse. Una persona del equipo se comunicará con usted para resolverlo.` |
| `booking_refunded` | 1 name, 2 date, 3 time | `Hola {{1}}, se registró la devolución del pago de su turno del {{2}} a las {{3}} y el turno fue liberado. Si desea reservar nuevamente, escríbanos por este medio.` |

Variables are filled in this order by the workflows. Dates are rendered `dd/mm/yyyy`, times `HH:mm`, both
already in Mendoza local time (the API returns ISO 8601 with the `-03:00` offset and the workflows only
reformat the text).

## How a message flows

1. A customer writes to the business number. Meta calls the WhatsApp Trigger webhook.
2. Non-text messages get a fixed "text only" reply. Status events are ignored.
3. The text, the sender phone and the profile name go to the AI Agent (Groq). The agent reads the
   conversation window kept in memory under the sender's phone.
4. The agent calls the HTTP tools: `check_availability`, then `book_appointment`, which returns the MercadoPago
   `payment_link`. To see, move, cancel or re-link a booking it first calls `list_my_reservations`.
   The phone sent to the API always comes from the WhatsApp sender (the trigger), never from the model.
5. The agent confirms date and time in Mendoza time, sends the payment link and answers on WhatsApp through
   the `Send Reply` node. If the agent fails, `Send Handoff Notice` tells the customer that a person will follow up.
6. When MercadoPago confirms the payment, the API queues an outbox message. `notifier.json` claims it each
   minute, sends the matching template and acknowledges it with the claim token.
7. `reminders.json` claims due reminders every 5 minutes and sends `booking_reminder_24h`. A failed send
   goes to the error output and is not acknowledged, so the item becomes claimable again after the lease
   (10 min for reminders, 5 min for the outbox). A run handles at most 20 items, well inside the lease.
8. `expire-holds.json` frees unpaid holds every 2 minutes.

Delivery is at-least-once: if a run outlives its lease, a message can be sent twice.

## Privacy note: ephemeral memory

The assistant uses the **Simple Memory** node (in-process window of 10 messages, keyed by the sender's
phone). Message text is held only in the n8n process memory: it is not written to Postgres or any other
store, and it disappears when n8n restarts. Do not replace it with Postgres, Redis or any persistent chat
memory: messages can contain health information (Ley 25.326), and the API schema deliberately has no
free-text clinical field. The system prompt tells the agent never to ask for clinical details.

Also keep n8n execution data from storing message text: set `EXECUTIONS_DATA_SAVE_ON_SUCCESS=none` (and
consider `EXECUTIONS_DATA_SAVE_ON_ERROR=none`) on the n8n container, because execution logs contain the
inputs and outputs of every node.

After a restart the agent forgets earlier turns, but it does not lose the customer's bookings: it calls
`list_my_reservations` (`GET /customers/{phone}/reservations`) and finds them again by the sender's phone.

## Assistant tools and ownership

| Tool | API call |
|------|----------|
| `check_availability` | `GET /availability` |
| `book_appointment` | `POST /reservations` (body built from structured fields, see below) |
| `list_my_reservations` | `GET /customers/{phone}/reservations` |
| `get_reservation` | `GET /customers/{phone}/reservations/{id}` |
| `reschedule_appointment` | `POST /customers/{phone}/reservations/{id}/reschedule` |
| `cancel_appointment` | `POST /customers/{phone}/reservations/{id}/cancel` |
| `get_new_payment_link` | `POST /customers/{phone}/reservations/{id}/payment-link` |

- `{phone}` is filled by an n8n expression from the WhatsApp trigger (`Extract Message`), not by the model. The
  API answers 404 for a reservation that belongs to another phone, the same as for a missing one, so a leaked
  or injected id is useless. The model only supplies the reservation id, which must come from `list_my_reservations`.
- `book_appointment` sends `phone`, `name`, `resource_id`, `service_id` and `starts_at` as separate body
  parameters, so n8n JSON-encodes each value; a name with quotes cannot add or override fields. The API also rejects
  unknown fields and non-integer ids.
- The plain `/reservations/{id}...` routes stay available for operators and are not wired to any assistant tool, and the assistant key cannot call them.
