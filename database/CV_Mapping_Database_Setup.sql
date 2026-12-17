-- ======================================================================
-- CV MAPPING MODULE | MySQL Database Setup | Version 1.0
-- Target: MySQL Server 8.0.16+ or MySQL 8.4 (MySQL Workbench).
-- Creates a standalone, single-organization database for React + FastAPI.
-- Run this entire file once using an account with CREATE privileges.
-- Safe to rerun against this same schema version: no DROP, DELETE or TRUNCATE.
-- No sample candidates, hard-coded positions, default login or API secrets.
-- Future schema changes should be managed using migrations (e.g. Alembic).
-- All application connections and workers should use the UTC time zone.
-- ======================================================================

CREATE DATABASE IF NOT EXISTS cv_mapping_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_0900_ai_ci;

USE cv_mapping_db;
SET NAMES utf8mb4 COLLATE utf8mb4_0900_ai_ci;
SET SESSION time_zone = '+00:00';

-- 01. Schema version and module settings
CREATE TABLE IF NOT EXISTS schema_migrations (
    version_number VARCHAR(32) PRIMARY KEY,
    description VARCHAR(255) NOT NULL,
    applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS module_settings (
    setting_key VARCHAR(100) PRIMARY KEY,
    setting_value JSON NOT NULL,
    description VARCHAR(500) NOT NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;

-- 02. Module users. Onboard the owner from the backend or map the main
-- platform's existing authenticated users through external_user_ref.
-- password_hash is optional for externally authenticated users.
CREATE TABLE IF NOT EXISTS app_users (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    external_user_ref VARCHAR(191) NULL,
    full_name VARCHAR(200) NOT NULL,
    email VARCHAR(254) NOT NULL,
    password_hash VARCHAR(255) NULL,
    role ENUM('owner','reviewer','viewer') NOT NULL DEFAULT 'viewer',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_user_email (email),
    UNIQUE KEY uq_user_external_ref (external_user_ref),
    KEY idx_user_role_active (role, is_active),
    CONSTRAINT chk_user_active CHECK (is_active IN (0,1))
) ENGINE=InnoDB;

-- 03. Positions and immutable published versions
CREATE TABLE IF NOT EXISTS positions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    position_code VARCHAR(64) NOT NULL,
    position_name VARCHAR(200) NOT NULL,
    department VARCHAR(150) NULL,
    position_status ENUM('active','archived') NOT NULL DEFAULT 'active',
    created_by BIGINT UNSIGNED NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_position_code (position_code),
    KEY idx_position_status_name (position_status, position_name),
    CONSTRAINT fk_positions_creator FOREIGN KEY (created_by) REFERENCES app_users(id)
) ENGINE=InnoDB;

-- Publish a new version rather than modifying a version used by a batch.
-- Backend must enforce immutable published versions and choose the current
-- published version when starting a new batch.
CREATE TABLE IF NOT EXISTS position_versions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    position_id BIGINT UNSIGNED NOT NULL,
    version_number INT UNSIGNED NOT NULL,
    position_name_snapshot VARCHAR(200) NOT NULL,
    job_description TEXT NULL,
    version_status ENUM('draft','published','superseded') NOT NULL DEFAULT 'draft',
    created_by BIGINT UNSIGNED NOT NULL,
    published_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_position_version (position_id, version_number),
    UNIQUE KEY uq_position_version_pair (id, position_id),
    KEY idx_pv_current (position_id, version_status, version_number),
    CONSTRAINT fk_pv_position FOREIGN KEY (position_id) REFERENCES positions(id),
    CONSTRAINT fk_pv_creator FOREIGN KEY (created_by) REFERENCES app_users(id),
    CONSTRAINT chk_pv_version CHECK (version_number >= 1)
) ENGINE=InnoDB;

-- Dynamic output columns; no database ALTER TABLE when adding a field.
-- e.g. full_name, phone, email, education, relevant_experience, certificates.
-- Fields are display/extraction definitions; matching criteria are separate.
CREATE TABLE IF NOT EXISTS position_fields (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    position_version_id BIGINT UNSIGNED NOT NULL,
    field_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_general_ci NOT NULL,
    field_label VARCHAR(200) NOT NULL,
    data_type ENUM('text','long_text','integer','decimal','date','boolean',
                   'email','phone','url','list','json') NOT NULL DEFAULT 'text',
    extraction_instruction TEXT NULL,
    profile_source_key VARCHAR(100) NULL,
    field_options JSON NULL,
    is_required BOOLEAN NOT NULL DEFAULT FALSE,
    is_contact_or_private BOOLEAN NOT NULL DEFAULT FALSE,
    display_order INT UNSIGNED NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_field_key_version (position_version_id, field_key),
    UNIQUE KEY uq_field_version_pair (id, position_version_id),
    KEY idx_field_display (position_version_id, display_order, id),
    CONSTRAINT fk_pf_version FOREIGN KEY (position_version_id)
        REFERENCES position_versions(id),
    CONSTRAINT chk_pf_required CHECK (is_required IN (0,1)),
    CONSTRAINT chk_pf_private CHECK (is_contact_or_private IN (0,1))
) ENGINE=InnoDB;

-- Job-related requirements only. Never use contact information or irrelevant
-- personal characteristics as employment criteria.
CREATE TABLE IF NOT EXISTS position_criteria (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    position_version_id BIGINT UNSIGNED NOT NULL,
    criterion_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_general_ci NOT NULL,
    criterion_label VARCHAR(200) NOT NULL,
    requirement_text TEXT NOT NULL,
    requirement_type ENUM('experience','education','skill','certification','other') NOT NULL DEFAULT 'other',
    is_essential BOOLEAN NOT NULL DEFAULT FALSE,
    display_order INT UNSIGNED NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_criterion_key_version (position_version_id, criterion_key),
    UNIQUE KEY uq_criterion_version_pair (id, position_version_id),
    KEY idx_criterion_order (position_version_id, display_order, id),
    CONSTRAINT fk_pc_version FOREIGN KEY (position_version_id)
        REFERENCES position_versions(id),
    CONSTRAINT chk_pc_essential CHECK (is_essential IN (0,1))
) ENGINE=InnoDB;

-- 04. Candidate profiles and private contact information
CREATE TABLE IF NOT EXISTS candidates (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    candidate_ref CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    profile_status ENUM('active','archived') NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_candidate_ref (candidate_ref),
    KEY idx_candidate_status (profile_status, created_at)
) ENGINE=InnoDB;

-- Access through authorized backend endpoints only. Contact details are
-- not sent for matching; use TLS and encrypted database/storage in deployment.
-- Email and phone are not unique: missing or shared contact details must not
-- merge different candidates automatically.
CREATE TABLE IF NOT EXISTS candidate_contacts (
    candidate_id BIGINT UNSIGNED PRIMARY KEY,
    full_name VARCHAR(250) NULL,
    email VARCHAR(254) NULL,
    phone VARCHAR(80) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    KEY idx_contact_email (email),
    KEY idx_contact_name (full_name),
    CONSTRAINT fk_cc_candidate FOREIGN KEY (candidate_id) REFERENCES candidates(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- 05. CV files and reusable extraction cache
-- Files live in private persistent storage, not as MySQL BLOBs.
-- sha256_hex is a SHA-256 hash of the original file bytes.
-- candidate_id may be assigned after extraction; do not overwrite the
-- candidate association of a document already used by published results.
CREATE TABLE IF NOT EXISTS cv_documents (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    candidate_id BIGINT UNSIGNED NULL,
    uploaded_by BIGINT UNSIGNED NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    storage_key VARCHAR(512) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    mime_type VARCHAR(150) NOT NULL,
    file_size_bytes BIGINT UNSIGNED NOT NULL,
    sha256_hex CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    page_count INT UNSIGNED NULL,
    data_classification ENUM('synthetic','anonymized','real_candidate') NOT NULL DEFAULT 'real_candidate',
    document_status ENUM('uploaded','validated','invalid','archived') NOT NULL DEFAULT 'uploaded',
    validation_message VARCHAR(500) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_doc_hash (sha256_hex),
    UNIQUE KEY uq_doc_storage (storage_key),
    KEY idx_doc_candidate (candidate_id, created_at),
    KEY idx_doc_status (document_status, created_at),
    CONSTRAINT fk_doc_candidate FOREIGN KEY (candidate_id) REFERENCES candidates(id),
    CONSTRAINT fk_doc_uploader FOREIGN KEY (uploaded_by) REFERENCES app_users(id),
    CONSTRAINT chk_doc_size CHECK (file_size_bytes > 0)
) ENGINE=InnoDB;

-- Local document extraction, provider/model, prompt version and reusable
-- structured facts. Cache only validated outputs. For real CVs keep raw text
-- private; never submit personal/confidential information to free Gemini.
-- extraction_version_key identifies the parser+prompt+model+schema settings.
CREATE TABLE IF NOT EXISTS cv_extractions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    document_id BIGINT UNSIGNED NOT NULL,
    extraction_version_key VARCHAR(191) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    parser_version VARCHAR(100) NOT NULL,
    prompt_version VARCHAR(100) NOT NULL,
    model_name VARCHAR(100) NULL,
    extracted_text LONGTEXT NULL,
    profile_json JSON NULL,
    source_pages_json JSON NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_extraction_cache (document_id, extraction_version_key),
    UNIQUE KEY uq_extraction_doc_pair (id, document_id),
    CONSTRAINT fk_extraction_document FOREIGN KEY (document_id) REFERENCES cv_documents(id)
) ENGINE=InnoDB;

-- 06. Upload batches and frozen position selections
CREATE TABLE IF NOT EXISTS batches (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    batch_ref CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    batch_name VARCHAR(200) NOT NULL,
    created_by BIGINT UNSIGNED NOT NULL,
    batch_status ENUM('draft','queued','processing','paused','completed',
                      'completed_with_errors','cancelled') NOT NULL DEFAULT 'draft',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_batch_ref (batch_ref),
    KEY idx_batch_status_created (batch_status, created_at),
    CONSTRAINT fk_batch_creator FOREIGN KEY (created_by) REFERENCES app_users(id)
) ENGINE=InnoDB;

-- Exactly one version of each position within a batch.
CREATE TABLE IF NOT EXISTS batch_positions (
    batch_id BIGINT UNSIGNED NOT NULL,
    position_id BIGINT UNSIGNED NOT NULL,
    position_version_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (batch_id, position_version_id),
    UNIQUE KEY uq_batch_one_version (batch_id, position_id),
    CONSTRAINT fk_bp_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE,
    CONSTRAINT fk_bp_version_position FOREIGN KEY (position_version_id, position_id)
        REFERENCES position_versions(id, position_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS batch_documents (
    batch_id BIGINT UNSIGNED NOT NULL,
    document_id BIGINT UNSIGNED NOT NULL,
    upload_filename VARCHAR(255) NOT NULL,
    added_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (batch_id, document_id),
    KEY idx_bd_document (document_id, batch_id),
    CONSTRAINT fk_bd_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE,
    CONSTRAINT fk_bd_document FOREIGN KEY (document_id) REFERENCES cv_documents(id)
) ENGINE=InnoDB;

-- 07. Durable worker queue: exactly one job per CV per batch.
-- Worker claims via row locks and writes a unique lease_token. On completion
-- update only WHERE id = ? AND lease_token = ?. Expired leases are recovered
-- by the backend; do not allow stale workers to commit late results.
CREATE TABLE IF NOT EXISTS cv_jobs (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    batch_id BIGINT UNSIGNED NOT NULL,
    document_id BIGINT UNSIGNED NOT NULL,
    job_status ENUM('queued','processing','retry_wait','quota_wait',
                    'completed','failed','cancelled') NOT NULL DEFAULT 'queued',
    stage ENUM('validation','text_extraction','ai_analysis','field_validation','persist','done')
        NOT NULL DEFAULT 'validation',
    priority TINYINT UNSIGNED NOT NULL DEFAULT 0,
    attempt_count INT UNSIGNED NOT NULL DEFAULT 0,
    max_attempts INT UNSIGNED NOT NULL DEFAULT 5,
    next_attempt_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    lease_token CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    lease_worker_id VARCHAR(100) NULL,
    lease_expires_at DATETIME(6) NULL,
    last_error_code VARCHAR(80) NULL,
    last_error_summary VARCHAR(500) NULL,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_job_batch_document (batch_id, document_id),
    UNIQUE KEY uq_job_lease_token (lease_token),
    KEY idx_job_dispatch (job_status, next_attempt_at, priority, id),
    KEY idx_job_expired_lease (job_status, lease_expires_at),
    KEY idx_job_batch_status (batch_id, job_status),
    CONSTRAINT fk_job_batch_doc FOREIGN KEY (batch_id, document_id)
        REFERENCES batch_documents(batch_id, document_id),
    CONSTRAINT chk_job_max_attempts CHECK (max_attempts > 0),
    CONSTRAINT chk_job_attempts CHECK (attempt_count <= max_attempts)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS cv_job_events (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    job_id BIGINT UNSIGNED NOT NULL,
    event_type VARCHAR(60) NOT NULL,
    event_summary VARCHAR(500) NULL,
    event_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY idx_job_event_timeline (job_id, event_at, id),
    CONSTRAINT fk_jobe_job FOREIGN KEY (job_id) REFERENCES cv_jobs(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- 08. Gemini credential metadata and project-level scheduling
-- Import database rows from allowed credentials at application startup.
-- Actual secrets remain in GEMINI_API_KEY in a protected environment or
-- secret manager. Never save raw keys in any table, log or frontend response.
-- Project quotas are shared by credentials in the same Google Cloud project.
CREATE TABLE IF NOT EXISTS ai_api_projects (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    provider VARCHAR(40) NOT NULL DEFAULT 'gemini',
    provider_project_ref VARCHAR(191) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    project_label VARCHAR(150) NOT NULL,
    service_tier ENUM('free_test','paid_approved') NOT NULL DEFAULT 'free_test',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    cooldown_until DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_api_project (provider, provider_project_ref),
    KEY idx_project_avail (enabled, cooldown_until),
    CONSTRAINT chk_project_enabled CHECK (enabled IN (0,1))
) ENGINE=InnoDB;

-- Limit values are set from actual current provider quotas; NULL = unknown,
-- not unlimited. Backend must verify unknown limits before dispatch.
CREATE TABLE IF NOT EXISTS ai_project_model_limits (
    project_id BIGINT UNSIGNED NOT NULL,
    model_name VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    requests_per_minute INT UNSIGNED NULL,
    input_tokens_per_minute BIGINT UNSIGNED NULL,
    requests_per_day INT UNSIGNED NULL,
    daily_input_token_limit BIGINT UNSIGNED NULL,
    max_concurrency INT UNSIGNED NOT NULL DEFAULT 1,
    quota_reset_timezone VARCHAR(64) NOT NULL DEFAULT 'America/Los_Angeles',
    next_allowed_at DATETIME(6) NULL,
    last_quota_refresh_at DATETIME(6) NULL,
    PRIMARY KEY (project_id, model_name),
    CONSTRAINT fk_limit_project FOREIGN KEY (project_id) REFERENCES ai_api_projects(id),
    CONSTRAINT chk_limit_concurrency CHECK (max_concurrency >= 1)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS ai_api_credentials (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id BIGINT UNSIGNED NOT NULL,
    key_alias VARCHAR(120) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    health_status ENUM('healthy','cooldown','disabled') NOT NULL DEFAULT 'healthy',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_used_at DATETIME(6) NULL,
    cooldown_until DATETIME(6) NULL,
    consecutive_failures INT UNSIGNED NOT NULL DEFAULT 0,
    average_latency_ms DECIMAL(12,2) NULL,
    last_error_code VARCHAR(80) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_credential_alias (key_alias),
    UNIQUE KEY uq_credential_project (id, project_id),
    KEY idx_credential_ready (project_id, enabled, health_status, cooldown_until, last_used_at),
    CONSTRAINT fk_cred_project FOREIGN KEY (project_id) REFERENCES ai_api_projects(id),
    CONSTRAINT chk_cred_enabled CHECK (enabled IN (0,1)),
    CONSTRAINT chk_cred_latency CHECK (average_latency_ms IS NULL OR average_latency_ms >= 0)
) ENGINE=InnoDB;

-- Reserve an API attempt atomically under the project/model row lock.
-- Enforce RPM/TPM/RPD, cooldown and concurrency in FastAPI/worker by counting
-- reserved attempts and token estimates; project-wide limits must be honored.
-- All errors must be sanitized: do not store raw CV content or API secrets.
CREATE TABLE IF NOT EXISTS ai_api_attempts (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    job_id BIGINT UNSIGNED NOT NULL,
    request_sequence INT UNSIGNED NOT NULL,
    project_id BIGINT UNSIGNED NOT NULL,
    credential_id BIGINT UNSIGNED NOT NULL,
    model_name VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_purpose ENUM('extract','map','verify') NOT NULL,
    attempt_status ENUM('reserved','running','succeeded','timed_out','rate_limited',
                        'transient_error','permanent_error','cancelled') NOT NULL DEFAULT 'reserved',
    reserved_input_tokens BIGINT UNSIGNED NOT NULL DEFAULT 0,
    actual_input_tokens BIGINT UNSIGNED NULL,
    actual_output_tokens BIGINT UNSIGNED NULL,
    http_status SMALLINT UNSIGNED NULL,
    provider_request_id VARCHAR(191) NULL,
    error_code VARCHAR(80) NULL,
    error_summary VARCHAR(500) NULL,
    retry_after_seconds INT UNSIGNED NULL,
    latency_ms INT UNSIGNED NULL,
    reserved_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    expires_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_api_request_sequence (job_id, request_sequence),
    KEY idx_api_usage_window (project_id, model_name, reserved_at),
    KEY idx_api_inflight (project_id, model_name, attempt_status, expires_at),
    KEY idx_api_key_history (credential_id, reserved_at),
    CONSTRAINT fk_attempt_job FOREIGN KEY (job_id) REFERENCES cv_jobs(id),
    CONSTRAINT fk_attempt_credential_project FOREIGN KEY (credential_id, project_id)
        REFERENCES ai_api_credentials(id, project_id),
    CONSTRAINT fk_attempt_model_limit FOREIGN KEY (project_id, model_name)
        REFERENCES ai_project_model_limits(project_id, model_name)
) ENGINE=InnoDB;

-- 09. Candidate-to-position mapping and reviewed dynamic values
-- Keep an assessment row for every selected position, including unclear or
-- no-evidence cases. This is decision support, NOT an automatic hire/reject.
-- Reviewer must be able to see ALL uploaded candidates and override results.
CREATE TABLE IF NOT EXISTS candidate_mappings (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    batch_id BIGINT UNSIGNED NOT NULL,
    document_id BIGINT UNSIGNED NOT NULL,
    position_version_id BIGINT UNSIGNED NOT NULL,
    extraction_id BIGINT UNSIGNED NULL,
    ai_suggestion ENUM('suggested','unclear','no_documented_match','not_assessed')
        NOT NULL DEFAULT 'not_assessed',
    ai_summary TEXT NULL,
    model_name VARCHAR(100) NULL,
    prompt_version VARCHAR(100) NULL,
    review_status ENUM('pending','confirmed','corrected','not_selected') NOT NULL DEFAULT 'pending',
    reviewed_by BIGINT UNSIGNED NULL,
    reviewed_at DATETIME(6) NULL,
    review_notes TEXT NULL,
    row_version INT UNSIGNED NOT NULL DEFAULT 1,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_mapping_batch_cv_position (batch_id, document_id, position_version_id),
    UNIQUE KEY uq_mapping_version_pair (id, position_version_id),
    KEY idx_mapping_position_results (batch_id, position_version_id, review_status, id),
    KEY idx_mapping_document (document_id, position_version_id),
    CONSTRAINT fk_mapping_batch_document FOREIGN KEY (batch_id, document_id)
        REFERENCES batch_documents(batch_id, document_id),
    CONSTRAINT fk_mapping_batch_position FOREIGN KEY (batch_id, position_version_id)
        REFERENCES batch_positions(batch_id, position_version_id),
    CONSTRAINT fk_mapping_extraction_document FOREIGN KEY (extraction_id, document_id)
        REFERENCES cv_extractions(id, document_id),
    CONSTRAINT fk_mapping_reviewer FOREIGN KEY (reviewed_by) REFERENCES app_users(id),
    CONSTRAINT chk_mapping_row_version CHECK (row_version >= 1)
) ENGINE=InnoDB;

-- Field values are JSON scalars/arrays/objects, with type validation in Python.
-- Missing fields are represented as SQL NULL, not fabricated values.
-- owner_override_active permits an explicit NULL override and preserves AI data.
-- Composite FKs prevent accidentally assigning a field to another position.
CREATE TABLE IF NOT EXISTS mapping_values (
    mapping_id BIGINT UNSIGNED NOT NULL,
    position_version_id BIGINT UNSIGNED NOT NULL,
    field_id BIGINT UNSIGNED NOT NULL,
    ai_value JSON NULL,
    extraction_status ENUM('documented','not_mentioned','unclear','conflicting','invalid','not_assessed')
        NOT NULL DEFAULT 'not_assessed',
    evidence_json JSON NULL,
    owner_override_active BOOLEAN NOT NULL DEFAULT FALSE,
    owner_value JSON NULL,
    edited_by BIGINT UNSIGNED NULL,
    edited_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (mapping_id, field_id),
    CONSTRAINT fk_mv_mapping_version FOREIGN KEY (mapping_id, position_version_id)
        REFERENCES candidate_mappings(id, position_version_id) ON DELETE CASCADE,
    CONSTRAINT fk_mv_field_version FOREIGN KEY (field_id, position_version_id)
        REFERENCES position_fields(id, position_version_id),
    CONSTRAINT fk_mv_editor FOREIGN KEY (edited_by) REFERENCES app_users(id),
    CONSTRAINT chk_mv_override CHECK (owner_override_active IN (0,1))
) ENGINE=InnoDB;

-- Criterion-by-criterion source evidence, not a black-box hire/reject score.
CREATE TABLE IF NOT EXISTS mapping_criterion_evidence (
    mapping_id BIGINT UNSIGNED NOT NULL,
    position_version_id BIGINT UNSIGNED NOT NULL,
    criterion_id BIGINT UNSIGNED NOT NULL,
    ai_evidence_status ENUM('documented','partially_documented','not_mentioned','unclear','conflicting','not_assessed')
        NOT NULL DEFAULT 'not_assessed',
    evidence_json JSON NULL,
    owner_evidence_status ENUM('documented','partially_documented','not_mentioned','unclear','conflicting','not_assessed')
        NULL,
    owner_note TEXT NULL,
    reviewed_by BIGINT UNSIGNED NULL,
    reviewed_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (mapping_id, criterion_id),
    CONSTRAINT fk_mce_mapping_version FOREIGN KEY (mapping_id, position_version_id)
        REFERENCES candidate_mappings(id, position_version_id) ON DELETE CASCADE,
    CONSTRAINT fk_mce_criterion_version FOREIGN KEY (criterion_id, position_version_id)
        REFERENCES position_criteria(id, position_version_id),
    CONSTRAINT fk_mce_reviewer FOREIGN KEY (reviewed_by) REFERENCES app_users(id)
) ENGINE=InnoDB;

-- 10. Excel exports and audit events
CREATE TABLE IF NOT EXISTS exports (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    batch_id BIGINT UNSIGNED NOT NULL,
    position_version_id BIGINT UNSIGNED NULL,
    requested_by BIGINT UNSIGNED NOT NULL,
    export_scope ENUM('single_position','all_positions') NOT NULL,
    review_filter ENUM('reviewed_only','all_with_status') NOT NULL DEFAULT 'reviewed_only',
    export_status ENUM('queued','processing','completed','failed','expired') NOT NULL DEFAULT 'queued',
    file_storage_key VARCHAR(512) CHARACTER SET ascii COLLATE ascii_bin NULL,
    file_name VARCHAR(255) NULL,
    total_rows INT UNSIGNED NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    completed_at DATETIME(6) NULL,
    expires_at DATETIME(6) NULL,
    KEY idx_export_batch (batch_id, created_at),
    CONSTRAINT fk_export_batch FOREIGN KEY (batch_id) REFERENCES batches(id),
    CONSTRAINT fk_export_batch_position FOREIGN KEY (batch_id, position_version_id)
        REFERENCES batch_positions(batch_id, position_version_id),
    CONSTRAINT fk_export_requester FOREIGN KEY (requested_by) REFERENCES app_users(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    actor_user_id BIGINT UNSIGNED NULL,
    action_type VARCHAR(100) NOT NULL,
    entity_type VARCHAR(80) NOT NULL,
    entity_id BIGINT UNSIGNED NULL,
    safe_metadata JSON NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY idx_audit_entity (entity_type, entity_id, created_at),
    KEY idx_audit_actor (actor_user_id, created_at),
    CONSTRAINT fk_audit_actor FOREIGN KEY (actor_user_id) REFERENCES app_users(id)
) ENGINE=InnoDB;

-- 11. Query views for React dashboard and Excel export
-- Security INVOKER: the application still requires authorized access and
-- permission checks. No publicly accessible views or credentials.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_batch_progress AS
SELECT b.id AS batch_id, b.batch_ref, b.batch_name, b.batch_status,
       b.created_at, b.started_at, b.finished_at,
       COALESCE(d.total_documents,0) AS total_documents,
       COALESCE(j.total_jobs,0) AS total_jobs,
       COALESCE(j.queued_jobs,0) AS queued_jobs,
       COALESCE(j.processing_jobs,0) AS processing_jobs,
       COALESCE(j.waiting_jobs,0) AS waiting_jobs,
       COALESCE(j.completed_jobs,0) AS completed_jobs,
       COALESCE(j.failed_jobs,0) AS failed_jobs,
       COALESCE(j.cancelled_jobs,0) AS cancelled_jobs,
       CASE WHEN COALESCE(d.total_documents,0)=0 THEN 0
            ELSE ROUND(100.0*(COALESCE(j.completed_jobs,0)+COALESCE(j.failed_jobs,0)
                         +COALESCE(j.cancelled_jobs,0))/d.total_documents,2) END AS terminal_progress_percent
FROM batches b
LEFT JOIN (
    SELECT batch_id, COUNT(*) AS total_documents FROM batch_documents GROUP BY batch_id
) d ON d.batch_id=b.id
LEFT JOIN (
    SELECT batch_id, COUNT(*) AS total_jobs,
           SUM(job_status='queued') AS queued_jobs,
           SUM(job_status='processing') AS processing_jobs,
           SUM(job_status IN ('retry_wait','quota_wait')) AS waiting_jobs,
           SUM(job_status='completed') AS completed_jobs,
           SUM(job_status='failed') AS failed_jobs,
           SUM(job_status='cancelled') AS cancelled_jobs
    FROM cv_jobs GROUP BY batch_id
) j ON j.batch_id=b.id;

-- Executive summary includes all source documents, even before mappings exist.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_batch_document_review AS
SELECT bd.batch_id, bd.document_id, bd.upload_filename, cd.candidate_id,
       cd.document_status, j.id AS job_id, j.job_status, j.stage,
       j.last_error_code, j.last_error_summary,
       COALESCE(m.mapping_count,0) AS mapping_count,
       COALESCE(m.suggested_count,0) AS suggested_count,
       COALESCE(m.pending_count,0) AS pending_review_count
FROM batch_documents bd
JOIN cv_documents cd ON cd.id=bd.document_id
LEFT JOIN cv_jobs j ON j.batch_id=bd.batch_id AND j.document_id=bd.document_id
LEFT JOIN (
    SELECT batch_id, document_id, COUNT(*) AS mapping_count,
           SUM(ai_suggestion='suggested') AS suggested_count,
           SUM(review_status='pending') AS pending_count
    FROM candidate_mappings GROUP BY batch_id, document_id
) m ON m.batch_id=bd.batch_id AND m.document_id=bd.document_id;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_position_mapping_results AS
SELECT m.id AS mapping_id, m.batch_id, m.document_id, d.candidate_id,
       pv.position_id, m.position_version_id, pv.position_name_snapshot AS position_name,
       d.original_filename, m.ai_suggestion, m.ai_summary,
       m.review_status, m.reviewed_by, m.reviewed_at, m.row_version,
       m.created_at, m.updated_at
FROM candidate_mappings m
JOIN position_versions pv ON pv.id=m.position_version_id
JOIN cv_documents d ON d.id=m.document_id;

-- Long-form result view: FastAPI pivots fields into user-configured table
-- columns (sorted by display_order) and uses the same shape for Excel.
-- Cross join to version fields ensures missing/unprocessed fields appear.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_position_field_values AS
SELECT m.id AS mapping_id, m.batch_id, m.document_id, m.position_version_id,
       m.review_status, f.id AS field_id, f.field_key, f.field_label,
       f.data_type, f.display_order, f.is_contact_or_private,
       CASE WHEN mv.owner_override_active=1 THEN mv.owner_value ELSE mv.ai_value END AS effective_value,
       COALESCE(mv.extraction_status,'not_assessed') AS extraction_status,
       COALESCE(mv.owner_override_active,0) AS owner_override_active,
       mv.evidence_json
FROM candidate_mappings m
JOIN position_fields f ON f.position_version_id=m.position_version_id
LEFT JOIN mapping_values mv ON mv.mapping_id=m.id AND mv.field_id=f.id;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_position_criterion_evidence AS
SELECT m.id AS mapping_id, m.batch_id, m.document_id, m.position_version_id,
       c.id AS criterion_id, c.criterion_key, c.criterion_label,
       c.requirement_text, c.is_essential, c.display_order,
       COALESCE(e.owner_evidence_status,e.ai_evidence_status,'not_assessed') AS effective_evidence_status,
       e.evidence_json, e.owner_note
FROM candidate_mappings m
JOIN position_criteria c ON c.position_version_id=m.position_version_id
LEFT JOIN mapping_criterion_evidence e ON e.mapping_id=m.id AND e.criterion_id=c.id;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW v_api_project_model_usage AS
SELECT l.project_id, p.project_label, p.service_tier, l.model_name,
       l.requests_per_minute, l.input_tokens_per_minute, l.requests_per_day,
       l.daily_input_token_limit, l.max_concurrency, l.quota_reset_timezone,
       l.next_allowed_at, p.cooldown_until AS project_cooldown_until,
       SUM(CASE WHEN a.attempt_status IN ('reserved','running')
                 AND a.expires_at > UTC_TIMESTAMP(6) THEN 1 ELSE 0 END) AS in_flight,
       SUM(CASE WHEN a.reserved_at >= UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE
                 THEN 1 ELSE 0 END) AS reserved_requests_last_minute,
       SUM(CASE WHEN a.reserved_at >= UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE
                 THEN COALESCE(a.actual_input_tokens,a.reserved_input_tokens) ELSE 0 END)
            AS reserved_input_tokens_last_minute
FROM ai_project_model_limits l
JOIN ai_api_projects p ON p.id=l.project_id
LEFT JOIN ai_api_attempts a ON a.project_id=l.project_id AND a.model_name=l.model_name
    AND (a.reserved_at >= UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE
         OR (a.attempt_status IN ('reserved','running') AND a.expires_at > UTC_TIMESTAMP(6)))
GROUP BY l.project_id,p.project_label,p.service_tier,l.model_name,
         l.requests_per_minute,l.input_tokens_per_minute,l.requests_per_day,
         l.daily_input_token_limit,l.max_concurrency,l.quota_reset_timezone,
         l.next_allowed_at,p.cooldown_until;

-- 12. Initial module configuration; existing settings are not overwritten.
-- Actual provider quotas and timeouts are verified/configured in backend.
INSERT IGNORE INTO module_settings (setting_key, setting_value, description) VALUES
    ('max_files_per_batch', JSON_EXTRACT('500','$'), 'Maximum uploads per batch; configurable.'),
    ('max_file_size_mb', JSON_EXTRACT('20','$'), 'Maximum individual file size; configurable.'),
    ('worker_concurrency', JSON_EXTRACT('1','$'), 'Default: process one CV at a time.'),
    ('max_job_attempts', JSON_EXTRACT('5','$'), 'Bounded retries per CV job.'),
    ('api_request_timeout_seconds', JSON_EXTRACT('90','$'), 'Initial configurable request timeout.'),
    ('retry_initial_delay_seconds', JSON_EXTRACT('5','$'), 'Initial exponential backoff delay.'),
    ('retry_max_delay_seconds', JSON_EXTRACT('300','$'), 'Maximum ordinary transient backoff; provider longer waits take precedence.'),
    ('worker_lease_seconds', JSON_EXTRACT('180','$'), 'Worker lease; renew via heartbeat during long jobs.'),
    ('allow_real_cv_free_api', JSON_EXTRACT('false','$'), 'Must remain false: free tier only for non-confidential synthetic/anonymized test CVs.');

INSERT IGNORE INTO schema_migrations (version_number, description)
VALUES ('1.0.0','Initial CV mapping module database schema');

-- 13. FastAPI integration notes (comments only; do not execute as examples).
--
-- Batch creation:
--   1. Validate selected published position versions and document IDs.
--   2. In one transaction insert batch, batch_positions, batch_documents,
--      and one cv_jobs row for every accepted document. Set batch queued.
--
-- Worker dispatch (example; use parameterized SQL in Python):
--   START TRANSACTION;
--   SELECT j.id FROM cv_jobs j JOIN batches b ON b.id = j.batch_id
--     WHERE j.job_status IN ('queued','retry_wait','quota_wait')
--       AND j.next_attempt_at <= UTC_TIMESTAMP(6)
--       AND j.attempt_count < j.max_attempts
--       AND b.batch_status IN ('queued','processing')
--     ORDER BY j.priority DESC, j.next_attempt_at, j.id
--     LIMIT 1 FOR UPDATE SKIP LOCKED;
--   UPDATE cv_jobs SET job_status='processing', lease_token=?,
--       lease_worker_id=?, lease_expires_at=?, started_at=COALESCE(started_at,UTC_TIMESTAMP(6))
--     WHERE id=?;
--   COMMIT;
--   Increment attempt_count atomically only when starting work. Do not consume
--   an attempt for ordinary quota waiting. Renew the lease and recover expired
--   jobs safely. Use the lease token to fence final result commits. Write
--   mappings, values, criterion evidence and completion in one transaction.
--
-- AI scheduler:
--   Lock ai_api_projects and ai_project_model_limits in consistent order;
--   check project quotas (including provider daily reset), reservations and
--   credential health. Prefer eligible low-latency healthy credentials, then
--   longest idle. Reserve before sending. Timeout/5xx: backoff, requeue and
--   retry only on eligible credentials. 429: honor the affected project quota;
--   never rotate keys to circumvent rate limits. Invalid keys: disable/alert.
--   When all unavailable, persist waiting state and next legal retry time.
--
-- Output:
--   Query v_position_mapping_results for position rows and
--   v_position_field_values ordered by display_order for dynamic columns.
--   Query candidate_contacts locally when populating name/phone/email.
--   One sheet per selected position; prevent Excel formula injection.
--   Keep unassessed/unmatched CVs visible via v_batch_document_review.
--   Review and approval of recruitment mappings are always human controlled.
--
-- Security / deployment:
--   Create a limited-privilege app database user separately (not root).
--   No default credential is inserted here. Use an external auth system or
--   securely hash the first owner password in the backend.
--   Set TLS, backups, encrypted storage, access control and retention rules.
--   Implement input validation, publishing immutability, PII safeguards,
--   job transactions, retry logic and user creation in FastAPI/worker.
--   SQL tables persist state; they do not call AI APIs by themselves.
--   For deletion, apply an authorized retention/purge workflow in FK order
--   and remove private CV/export files; archive by default to protect history.

-- 14. Setup verification: output the database and expected schema version.
SELECT DATABASE() AS database_name, '1.0.0' AS schema_version,
       (SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema=DATABASE() AND table_type='BASE TABLE') AS base_table_count,
       (SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema=DATABASE() AND table_type='VIEW') AS view_count;

SHOW FULL TABLES;
