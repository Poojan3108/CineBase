-- Q5 (tuned rewrite): same result as q05_top_directors.sql.
-- Pre-aggregate ratings per movie (one streaming pass over the covering index
-- tx_rating_movie_rating), then join the ~22k director rows to those per-movie
-- totals instead of to 32M individual ratings. The average is the exact weighted
-- mean SUM(sum) / SUM(count), identical to AVG over the joined rows.
-- Full data: 197 s -> 31 s.
WITH per_movie AS (
    SELECT movie_id, SUM(rating) AS sum_rating, COUNT(*) AS n_ratings
    FROM rating
    GROUP BY movie_id
)
SELECT p.person_id,
       p.name,
       COUNT(DISTINCT cr.movie_id)                      AS n_films,
       SUM(pm.n_ratings)                                AS n_ratings,
       ROUND(SUM(pm.sum_rating) / SUM(pm.n_ratings), 3) AS avg_rating
FROM movie_crew cr
JOIN per_movie pm ON pm.movie_id = cr.movie_id
JOIN person p     ON p.person_id = cr.person_id
WHERE cr.job = 'Director'
GROUP BY p.person_id, p.name
HAVING n_films >= %(min_films)s
   AND n_ratings >= %(min_ratings)s
ORDER BY avg_rating DESC
LIMIT %(limit)s
