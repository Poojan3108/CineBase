-- Q7: people who rated movie X >= T also rated which other movies >= T?
-- Operations: self-join on rating, aggregation, ORDER BY
SELECT m.movie_id,
       m.title,
       COUNT(*)                 AS n_fans,
       ROUND(AVG(r2.rating), 2) AS fans_avg_rating
FROM rating r1
JOIN rating r2 ON r2.user_id  = r1.user_id
              AND r2.movie_id <> r1.movie_id
JOIN movie m   ON m.movie_id  = r2.movie_id
WHERE r1.movie_id = %(movie_id)s
  AND r1.rating  >= %(min_rating)s
  AND r2.rating  >= %(min_rating)s
GROUP BY m.movie_id, m.title
ORDER BY n_fans DESC, fans_avg_rating DESC
LIMIT %(limit)s
