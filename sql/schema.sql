-- CineBase schema: 9 tables.
-- This file creates tables with PRIMARY KEY, UNIQUE and CHECK constraints only.
-- Foreign keys are added after the bulk load (sql/constraints.sql) so that
-- LOAD DATA does not pay for per-row FK lookups. The loader validates
-- referential integrity before adding them.
--
-- All tables: InnoDB, utf8mb4 (titles and names include non-Latin text).

DROP TABLE IF EXISTS movie_crew, movie_cast, person, tag, rating, app_user,
                     movie_genre, genre, movie;

CREATE TABLE movie (
    movie_id          INT           NOT NULL,           -- MovieLens movieId
    title             VARCHAR(255)  NOT NULL,           -- title without the "(year)" suffix
    release_year      SMALLINT      NULL,
    imdb_id           VARCHAR(12)   NULL,               -- e.g. tt0133093
    tmdb_id           INT           NULL,
    runtime_min       SMALLINT      NULL,
    budget_usd        BIGINT        NULL,               -- NULL when unknown (TMDB reports 0)
    revenue_usd       BIGINT        NULL,               -- NULL when unknown (TMDB reports 0)
    original_language VARCHAR(8)    NULL,
    tmdb_vote_avg     DECIMAL(3,1)  NULL,
    tmdb_vote_count   INT           NULL,
    tmdb_popularity   DECIMAL(10,3) NULL,
    poster_path       VARCHAR(64)   NULL,               -- for the Streamlit UI
    overview          TEXT          NULL,               -- for the Streamlit UI
    PRIMARY KEY (movie_id),
    CONSTRAINT chk_movie_budget  CHECK (budget_usd  IS NULL OR budget_usd  > 0),
    CONSTRAINT chk_movie_revenue CHECK (revenue_usd IS NULL OR revenue_usd > 0),
    CONSTRAINT chk_movie_vote    CHECK (tmdb_vote_avg IS NULL OR tmdb_vote_avg BETWEEN 0 AND 10)
) ENGINE=InnoDB;

CREATE TABLE genre (
    genre_id TINYINT UNSIGNED NOT NULL,
    name     VARCHAR(40)      NOT NULL,
    PRIMARY KEY (genre_id),
    UNIQUE KEY uq_genre_name (name)
) ENGINE=InnoDB;

CREATE TABLE movie_genre (
    movie_id INT              NOT NULL,
    genre_id TINYINT UNSIGNED NOT NULL,
    PRIMARY KEY (movie_id, genre_id)
) ENGINE=InnoDB;

CREATE TABLE app_user (
    user_id INT NOT NULL,                               -- MovieLens userId
    PRIMARY KEY (user_id)
) ENGINE=InnoDB;

CREATE TABLE rating (
    user_id  INT          NOT NULL,
    movie_id INT          NOT NULL,
    rating   DECIMAL(2,1) NOT NULL,
    rated_at DATETIME     NOT NULL,                     -- UTC
    PRIMARY KEY (user_id, movie_id),
    CONSTRAINT chk_rating_value CHECK (rating BETWEEN 0.5 AND 5.0)
) ENGINE=InnoDB;

CREATE TABLE tag (
    tag_id    BIGINT       NOT NULL AUTO_INCREMENT,
    user_id   INT          NOT NULL,
    movie_id  INT          NOT NULL,
    tag_text  VARCHAR(255) NOT NULL,
    tagged_at DATETIME     NOT NULL,                    -- UTC
    PRIMARY KEY (tag_id),
    UNIQUE KEY uq_tag_user_movie_text (user_id, movie_id, tag_text)
) ENGINE=InnoDB;

CREATE TABLE person (
    person_id INT          NOT NULL,                    -- TMDB person id
    name      VARCHAR(255) NOT NULL,
    gender    TINYINT      NULL,                        -- TMDB: 0 unknown, 1 female, 2 male, 3 non-binary
    known_for VARCHAR(40)  NULL,                        -- TMDB known_for_department
    PRIMARY KEY (person_id)
) ENGINE=InnoDB;

CREATE TABLE movie_cast (
    movie_id       INT          NOT NULL,
    cast_order     SMALLINT     NOT NULL,               -- billing order, 0 = top billed
    person_id      INT          NOT NULL,
    character_name VARCHAR(255) NULL,
    PRIMARY KEY (movie_id, cast_order)
) ENGINE=InnoDB;

CREATE TABLE movie_crew (
    movie_id   INT         NOT NULL,
    person_id  INT         NOT NULL,
    job        VARCHAR(60) NOT NULL,
    department VARCHAR(40) NOT NULL,
    PRIMARY KEY (movie_id, person_id, job)
) ENGINE=InnoDB;
