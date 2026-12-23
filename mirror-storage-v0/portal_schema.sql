CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(190) NOT NULL UNIQUE,
    password_salt VARBINARY(32) NOT NULL,
    password_hash VARBINARY(64) NOT NULL,
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS accounts (
    user_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    balance_um BIGINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT accounts_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS ledger (
    entry_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    amount_um BIGINT NOT NULL,
    reason VARCHAR(64) NOT NULL,
    reference_id VARCHAR(190) NOT NULL,
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY ledger_once (user_id, reason, reference_id),
    CONSTRAINT ledger_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id),
    INDEX ledger_user_time (user_id, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sessions (
    session_id CHAR(64) NOT NULL PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    expires_at TIMESTAMP(6) NOT NULL,
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT sessions_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id),
    INDEX sessions_expiry (expires_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS resources (
    resource_id VARCHAR(190) NOT NULL PRIMARY KEY,
    owner_user_id BIGINT UNSIGNED NULL,
    kind ENUM('disk', 'ram', 'vcpu', 'relay', 'service') NOT NULL,
    visibility ENUM('private', 'public') NOT NULL,
    billing_unit VARCHAR(32) NOT NULL,
    unit_size BIGINT NOT NULL DEFAULT 1,
    price_um_per_unit_second BIGINT NOT NULL DEFAULT 0,
    descriptor JSON NOT NULL,
    updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT resources_owner_fk FOREIGN KEY (owner_user_id)
        REFERENCES users(user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS billed_allocations (
    allocation_id VARCHAR(190) NOT NULL PRIMARY KEY,
    resource_id VARCHAR(190) NOT NULL,
    consumer_user_id BIGINT UNSIGNED NOT NULL,
    provider_user_id BIGINT UNSIGNED NULL,
    quantity_units BIGINT NOT NULL,
    rate_um_per_second BIGINT NOT NULL,
    state ENUM('active', 'released', 'credit_exhausted', 'failed') NOT NULL,
    started_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    last_billed_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    released_at TIMESTAMP(6) NULL,
    CONSTRAINT billed_resource_fk FOREIGN KEY (resource_id)
        REFERENCES resources(resource_id),
    CONSTRAINT billed_consumer_fk FOREIGN KEY (consumer_user_id)
        REFERENCES users(user_id),
    CONSTRAINT billed_provider_fk FOREIGN KEY (provider_user_id)
        REFERENCES users(user_id),
    INDEX billed_active (consumer_user_id, state)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS knowledge_nodes (
    node_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    owner_user_id BIGINT UNSIGNED NULL,
    base_node_id BIGINT UNSIGNED NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT knowledge_node_owner_fk FOREIGN KEY (owner_user_id)
        REFERENCES users(user_id),
    CONSTRAINT knowledge_node_base_fk FOREIGN KEY (base_node_id)
        REFERENCES knowledge_nodes(node_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS knowledge_edges (
    parent_node_id BIGINT UNSIGNED NOT NULL,
    reason VARCHAR(190) NOT NULL,
    child_node_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (parent_node_id, reason),
    CONSTRAINT knowledge_edge_parent_fk FOREIGN KEY (parent_node_id)
        REFERENCES knowledge_nodes(node_id),
    CONSTRAINT knowledge_edge_child_fk FOREIGN KEY (child_node_id)
        REFERENCES knowledge_nodes(node_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS knowledge_roots (
    root_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    owner_user_id BIGINT UNSIGNED NULL,
    node_id BIGINT UNSIGNED NOT NULL,
    UNIQUE KEY knowledge_user_root (owner_user_id),
    CONSTRAINT knowledge_root_owner_fk FOREIGN KEY (owner_user_id)
        REFERENCES users(user_id),
    CONSTRAINT knowledge_root_node_fk FOREIGN KEY (node_id)
        REFERENCES knowledge_nodes(node_id)
) ENGINE=InnoDB;
