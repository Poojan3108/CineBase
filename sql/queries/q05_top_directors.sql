-- Q5: directors with at least K films who have the highest average audience rating.
-- Operations: join crew, person, movie and rating; large aggregation
SELECT p.person_id,
       p.name,
       COUNT(DISTINCT cr.movie_id) AS n_films,
       COUNT(*)                    AS n_ratings,
       ROUND(AVG(r.rating), 3)     AS avg_rating
FROM movie_crew cr
JOIN person p ON p.person_id = cr.person_id
JOIN movie m  ON m.movie_id  = cr.movie_id
JOIN rating r ON r.movie_id  = m.movie_id
WHERE cr.job = 'Director'
GROUP BY p.person_id, p.name
HAVING n_films >= %(min_films)s
   AND n_ratings >= %(min_ratings)s
ORDER BY avg_rating DESC
LIMIT %(limit)s
