-- Q2: a user's most recent ratings.
-- Operations: selection on user_id, ORDER BY rated_at DESC, LIMIT
SELECT r.movie_id,
       m.title,
       r.rating,
       r.rated_at
FROM rating r
JOIN movie m ON m.movie_id = r.movie_id
WHERE r.user_id = %(user_id)s
ORDER BY r.rated_at DESC
LIMIT %(limit)s
