-- Quick incoming inspection: reference cards, boards and issued work orders.
CREATE SEQUENCE inspection_booking_seq;

CREATE TABLE reference_cards (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking bigint NOT NULL UNIQUE,
    pattern char(6) NOT NULL CHECK (pattern ~ '^[01]{6}$'),
    ruling text NOT NULL CHECK (ruling IN ('retest','no_retest')),
    source_run uuid REFERENCES runs(id),
    source_record text,
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_run, source_record)
);
CREATE INDEX reference_cards_lookup ON reference_cards (pattern, ruling);
CREATE INDEX reference_cards_booking ON reference_cards (booking);
CREATE INDEX reference_cards_run ON reference_cards (source_run, booking);

CREATE TABLE inspections (
    id uuid PRIMARY KEY,
    board_no text NOT NULL UNIQUE CHECK (board_no ~ '^[A-Za-z0-9._-]{1,32}$'),
    lot text,
    supplier text,
    state text NOT NULL CHECK (state IN ('awaiting_measurement','settled','full_inspection')),
    disposition text CHECK (disposition IN ('retest','no_retest','full_inspection')),
    tests_allowed integer NOT NULL DEFAULT 2 CHECK (tests_allowed BETWEEN 1 AND 2),
    tests_used integer NOT NULL DEFAULT 0 CHECK (tests_used >= 0),
    measured jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(measured) = 'object'),
    measured_values jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(measured_values) = 'object'),
    decision jsonb,
    booking bigint NOT NULL UNIQUE,
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (tests_used <= tests_allowed),
    CHECK ((state = 'awaiting_measurement') = (disposition IS NULL)),
    CHECK ((state = 'settled') = (disposition IN ('retest','no_retest'))),
    CHECK ((state = 'full_inspection') = (disposition = 'full_inspection'))
);
CREATE INDEX inspections_booking ON inspections (booking DESC);

CREATE TABLE inspection_orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    board_no text NOT NULL REFERENCES inspections(board_no),
    item text NOT NULL CHECK (item IN ('board_mm','moisture_pct','bend_n','warp_mm','grain_delta_n','absorb_s')),
    state text NOT NULL CHECK (state IN ('ordered','claimed','returned','cancelled')),
    booking bigint NOT NULL UNIQUE,
    level integer CHECK (level IN (0,1)),
    value double precision,
    claimed_at timestamptz,
    returned_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (state <> 'returned' OR (returned_at IS NOT NULL AND level IS NOT NULL AND value IS NOT NULL)),
    CHECK (state NOT IN ('claimed','returned') OR claimed_at IS NOT NULL)
);
CREATE UNIQUE INDEX inspection_orders_open ON inspection_orders (board_no)
    WHERE state IN ('ordered','claimed');
CREATE INDEX inspection_orders_board ON inspection_orders (board_no, booking);
