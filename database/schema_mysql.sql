-- Web Scraper database schema (MySQL 8+)
-- Run this once:  mysql -u root -p < database/schema.sql

CREATE DATABASE IF NOT EXISTS scraper_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE scraper_db;

-- One row per scrape request (website + what to extract)
CREATE TABLE IF NOT EXISTS scrape_jobs (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    url           VARCHAR(2048) NOT NULL,
    fields        JSON          NOT NULL,          -- [{"name": "price", "selector": ".price"}]
    instructions  TEXT          NULL,              -- optional extra notes for AI mode
    method        VARCHAR(20)   NOT NULL DEFAULT 'auto',  -- selector | ai | builtin
    status        VARCHAR(20)   NOT NULL DEFAULT 'pending', -- pending | success | failed
    error         TEXT          NULL,
    item_count    INT           NOT NULL DEFAULT 0,
    created_at    DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_jobs_created (created_at)
) ENGINE=InnoDB;

-- One row per extracted record (e.g. one product)
CREATE TABLE IF NOT EXISTS scrape_results (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    job_id      INT      NOT NULL,
    row_index   INT      NOT NULL,
    data        JSON     NOT NULL,                 -- {"price": "₹499", "name": "..."}
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_results_job FOREIGN KEY (job_id)
        REFERENCES scrape_jobs(id) ON DELETE CASCADE,
    INDEX idx_results_job (job_id)
) ENGINE=InnoDB;

-- Google Sheets connected in the UI; a run can add its rows to one
CREATE TABLE IF NOT EXISTS google_sheets (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(100) NOT NULL,     -- the name shown in the UI
    spreadsheet_id  VARCHAR(100) NOT NULL,     -- from the sheet's link
    created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- Useful queries ------------------------------------------------------------
-- Latest jobs:
--   SELECT id, url, status, item_count, created_at FROM scrape_jobs ORDER BY id DESC LIMIT 20;
-- All results of a job:
--   SELECT row_index, data FROM scrape_results WHERE job_id = 1 ORDER BY row_index;
-- Read one field out of the JSON:
--   SELECT JSON_UNQUOTE(JSON_EXTRACT(data, '$.price')) AS price FROM scrape_results WHERE job_id = 1;
