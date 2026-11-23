-- Q10 (tuned rewrite): same result as q10_genre_by_decade.sql.
-- The original joins every rating to every genre of its movie (~74M joined rows on
-- the full data) and exceeds 10 minutes. Pre-aggregating per movie first leaves
-- ~84k rows to join with movie_genre; the weighted mean SUM(sum) / SUM(count)
-- equals AVG over the joined rows.
WITH per_movie AS (
    SELECT movie_id, SUM(rating) AS sum_rating, COUNT(*) AS n_ratings
    FROM rating
    GROUP BY movie_id
)
SELECT g.name                                            AS genre,
       FLOOR(m.release_year / 10) * 10                   AS decade,
       SUM(pm.n_ratings)                                 AS n_ratings,
       ROUND(SUM(pm.sum_rating) / SUM(pm.n_ratings), 3)  AS avg_rating
FROM per_movie pm
JOIN movie m        ON m.movie_id  = pm.movie_id
JOIN movie_genre mg ON mg.movie_id = pm.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE m.release_year IS NOT NULL
GROUP BY g.name, decade
ORDER BY g.name, decade
