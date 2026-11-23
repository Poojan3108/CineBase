-- Insert a new rating or update an existing one (PK = user_id, movie_id).
-- The row alias syntax replaces VALUES(), deprecated since MySQL 8.0.20.
INSERT INTO rating (user_id, movie_id, rating, rated_at)
VALUES (%(user_id)s, %(movie_id)s, %(rating)s, UTC_TIMESTAMP()) AS new
ON DUPLICATE KEY UPDATE rating = new.rating, rated_at = new.rated_at
