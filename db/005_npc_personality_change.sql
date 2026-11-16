CREATE TABLE IF NOT EXISTS npc_personality_change (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    revision BIGINT NOT NULL,
    request_id VARCHAR(64) NOT NULL,
    request_json JSON NOT NULL,
    result_json JSON NOT NULL,
    PRIMARY KEY (player_id, character_id, revision),
    UNIQUE KEY request_identity (player_id, character_id, request_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
