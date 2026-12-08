-- Runs once, when the database volume is empty.
CREATE TABLE orders (
    id         BIGSERIAL PRIMARY KEY,
    item       TEXT NOT NULL,
    quantity   INTEGER NOT NULL,
    written_by TEXT NOT NULL,              -- the shop version that saved this order
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX orders_created_at ON orders (created_at);
