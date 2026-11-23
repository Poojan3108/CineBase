-- Q10: average rating of each genre by release decade.
-- Operations: join, GROUP BY on two attributes
SELECT g.name                         AS genre,
       FLOOR(m.release_year / 10) * 10 AS decade,
       COUNT(*)                       AS n_ratings,
       ROUND(AVG(r.rating), 3)        AS avg_rating
FROM rating r
JOIN movie m        ON m.movie_id  = r.movie_id
JOIN movie_genre mg ON mg.movie_id = r.movie_id
JOIN genre g        ON g.genre_id  = mg.genre_id
WHERE m.release_year IS NOT NULL
GROUP BY g.name, decade
ORDER BY g.name, decade
