-- Foreign keys added after the bulk load (run by pipeline/04_load_mysql.py).
--
-- InnoDB requires an index whose leading column is the FK column. Where the
-- primary key already starts with that column (e.g. rating.user_id) no new
-- index is created; otherwise InnoDB creates one automatically, e.g. on
-- rating(movie_id). That automatic index is the baseline the Q1/Q5 covering
-- index experiment compares against.
--
-- Baseline physical design = primary keys + UNIQUE keys + these FK indexes.
-- Experiment indexes (sql/experiments/...) are added and removed on top of it.

ALTER TABLE movie_genre
    ADD CONSTRAINT fk_mg_movie FOREIGN KEY (movie_id) REFERENCES movie (movie_id),
    ADD CONSTRAINT fk_mg_genre FOREIGN KEY (genre_id) REFERENCES genre (genre_id);

ALTER TABLE rating
    ADD CONSTRAINT fk_rating_user  FOREIGN KEY (user_id)  REFERENCES app_user (user_id),
    ADD CONSTRAINT fk_rating_movie FOREIGN KEY (movie_id) REFERENCES movie (movie_id);

ALTER TABLE tag
    ADD CONSTRAINT fk_tag_user  FOREIGN KEY (user_id)  REFERENCES app_user (user_id),
    ADD CONSTRAINT fk_tag_movie FOREIGN KEY (movie_id) REFERENCES movie (movie_id);

ALTER TABLE movie_cast
    ADD CONSTRAINT fk_cast_movie  FOREIGN KEY (movie_id)  REFERENCES movie (movie_id),
    ADD CONSTRAINT fk_cast_person FOREIGN KEY (person_id) REFERENCES person (person_id);

ALTER TABLE movie_crew
    ADD CONSTRAINT fk_crew_movie  FOREIGN KEY (movie_id)  REFERENCES movie (movie_id),
    ADD CONSTRAINT fk_crew_person FOREIGN KEY (person_id) REFERENCES person (person_id);
