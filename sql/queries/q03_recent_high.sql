-- Q3: very high ratings since a date, newest first.
-- Operations: two range predicates (rating, rated_at), ORDER BY, LIMIT
SELECT r.user_id,
       r.movie_id,
       r.rating,
       r.rated_at
FROM rating r
WHERE r.rating   >= %(min_rating)s
  AND r.rated_at >= %(since)s
ORDER BY r.rated_at DESC
LIMIT %(limit)s
