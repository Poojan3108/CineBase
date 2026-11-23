-- Q8: where MovieLens audiences and TMDB voters disagree most.
-- MovieLens 0.5-5 stars are doubled to TMDB's 0-10 scale.
-- Operations: aggregation joined with movie, computed difference, ORDER BY
WITH ml AS (
    SELECT movie_id, AVG(rating) AS avg_rating, COUNT(*) AS n_ratings
    FROM rating
    GROUP BY movie_id
    HAVING COUNT(*) >= %(min_ratings)s
)
SELECT m.movie_id,
       m.title,
       m.release_year,
       ROUND(ml.avg_rating * 2, 2)                    AS movielens_10,
       m.tmdb_vote_avg                                AS tmdb_10,
       ROUND(ml.avg_rating * 2 - m.tmdb_vote_avg, 2)  AS difference,
       ml.n_ratings,
       m.tmdb_vote_count
FROM ml
JOIN movie m ON m.movie_id = ml.movie_id
WHERE m.tmdb_vote_count >= %(min_votes)s
ORDER BY ABS(ml.avg_rating * 2 - m.tmdb_vote_avg) DESC
LIMIT %(limit)s
