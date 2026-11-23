-- Q1 (tuned rewrite): same result as q01_top_in_genre.sql.
-- Aggregate on the integer key mg.movie_id only. movie_genre is read through
-- fk_mg_genre (genre_id, movie_id), so rows arrive already ordered by movie_id and
-- MySQL streams the aggregate ("Group aggregate") instead of building a temporary
-- table keyed on (movie_id, title, release_year). Titles are joined only for the
-- output rows. Full data: 107 s -> 6 s with tx_rating_movie_rating present.
SELECT m.movie_id,
       m.title,
       m.release_year,
       s.avg_rating,
       s.n_ratings
FROM (
    -- ROUND here, not outside: materialising AVG first and rounding later can
    -- round twice (3.89449.. -> 3.89450 -> 3.895) and differ from the original.
    SELECT mg.movie_id, ROUND(AVG(r.rating), 3) AS avg_rating, COUNT(*) AS n_ratings
    FROM genre g
    JOIN movie_genre mg ON mg.genre_id = g.genre_id
    JOIN rating r       ON r.movie_id  = mg.movie_id
    WHERE g.name = %(genre)s
    GROUP BY mg.movie_id
    HAVING COUNT(*) >= %(min_ratings)s
) s
JOIN movie m ON m.movie_id = s.movie_id
ORDER BY avg_rating DESC, n_ratings DESC
LIMIT %(limit)s
