-- +up
CREATE TABLE parcels (
    id           text PRIMARY KEY,
    carrier_code text NOT NULL,
    status       text NOT NULL DEFAULT 'created',
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- +down
DROP TABLE parcels;
