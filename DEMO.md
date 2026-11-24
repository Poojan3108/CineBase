# CineBase demo script (~10 min)

Rubric order: data → queries → physical design → plans → interface → Q&A.

## Before class (15 min ahead)

1. **Plug in the charger.** Then set *Settings → System → Power & battery → Power mode* to **Best performance**. On battery the CPU is throttled about 3×.
2. Check that MySQL is up: `python setup\check_mysql.py`. Every line should say `[OK]`.
3. Start the app: `streamlit run app\streamlit_app.py`. In the sidebar, select **Full - 32M ratings**.
4. **Warm the slow pages** while still on Full. Results are cached for 12 h:
   - **Browse**: about 8 s.
   - **Leaderboards**: about 45 s cold on battery. All three tabs run.
   - **Trends**: turn on *Compute genre × decade table*. Tuned Q10 takes about 30 s.
5. Keep `results/FINDINGS.md` open in a second window as a backup.

## 1. Data and pipeline (~2 min) · *Working database and loaded data*

- **Sidebar:** point at the live counts: 87,585 movies · 200,948 users · ~32M ratings.
- **Two sources joined on `tmdbId`:**
  - MovieLens 32M: bulk ZIP of CSVs.
  - TMDB API: 20k most-rated movies with credits appended, throttled, retried, every response cached as JSON.
- **Pipeline** (README table):
  - `01` download
  - `02` TMDB fetch
  - `03` transform: year out of title, genre split, Unix time → DATETIME, budget 0 → NULL
  - `04` `LOAD DATA LOCAL INFILE`, then FKs
  - `05` tuned indexes
- **Load facts** (`results/load_full.json`):
  - 32M ratings loaded in 477 s; whole load 736 s.
  - Row counts match the source files exactly.
  - Only 2 tags were dropped: they differ from another tag only in accents, so they collide under a case- and accent-insensitive collation.
- **Schema:** 9 tables, PKs, FKs and 4 CHECK constraints (for example `rating BETWEEN 0.5 AND 5.0`).
  - `rating` has the composite PK `(user_id, movie_id)`.
  - InnoDB clusters the table by that key, so one user's ratings sit together on disk.

## 2. Queries in the app (~2 min) · *Meaningful SQL query demonstration*

1. **Browse** (Q1): top Sci-Fi movies with at least N ratings. Change the genre and the decade.
2. **Movie details**: search "Spirited Away", then show cast and crew (TMDB), the rating histogram, and "fans also loved" (Q7, a self-join on `rating`).
3. **User history** (Q2): user **175325**, the heaviest rater (33,332 ratings).
4. **Rate a movie (upsert):**
   - Set the user id to **999999**, a new user, and rate a movie. The upsert inserts the user and a new rating row.
   - Rate the same movie again with different stars. The row is **updated, not duplicated** (`INSERT … ON DUPLICATE KEY UPDATE` on the PK).
5. **Leaderboards**: directors (Q5), profitable actors (Q6), and the audience vs TMDB chart (Q8). These are cached, so they appear instantly.

## 3. Physical design (~3 min) · *Physical-design experiment*

Go to **Query lab** and scroll to *Physical-design experiments*. Every experiment starts from the baseline design (PKs + FKs only).

- **E2: one query, five index alternatives (Q3).**

  | Index | Median |
  |---|---|
  | none | 11.35 s |
  | `(rating)` | 11.61 s (not used) |
  | `(rated_at)` | 0.076 s |
  | `(rating, rated_at)` | 1.86 s |
  | **`(rated_at, rating)`** | **0.002 s** |

  - Column order matters: the best and the second-worst index hold the same two columns.
  - The first column should be the one that is both the range filter and the ORDER BY key. Then the scan is already in order, and `rating` is checked inside the index.
- **E3: selectivity sweep.**
  - A non-covering index needs one clustered lookup per matching row.
  - Past a few percent of the table, a full scan wins. The crossover is around the 2022 cutoff.
  - The optimizer switches plans at the right point.
  - Forcing the index at low selectivity is **20× slower** than scanning.
- **E12: covering index (Q8).**

  | Plan | Median |
  |---|---|
  | FK index `(movie_id)` | 169.7 s |
  | full scan | 22.9 s |
  | covering `(movie_id, rating)` | **10.5 s** |

  - Walking a non-covering index in random order is 7× *worse* than scanning.
  - The covering index answers the aggregate from the index alone.
- **Joins (E10):** index nested loop 2.9 s vs hash join 200 s (68×). Hash join only pays off when no selective index exists.
- **Final tuned design:** two indexes, `(movie_id, rating)` and `(rated_at, rating)`. Point out what was *rejected* and why:
  - `(user_id, rated_at)` (E1): the PK already clusters each user's rows together, so there was no gain.
  - `tag_text` (E7): the app searches substrings, and a B-tree cannot serve `LIKE '%…%'`.

## 4. Query plans live (~2 min) · *Query plans and performance*

In **Query lab**, with Full selected:

1. Pick **Q3** and click **EXPLAIN**.
   - Expected: `type=range`, key `tx_rating_time_rating`, Extra `Backward index scan; Using index`.
   - Then click **EXPLAIN ANALYZE**: `Covering index range scan … (reverse)`, 157 index entries read for 50 output rows, about 1.5 ms.
2. Pick **Q2** and click **EXPLAIN ANALYZE**.
   - Expected: `Index lookup on r using PRIMARY`, then `Sort: r.rated_at DESC` over 33,332 rows in about 25 ms.
   - This is an explicit in-memory filesort. It is cheap, which is why `(user_id, rated_at)` was not adopted.
3. **Rewrites.** Pick **Q10**, switch *SQL version* to **Original**, keep the 60 s limit, and click **EXPLAIN ANALYZE**.
   - The limit stops it. The partial plan shows actual rows for the join and `never executed` for the aggregate: about 74M joined rows.
   - No index fixes that. The fix is a rewrite: pre-aggregate per movie, then join genres.
   - **Over 600 s → 31 s** with identical rows (verified row by row).
   - Q1: grouping on the integer key gives a streaming aggregate, **107 s → 6 s**.
4. **Sorting (E8)**, in the experiment dropdown.
   - Raising `sort_buffer_size` from 32 KB to 256 MB cuts `Sort_merge_passes` from 2,165 to 0, but the time only drops about 15%.
   - The bottleneck is reading about 10M rows, not the external merge sort.

## 5. Small vs full (30 s)

Switch the sidebar to **Small**. Everything is fast there, and the plan *shapes* are the same. Physical design only matters at scale: the same choice separates 0.002 s from 11 s on 32M rows.

NoSQL: optional for a one-student project, as stated in the proposal. The time went into the MySQL analysis.

## Likely questions

| Question | Answer |
|---|---|
| Why not index everything? | Each index is about 0.5–0.8 GB and about 3 min to build on full, and slows every rating upsert. `(user_id, rated_at)` and `tag_text` showed no benefit for this workload. |
| Why did `INDEX(rating)` not get used? | `rating >= 4.5` matches 24% of rows (7.6M). The optimizer correctly prefers a scan over millions of clustered lookups. |
| How were times measured? | Median of 5 warm runs, or 3 / 1 runs for variants slower than 10 s / 60 s. Statements are capped at 600 s. Buffer pool 4 GiB. Raw data is in `results/experiments_full.csv`, plans in `results/plans/full/`. |
| Are the rewrites really equivalent? | Yes. Every row and the row order were compared on small with no LIMIT. One pitfall was found: `ROUND` must stay inside the derived table, or values are rounded twice. |
| Surprising InnoDB behavior? | Adding `(movie_id, rating)` made InnoDB silently drop its own FK index on `movie_id`. Dropping the new index then fails (error 1553) until another index can serve the FK. |
| Hash join vs nested loop? | MySQL 8 uses hash join only for equi-joins with no usable index. With a selective index, nested loop wins: 68× in E10. |
| Join order? | The optimizer drove the join from the small, filtered side every time. Forcing rating-first in E11 was 40× slower. |

## If something goes wrong

- A query in Query lab hits the time limit: say so, then open the saved plan in the experiment section below it.
- A page is slow: switch to **Small** for interaction, and use `results/FINDINGS.md` for the full numbers.
- MySQL is down: `net start MySQL80` from an Administrator prompt.
