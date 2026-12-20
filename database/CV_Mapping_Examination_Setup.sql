-- TalentMap: additive examination module. Run against the existing CV database.
-- Safe to run again. No existing records are dropped, altered or overwritten.
USE cv_mapping_db;
CREATE TABLE IF NOT EXISTS recruitment_exams (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    position_id BIGINT UNSIGNED NOT NULL,
    title VARCHAR(200) NOT NULL,
    instructions TEXT NOT NULL,
    public_token CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    duration_minutes SMALLINT UNSIGNED NOT NULL,
    opens_at DATETIME(6) NOT NULL,
    closes_at DATETIME(6) NOT NULL,
    exam_status ENUM('draft','published','closed') NOT NULL DEFAULT 'draft',
    require_proctoring BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT UNSIGNED NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_recruit_exam_position FOREIGN KEY(position_id) REFERENCES positions(id),
    CONSTRAINT fk_recruit_exam_owner FOREIGN KEY(created_by) REFERENCES app_users(id),
    CHECK (duration_minutes >= 1 AND duration_minutes <= 480),
    CHECK (closes_at > opens_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS recruitment_exam_questions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    exam_id BIGINT UNSIGNED NOT NULL,
    display_order INT UNSIGNED NOT NULL,
    question_type ENUM('yes_no','single','multiple','dropdown','short','descriptive','scale','number','date','time','single_grid','multiple_grid') NOT NULL,
    question_text TEXT NOT NULL,
    image_data MEDIUMTEXT NULL,
    options_json JSON NULL,
    rows_json JSON NULL,
    correct_json JSON NULL,
    marks DECIMAL(8,2) NOT NULL,
    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE KEY uq_recruit_question_order(exam_id,display_order),
    UNIQUE KEY uq_recruit_question_exam(id,exam_id),
    CONSTRAINT fk_recruit_question_exam FOREIGN KEY(exam_id) REFERENCES recruitment_exams(id) ON DELETE CASCADE,
    CHECK(marks >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS recruitment_exam_invitees (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    exam_id BIGINT UNSIGNED NOT NULL,
    candidate_id BIGINT UNSIGNED NOT NULL,
    email VARCHAR(254) NOT NULL,
    candidate_name VARCHAR(250) NULL,
    otp_digest CHAR(64) CHARACTER SET ascii NULL,
    otp_expires_at DATETIME(6) NULL,
    otp_sent_at DATETIME(6) NULL,
    otp_window_at DATETIME(6) NULL,
    otp_send_count SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    otp_fail_count SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    session_digest CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL UNIQUE,
    session_expires_at DATETIME(6) NULL,
    consent_at DATETIME(6) NULL,
    started_at DATETIME(6) NULL,
    deadline_at DATETIME(6) NULL,
    submitted_at DATETIME(6) NULL,
    attempt_status ENUM('invited','in_progress','submitted','timed_out','review_required','withdrawn') NOT NULL DEFAULT 'invited',
    technical_violations INT UNSIGNED NOT NULL DEFAULT 0,
    review_status ENUM('pending','cleared','disqualified') NOT NULL DEFAULT 'pending',
    review_note TEXT NULL,
    UNIQUE KEY uq_recruit_invitee_email(exam_id,email),
    UNIQUE KEY uq_recruit_invitee_exam(id,exam_id),
    KEY idx_recruit_deadline(attempt_status,deadline_at),
    CONSTRAINT fk_recruit_invitee_exam FOREIGN KEY(exam_id) REFERENCES recruitment_exams(id) ON DELETE CASCADE,
    CONSTRAINT fk_recruit_invitee_candidate FOREIGN KEY(candidate_id) REFERENCES candidates(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS recruitment_exam_answers (
    invitee_id BIGINT UNSIGNED NOT NULL,
    exam_id BIGINT UNSIGNED NOT NULL,
    question_id BIGINT UNSIGNED NOT NULL,
    answer_json JSON NULL,
    awarded_marks DECIMAL(8,2) NULL,
    graded_by BIGINT UNSIGNED NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY(invitee_id,question_id),
    CONSTRAINT fk_recruit_answer_invitee FOREIGN KEY(invitee_id,exam_id) REFERENCES recruitment_exam_invitees(id,exam_id) ON DELETE CASCADE,
    CONSTRAINT fk_recruit_answer_question FOREIGN KEY(question_id,exam_id) REFERENCES recruitment_exam_questions(id,exam_id) ON DELETE CASCADE,
    CONSTRAINT fk_recruit_answer_grader FOREIGN KEY(graded_by) REFERENCES app_users(id),
    CHECK(awarded_marks IS NULL OR awarded_marks >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS recruitment_exam_events (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    invitee_id BIGINT UNSIGNED NOT NULL,
    event_ref CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    event_type ENUM('tab_hidden','fullscreen_exit','camera_interrupted','microphone_interrupted','navigation_attempt','face_absent','multiple_faces','gaze_away','tracking_unavailable','network_gap') NOT NULL,
    counted BOOLEAN NOT NULL DEFAULT FALSE,
    duration_ms INT UNSIGNED NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_recruit_event(invitee_id,event_ref),
    KEY idx_recruit_event_time(invitee_id,created_at),
    CONSTRAINT fk_recruit_event_invitee FOREIGN KEY(invitee_id) REFERENCES recruitment_exam_invitees(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Persistent, bounded OTP request limit per hashed source and exam.
CREATE TABLE IF NOT EXISTS recruitment_exam_otp_limits (
    exam_id BIGINT UNSIGNED NOT NULL,
    source_digest CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    window_at DATETIME(6) NOT NULL,
    request_count SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY(exam_id,source_digest),
    CONSTRAINT fk_recruit_otp_exam FOREIGN KEY(exam_id) REFERENCES recruitment_exams(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
