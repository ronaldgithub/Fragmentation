# 06. Distance to the next page

[Course index](README.md) · Previous: [05. What it costs from disk](05-cost-from-disk.md) ·
Next: [07. Allocation order scans](07-allocation-order-scans.md)

Demo: **Part 3** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

Lesson 05 showed that page order didn't matter, but page *scattering* did. This lesson
measures scattering directly. After it you can:

- explain why "out of order" is a yes/no question and distance isn't;
- measure the distance from each leaf page to its next page;
- explain why 64 pages is the line that matters.

## Drawing: same yes/no answer, very different distance

`avg_fragmentation_in_percent` asks for each page: *is the next page also the next page in
the file?* Lesson 02 showed it is a yes/no question. Here are three pages that all get the
same answer, "no":

```text
 file:   ... [ p99 ][ p100 ][ p101 ] ..................... [ p92,708 ] ...

 page 100, next page = 99        distance 1        "no"  -> out of order
 page 100, next page = 102       distance 2        "no"  -> out of order
 page 100, next page = 92,708    distance 92,608   "no"  -> out of order
```

All three count the same in the percentage. For read-ahead they're completely different:
the first two are inside the same 512 KB read, the last one is about 700 MB away.

## Why 64 pages

The biggest read SQL Server issues for a scan is 512 KB = **64 pages**. So for each page we
ask: is its next page within 64 pages, before or after? If yes, both can be in one read.

```text
             <---------- 64 pages ----------> <---------- 64 pages ---------->
 file:  ... [                                ][ p ][                          ] ...
                                               ^
                                 a next page anywhere in here can be in the
                                 same read as p. Outside of it: a new read.
```

This is a simplification. Read-ahead works on groups of upcoming pages, not on pairs. But
it's a good, simple yardstick, and as you'll see it lines up with the reads in lesson 05.

## Try it

`sys.dm_db_database_page_allocations` is **undocumented** and reads every page of the
table. Fine on a test server, keep it away from production. (In lesson 12, the
`@PageDistance` option of `dbo.IndexAnalysis` uses it, which is why that option is off by
default.)

```sql
USE FragmentationDemo;
GO

SELECT
    table_name = v.table_name,
    leaf_pages = FORMAT(COUNT_BIG(*), 'N0'),
    next_page_within_64_pages =
        FORMAT
        (
            SUM
            (
                CASE
                    WHEN ABS(dpa.next_page_page_id - dpa.allocated_page_page_id) <= 64
                    THEN 1
                    ELSE 0
                END
            ),
            'N0'
        ),
    avg_pages_to_next_page =
        FORMAT
        (
            AVG(ABS(CONVERT(bigint, dpa.next_page_page_id) - dpa.allocated_page_page_id)),
            'N0'
        )
FROM
(
    VALUES
        (N'clean'),
        (N'out_of_order'),
        (N'empty_space'),
        (N'random_order')
) AS v (table_name)
CROSS APPLY sys.dm_db_database_page_allocations
(
    DB_ID(),
    OBJECT_ID(N'dbo.' + v.table_name),
    1,
    NULL,
    'DETAILED'
) AS dpa
WHERE dpa.is_allocated = 1
AND   dpa.page_type = 1           /*data page*/
AND   dpa.page_level = 0          /*leaf level*/
AND   dpa.next_page_page_id > 0   /*the last page has no next page*/
GROUP BY
    v.table_name
ORDER BY
    AVG(ABS(CONVERT(bigint, dpa.next_page_page_id) - dpa.allocated_page_page_id));
```

Step by step:

1. `CROSS APPLY` runs the function once per table, for index 1 (the clustered index).
2. Each row is one page, with its own page number (`allocated_page_page_id`) and its next
   page number (`next_page_page_id`).
3. `ABS(next - this)` is the distance, forwards or backwards. `ABS` is why backwards
   costs nothing here.
4. Count how many distances are 64 or less, and take the average.

All tables here have one file each, so we don't have to check that the next page is in
the same file. `dbo.IndexAnalysis` in lesson 12 does check it.

## What you should see

| table | leaf_pages | next page within 64 pages | avg pages to next page |
| --- | --- | --- | --- |
| clean | 130,633 | 130,629 | 1 |
| out_of_order | 130,617 | 130,611 | 1 |
| empty_space | 188,723 | 188,722 | 1 |
| random_order | 189,547 | **145** | **92,608** |

For `random_order`, only 145 of 189,547 next pages are close enough to share a read. On
average, the next page is 92,608 pages × 8 KB ≈ **700 MB** away.

Now put the three numbers next to each other:

```text
                logical frag    avg distance    reads from disk (lesson 05)
 clean               0%               1              2,086
 out_of_order      100%               1              2,090   <- same as clean
 empty_space         0%               1              3,028   <- more pages
 random_order       99%          92,608             29,133   <- 14x
```

Logical fragmentation lines up with nothing. Distance explains `random_order`. Page count
(density) explains `empty_space`. Those two, **distance and density**, are what we will
log in lesson 12.

## Check yourself

1. An index has 100% logical fragmentation and an average distance to the next page of 3.
   Do you expect cold scans to be slow?
2. Why does the query use `ABS()`?
3. Why is this query not something to schedule on production every night?

### Answers

1. No. Nearly every next page is within the same 512 KB read. It will read about like a
   clean index.
2. Because a next page *before* the current page is just as cheap as one after it.
   Direction doesn't matter, only distance.
3. It uses an undocumented function that reads every page of the index. On a big database
   that is a lot of I/O, every night. Run it on demand, for indexes you're curious about.
