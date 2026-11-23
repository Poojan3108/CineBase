-- Q1: highest-rated movies in a genre, counting only movies with at least N ratings.
-- Operations: 4-table join, GROUP BY, HAVING, ORDER BY, LIMIT
SELECT m.movie_id,
       m.title,
       m.release_year,
       ROUND(AVG(r.rating), 3) AS avg_rating,
       COUNT(*)                AS n_ratings
FROM genre g
JOIN movie_genre mg ON mg.genre_id = g.genre_id
JOIN rating r       ON r.movie_id  = mg.movie_id
JOIN movie m        ON m.movie_id  = mg.movie_id
WHERE g.name = %(genre)s
GROUP BY m.movie_id, m.title, m.release_year
HAVING COUNT(*) >= %(min_ratings)s
ORDER BY avg_rating DESC, n_ratings DESC
LIMIT %(limit)s
