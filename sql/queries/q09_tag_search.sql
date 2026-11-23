-- Q9: movies carrying a tag that matches a pattern.
-- 'time travel%%'-style prefix patterns can use an index on tag_text;
-- '%%time travel%%' substring patterns cannot.
-- Operations: string predicate on tag_text, join to movie
SELECT m.movie_id,
       m.title,
       m.release_year,
       COUNT(*)                  AS n_tags,
       COUNT(DISTINCT t.user_id) AS n_users
FROM tag t
JOIN movie m ON m.movie_id = t.movie_id
WHERE t.tag_text LIKE %(pattern)s
GROUP BY m.movie_id, m.title, m.release_year
ORDER BY n_tags DESC, m.title
LIMIT %(limit)s
