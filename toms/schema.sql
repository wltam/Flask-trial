DROP TABLE IF EXISTS workflow_events;
DROP TABLE IF EXISTS task_orders;
DROP TABLE IF EXISTS approval_thresholds;
DROP TABLE IF EXISTS user_roles;
DROP TABLE IF EXISTS roles;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE roles (
    role_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    role_name   TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE user_roles (
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    role_id INTEGER NOT NULL REFERENCES roles(role_id),
    PRIMARY KEY (user_id, role_id)
);

-- The value at which each approval level joins the chain. Level 1 is the
-- first approver, level 2 the one above it and so on. An administrator can
-- change these numbers from the admin page.
CREATE TABLE approval_thresholds (
    threshold_id INTEGER PRIMARY KEY AUTOINCREMENT,
    level        INTEGER NOT NULL UNIQUE,
    role_name    TEXT    NOT NULL UNIQUE REFERENCES roles(role_name),
    from_value   REAL    NOT NULL,
    updated_by   INTEGER REFERENCES users(user_id),
    updated_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (from_value >= 0)
);

-- A task order as drafted by the IOW. The fields follow the original
-- Works Order form; the columns that other actors fill in later are kept
-- here but stay empty until their step of the workflow is reached.
CREATE TABLE task_orders (
    task_order_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_no             TEXT    NOT NULL UNIQUE,
    contract_no              TEXT    NOT NULL,
    issue_date               DATE    NOT NULL,
    days_for_completion      INTEGER NOT NULL,
    expected_completion_date DATE    NOT NULL,
    location                 TEXT    NOT NULL,
    work_details             TEXT    NOT NULL,
    estimated_value          REAL    NOT NULL,
    completion_date          DATE,
    released_to              INTEGER REFERENCES users(user_id),
    released_at              TIMESTAMP,
    submitted_at             TIMESTAMP,
    -- The approval chain that was decided when the order was submitted. It
    -- is kept so that changing the thresholds later does not move an order
    -- that is already on its way through the workflow.
    approval_chain           TEXT,
    current_status           TEXT    NOT NULL DEFAULT 'DRAFT',
    created_by               INTEGER NOT NULL REFERENCES users(user_id),
    created_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (estimated_value > 0),
    CHECK (days_for_completion > 0)
);

-- Every step of the workflow is written down here: who did what, to which
-- task order and when. This is the audit trail of the system.
CREATE TABLE workflow_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    task_order_id INTEGER NOT NULL REFERENCES task_orders(task_order_id),
    action        TEXT    NOT NULL,
    actor_id      INTEGER NOT NULL REFERENCES users(user_id),
    actor_role    TEXT,
    from_status   TEXT,
    to_status     TEXT,
    comment       TEXT,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
