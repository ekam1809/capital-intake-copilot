-- capital-intake-copilot PostgreSQL schema (Azure Database for PostgreSQL Flexible Server).
-- Applied by docker-compose (docker-entrypoint-initdb.d) and by the deployment pipeline.

CREATE TABLE IF NOT EXISTS project_requests (
    id              VARCHAR(32) PRIMARY KEY,
    state           VARCHAR(32) NOT NULL,
    title           TEXT        NOT NULL,
    facility        TEXT,
    approval_amount DOUBLE PRECISION,
    risk_band       VARCHAR(16),
    source          VARCHAR(32),
    created_at      VARCHAR(40) NOT NULL,
    updated_at      VARCHAR(40) NOT NULL,
    document        TEXT        NOT NULL,
    CONSTRAINT ck_state CHECK (state IN ('submitted','readiness_checked','evidence_gathered','scored',
                                         'drafted','pending_approval','approved','rejected','returned'))
);
CREATE INDEX IF NOT EXISTS ix_requests_state ON project_requests (state);

-- Append-only, hash-chained audit log. Application computes hash = sha256(canonical entry).
CREATE TABLE IF NOT EXISTS audit_log (
    seq         INTEGER      PRIMARY KEY,
    ts          VARCHAR(40)  NOT NULL,
    actor_id    VARCHAR(128) NOT NULL,
    actor_type  VARCHAR(16)  NOT NULL CHECK (actor_type IN ('human','ai','system')),
    action      VARCHAR(64)  NOT NULL,
    entity_id   VARCHAR(64)  NOT NULL,
    payload     TEXT         NOT NULL,
    prev_hash   CHAR(64)     NOT NULL,
    hash        CHAR(64)     NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log (entity_id);

-- Block UPDATE and DELETE on the audit table for every role, including the app role.
CREATE OR REPLACE FUNCTION audit_log_block_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only (% blocked)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_log_no_update ON audit_log;
CREATE TRIGGER trg_audit_log_no_update
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_block_mutation();

DROP TRIGGER IF EXISTS trg_audit_log_no_truncate ON audit_log;
CREATE TRIGGER trg_audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_block_mutation();

-- Least privilege: the application role may only read and append.
-- (Role is created by infra; uncomment when the role exists.)
-- REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM cic_app;
-- GRANT SELECT, INSERT ON audit_log TO cic_app;
-- GRANT SELECT, INSERT, UPDATE ON project_requests TO cic_app;
