# parceltrack

Small HTTP API that tracks parcels across carriers.

- `cmd/server`: entry point
- `internal/api`: HTTP handlers and router (chi)
- `internal/store`: Postgres access
- `migrations/`: numbered SQL migrations

Run the checks with `bin/check` before you push. New migrations: `bin/migrate-new <name>`.

Clients recieve parcel status as JSON.
