# CineBase: experiment findings

MySQL 8.0.43, InnoDB, buffer pool 4 GiB, Windows 11 laptop.

The data comes in two sizes:
- **small:** `cinebase_small`, 100,836 ratings.
- **full:** `cinebase_full`, 32,000,204 ratings (1.1 GB data).

Measurement method:
- Medians of 5 timed runs after a warm-up. Slow variants get 3 runs (warm-up over 10 s) or 1 run (over 60 s).
- Each statement is capped at 600 s (`max_execution_time`).
- Raw data:
  - `experiments_<size>.csv`: one row per variant, with plan keys and handler/sort counters.
  - `plans/<size>/<E>_<n>.txt`: EXPLAIN, EXPLAIN FORMAT=TREE and EXPLAIN ANALYZE for each variant.

The baseline physical design is the PKs, the UNIQUE keys and the FK indexes. The experiments always start from it; the runner refuses to start while tuned `tx_*` indexes exist.

## 1. Indexing

### E2: Q3, two range predicates plus ORDER BY (full)

| Index | Median | Plan |
|---|---|---|
| none | 11.35 s | full scan + filesort |
| (rating) | 11.61 s | **not used**: `rating >= 4.5` matches too much |
| (rated_at) | 0.076 s | range scan, rows already in order |
| (rating, rated_at) | 1.86 s | range on `rating`, then filesort |
| **(rated_at, rating)** | **0.002 s** | range on `rated_at`; `rating` checked inside the index |

Column order matters. Put first the column that is both the selective range and the ORDER BY key. The best index is about **5,400× faster** than no index. On small, every variant takes under 0.06 s.

### E3: selectivity sweep, `COUNT(*) WHERE rating >= 4.5 AND rated_at >= d` (full)

| since | optimizer's choice | FORCE INDEX(rated_at) | full scan |
|---|---|---|---|
| 2023-06-01 | 2.06 s (index) | 2.27 s | 12.86 s |
| 2022-01-01 | 9.68 s (index) | 11.16 s | 9.72 s |
| 2020-01-01 | 9.75 s (scan) | 25.56 s | 9.81 s |
| 2015-01-01 | 10.02 s (scan) | 77.67 s | 9.91 s |
| 2005-01-01 | 9.95 s (scan) | 115.77 s | 10.64 s |
| 1995-01-01 | 9.77 s (scan) | 200.99 s | 12.67 s |

- A non-covering secondary index costs one clustered-index lookup per matching entry. Past a few percent of the table, that loses to a sequential scan.
- The crossover is around 2022.
- The optimizer switches at the right point and is never more than about 1% off the better plan.
- Forcing the index at low selectivity is **20× slower** than scanning.

### E4: Q4 monthly counts (full)

| Variant | Median |
|---|---|
| no index, 1 month | 25.10 s |
| no index, 10 years | 30.12 s |
| INDEX(rated_at), 1 month | **0.19 s** |
| INDEX(rated_at), 10 years | 5.60 s |
| INDEX(rated_at), 10 years, FORCE | 6.29 s |

Unlike E3, the index still wins over a 10-year range. Q4 only reads `rated_at`, so the index is **covering**: no clustered lookups, just a smaller structure to scan.

### E1: Q2 user history, PK + filesort vs (user_id, rated_at)

- Full: 0.040 s with the PK vs 0.073 s with the index. Small: 0.002 s vs 0.001 s.
- **No benefit.** The clustered PK `(user_id, movie_id)` already stores one user's ratings together. Even the heaviest user (175325, 33,332 ratings) is sorted in memory in about 40 ms. For typical users (27–33 ratings), both plans take about 2 ms.
- Decision: the index was **left out of the tuned design**. It would cost about 160 s to build, about 0.8 GB, and extra work on every rating upsert.

### E5 / E6 / E12: covering index (movie_id, rating) for per-movie aggregation

| Exp | Query | FK index (movie_id) | FK index ignored (scan) | covering (movie_id, rating) |
|---|---|---|---|---|
| E5 | Q1 genre top list | 61.4 s | – | **33.5 s** |
| E6 | Q5 directors | 265.5 s | – | **70.6 s** |
| E12 | Q8 all movies | 169.7 s | 22.9 s | **10.5 s** |

E12 is the clearest lesson. Walking the non-covering FK index over the whole table (32M clustered lookups in random order) is **7× slower than just scanning**. The covering index is 16× faster than the FK-index plan, because the aggregate reads only the index.

### E7: Q9 tag search with LIKE (full)

| Variant | Median |
|---|---|
| no index, `'time travel%'` | 0.86 s |
| no index, `'%time travel%'` | 1.04 s |
| INDEX(tag_text), prefix | **0.062 s** (range scan) |
| INDEX(tag_text), substring | 1.01 s (index **not usable**) |

A B-tree on `tag_text` helps only a prefix pattern. The app searches substrings, so the index was not adopted.

## 2. Sorting

### E8: large ORDER BY with OFFSET 1,000,000 (full)

| sort_buffer_size | Median | Sort_merge_passes |
|---|---|---|
| 32 KB | 20.55 s | 2,165 |
| 256 KB (default) | 17.84 s | 273 |
| 8 MB | 17.02 s | 8 |
| 256 MB | 18.66 s | 0 |

- A bigger buffer cuts merge passes from 2,165 to 0, but the time moves only about 15%. Reading roughly 10M qualifying rows dominates, not the sort.
- 256 MB is slightly slower than 8 MB because of allocation. A large global sort buffer is not worth it.

## 3. Joins

| Exp | Comparison | Result (full) |
|---|---|---|
| E9 | Q1: index nested loop vs hash join (FK index ignored) | 59.8 s vs 129.6 s. Nested loop is 2.2× faster |
| E10 | Q7 self-join: nested loop on the PK prefix vs hash join | 2.94 s vs 200.2 s. Nested loop is **68× faster** |
| E11 | Q1 join order, Film-Noir (small genre): optimizer order vs forced rating-first | 1.97 s vs 78.7 s (**40×**) |
| E11 | Drama (large genre): optimizer order vs forced rating-first | 166 s vs **> 600 s** (timed out) |
| E13 | Q10 genre × decade: nested loop / covering index / hash join | **all > 600 s** |

- The optimizer drove the join from the small, filtered side in every case.
- Hash join only pays off when no selective index exists for the inner table.
- E13 shows the limit of physical design. Q10 joins every rating with every genre of its movie, about 74M joined rows. No index fixes that; the query needs rewriting (section 4).

## 4. Query rewrites (found after the experiments)

Each rewrite returns **identical rows**, verified on small: every row and the row order match, including with no LIMIT.

- **Q1, aggregate on the integer key.** The original groups by `(movie_id, title, release_year)`. EXPLAIN ANALYZE shows the join finishes in 3 s, then 37–96 s go into "Aggregate using temporary table": 5.7M rows hashed on a utf8mb4 title. Grouping by `mg.movie_id` alone allows a streaming "Group aggregate", because `fk_mg_genre (genre_id, movie_id)` already delivers rows in movie_id order. Titles are then joined only for the output rows. **107 s → 6.2 s.**
  - Pitfall found: `ROUND` must stay inside the derived table. Rounding after materialisation rounds twice (3.89449… → 3.89450 → 3.895).
- **Q5 and Q10, pre-aggregate per movie.** Aggregate `SUM(rating), COUNT(*)` per movie in one streaming pass over the covering index (about 84k rows), then join crew or genres to those totals. `SUM(sum) / SUM(count)` is exactly the AVG over the joined rows. **Q5: 197 s → 31 s. Q10: > 600 s → 31 s.**

The original formulations stay in `sql/queries/q*.sql` and are what the experiments measure. The rewrites are in `*_tuned.sql` and the app uses them. In Query Lab, the "SQL version" toggle switches between the two.

## 5. Tuned physical design (`pipeline/05_apply_tuned_indexes.py`)

| Index | Build (full) | Serves |
|---|---|---|
| `tx_rating_movie_rating (movie_id, rating)` | 180 s | Q1, Q5, Q8, Q10 (E5, E6, E12). Also serves the `movie_id` FK, so `fk_rating_movie` is dropped as redundant |
| `tx_rating_time_rating (rated_at, rating)` | 182 s | Q3, Q4 (E2, E4) |

InnoDB behavior worth reporting: when an index such as `(movie_id, rating)` can serve a foreign key, InnoDB **silently drops the implicit FK index** that it created itself. After that, it refuses to drop the new index (error 1553) until another index can serve the FK. The runner's `restore_baseline()` handles this by recreating the FK index first.

## 6. Workload, baseline vs tuned (full)

| Query | Baseline | Tuned (indexes + rewrites) |
|---|---|---|
| Q1 | 157.8 s | 6.4 s ¹ |
| Q2 | 0.036 s | 0.08 s ¹ (same plan) |
| Q3 | 12.0 s | 0.012 s |
| Q4 | 10.5 s | 3.2 s ¹ |
| Q5 | 327.6 s | 30.8 s ¹ |
| Q6 | 0.20 s | 0.63 s ¹ (unchanged plan) |
| Q7 | 2.94 s (E10) | 9.1 s ¹ (unchanged plan) |
| Q8 | 188.6 s | 30.0 s ¹ |
| Q9 | 1.04 s | 3.2 s ¹ (unchanged plan) |
| Q10 | > 600 s | 31.8 s ¹ |

¹ Measured on battery power (Balanced plan, CPU throttled). Queries whose plan did not change (Q6, Q7, Q9) ran about 3× slower than on AC power, so the tuned numbers here are pessimistic. They should be re-measured on AC power with `python queries.py --size full`.

## 7. Small vs full

At 100k ratings, every query and every variant finishes in under 2 s, and most in milliseconds. The plan *shapes* are the same as on full. For example, E12 has the same order: FK 0.27 s > scan 0.15 s > covering 0.07 s. But the absolute differences are too small to matter. Physical-design choices only become decisive at 32M rows, where the same choices separate 0.002 s from 11 s (E2) and 3 s from 200 s (E10).
