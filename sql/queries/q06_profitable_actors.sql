-- Q6: actors who appear most often in films whose revenue exceeds M x budget.
-- Operations: join cast, person and movie; filter on a computed value; GROUP BY
-- min_budget excludes placeholder budgets on TMDB (e.g. budget = 1).
SELECT p.person_id,
       p.name,
       COUNT(*) AS n_hit_films,
       GROUP_CONCAT(m.title ORDER BY m.revenue_usd / m.budget_usd DESC SEPARATOR ' | ') AS films
FROM movie m
JOIN movie_cast c ON c.movie_id  = m.movie_id
JOIN person p     ON p.person_id = c.person_id
WHERE m.budget_usd >= %(min_budget)s
  AND m.revenue_usd > %(multiple)s * m.budget_usd
  AND c.cast_order < %(top_billed)s
GROUP BY p.person_id, p.name
ORDER BY n_hit_films DESC, p.name
LIMIT %(limit)s
