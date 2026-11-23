-- Q4: number of ratings per month in a period.
-- Operations: range selection on rated_at, GROUP BY month
SELECT EXTRACT(YEAR_MONTH FROM r.rated_at) AS month,
       COUNT(*)                             AS n_ratings
FROM rating r
WHERE r.rated_at >= %(start)s
  AND r.rated_at <  %(end)s
GROUP BY month
ORDER BY month
