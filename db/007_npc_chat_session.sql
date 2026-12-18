CREATE TABLE IF NOT EXISTS npc_chat_session (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    session_id VARCHAR(64) NOT NULL,
    scene_id VARCHAR(64) NOT NULL,
    start_revision BIGINT UNSIGNED NOT NULL,
    start_minute BIGINT UNSIGNED NOT NULL,
    end_revision BIGINT UNSIGNED,
    end_minute BIGINT UNSIGNED,
    summary_json MEDIUMTEXT,
    active_marker TINYINT GENERATED ALWAYS AS (IF(end_revision IS NULL, 1, NULL)) STORED,
    PRIMARY KEY (player_id, character_id, session_id),
    UNIQUE KEY uq_npc_active_session (player_id, character_id, active_marker),
    KEY ix_npc_session_order (player_id, character_id, start_revision)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
