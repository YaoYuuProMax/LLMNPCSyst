CREATE TABLE IF NOT EXISTS npc_behavior (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    request_id VARCHAR(64) NOT NULL,
    request_json JSON NOT NULL,
    decision_json JSON NOT NULL,
    feedback TEXT NULL,
    recorded_at DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (player_id, character_id, request_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
