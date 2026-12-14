# 03. How the setup breaks the tables

[Course index](README.md) · Previous: [02. Two kinds of fragmentation](02-two-kinds-of-fragmentation.md) ·
Next: [04. What the DMV says](04-what-the-dmv-says.md)

## Goal

Every kind of fragmentation in the demo is caused by something that also happens on real
servers. After this lesson you can explain:

- why each demo table has its own filegroup and file;
- what a **page split** is, and why random inserts leave pages about two-thirds full;
- how **FILLFACTOR** leaves empty space on purpose;
- how **shrinking a file** turns a perfect index into a 100% fragmented one;
- why a **parallel rebuild** can scatter an index that the DMV still calls perfect.

The script for all of this is
[frogman_lamentation_setup.sql](../frogman_lamentation_setup.sql). Keep it open next to
this lesson.

## Step 1: one file per table

[![Figure 3.1: One filegroup and one file per table](figures/03-how-the-setup-breaks-tables_fig_1.svg)](figures/03-how-the-setup-breaks-tables_fig_1.html)

*Figure 3.1: One filegroup and one file per table.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_1.html)

On a real server you would never do this. Here it is a measuring trick.
`sys.dm_io_virtual_file_stats` counts reads **per file**: how many reads, how many bytes,
how long they waited. With one table per file, the numbers for a file are the numbers for
that table, with nothing else mixed in. Lesson 05 depends on this.

The database also uses the `SIMPLE` recovery model, so the big loads don't fill the log.

## Step 2: `clean`, a sorted insert

```sql
INSERT INTO dbo.clean WITH (TABLOCK) (...)
SELECT ... FROM dbo.comments_source AS cs
ORDER BY cs.id;
```

The rows arrive in key order, into an empty table. SQL Server fills page 1, then takes the
next free page in the file and fills that, and so on.

[![Figure 3.2: clean: a sorted insert into an empty table](figures/03-how-the-setup-breaks-tables_fig_2.svg)](figures/03-how-the-setup-breaks-tables_fig_2.html)

*Figure 3.2: clean: a sorted insert into an empty table.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_2.html)

Full pages, each next page is the next page in the file. This is the best possible
layout, and it is also what a **rebuild** produces (with the right settings, see step 5).

`clean_page` is loaded the same way, then rebuilt with `DATA_COMPRESSION = PAGE`.
Lesson 09 covers it.

## Step 3: `random_order`, page splits

This is the one that happens on real servers all the time. The setup splits the 3 million
ids into 3,000 random batches of about 1,000 rows each, and inserts the batches one by one.
Each batch has ids from all over the key range, so almost every row has to go **in the
middle** of the index, on a page that's already full.

What SQL Server does then is a **page split**:

[![Figure 3.3: A page split, step by step](figures/03-how-the-setup-breaks-tables_fig_3.svg)](figures/03-how-the-setup-breaks-tables_fig_3.html)

*Figure 3.3: A page split, step by step.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_3.html)

One split costs you twice:

- **Two half-empty pages** instead of one full page: density goes down.
- **The new page is far away**: the chain now jumps across the file and back.

After thousands of random splits, the pages fill up again, split again, and settle at
**about two-thirds full on average**. (For random inserts into a B-tree, the expected
density works out to around 69%: a page is somewhere between half full, just after a
split, and full, just before the next one.) And the chain jumps all over the file.

**Where you see this in real life:** a clustered index on a `uniqueidentifier` filled with
`NEWID()`, or any key whose values don't arrive in order: e-mail addresses, product codes,
last names.

[![Figure 3.4: Increasing key vs random key](figures/03-how-the-setup-breaks-tables_fig_4.svg)](figures/03-how-the-setup-breaks-tables_fig_4.html)

*Figure 3.4: Increasing key vs random key.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_4.html)

Inserting at the **end** of an index also allocates new pages, but it doesn't move half a
page of rows around. SQL Server just starts a new, empty page. Those end-of-index
allocations are sometimes called "good page splits".

## Step 4: `empty_space`, FILLFACTOR on purpose

```sql
INSERT INTO dbo.empty_space WITH (TABLOCK) ... ORDER BY cs.id;

ALTER INDEX empty_space_id ON dbo.empty_space
REBUILD WITH (FILLFACTOR = 64, SORT_IN_TEMPDB = ON, MAXDOP = 1);
```

**FILLFACTOR** says how full a rebuild leaves each leaf page. 100 (or 0, the default)
means as full as possible. 64 means "stop at about 64%, leave the rest free for future
inserts". In practice the pages end up about 67% full here, because rows only fit in
whole numbers.

[![Figure 3.5: FILLFACTOR leaves space free on purpose](figures/03-how-the-setup-breaks-tables_fig_5.svg)](figures/03-how-the-setup-breaks-tables_fig_5.html)

*Figure 3.5: FILLFACTOR leaves space free on purpose.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_5.html)

The setup picked 64 so `empty_space` has **the same number of pages as `random_order`**.
The two tables differ only in where those pages are: `empty_space` in order,
`random_order` scattered. That makes them a fair comparison in lessons 05 and 08.

## Step 5: why `MAXDOP = 1` on that rebuild

The setup comments mention a surprise from testing: a **parallel** rebuild left
`empty_space` in about 7,700 separate chunks of the file, and the DMV still said 0%
fragmented.

[![Figure 3.6: A parallel rebuild interleaves the index](figures/03-how-the-setup-breaks-tables_fig_6.svg)](figures/03-how-the-setup-breaks-tables_fig_6.html)

*Figure 3.6: A parallel rebuild interleaves the index.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_6.html)

Inside each thread's piece, pages are in order. But the pieces are interleaved in the
file, so the chain has to skip over the other threads' pages. Logical fragmentation is
computed in a way that doesn't flag this well, so the number looks perfect. This is one
more reason to measure *distance* (lesson 06) and not just trust the percentage.

## Step 6: `out_of_order`, a shrink

This is the classic way to wreck an index, and DBAs do it to themselves.

[![Figure 3.7: How a shrink reverses an index](figures/03-how-the-setup-breaks-tables_fig_7.svg)](figures/03-how-the-setup-breaks-tables_fig_7.html)

*Figure 3.7: How a shrink reverses an index.* [Open the drawing](figures/03-how-the-setup-breaks-tables_fig_7.html)

The pages are still full and still side by side. They're just in exactly **backwards**
order: each page's next page is the page *before* it in the file. Every page counts as
out of order, so logical fragmentation is **100%**.

**Where you see this in real life:** any `DBCC SHRINKFILE` or `SHRINKDATABASE`, including
the `AUTO_SHRINK` database option. Shrink doesn't always leave a perfectly backwards index
like here, but it always moves pages without caring about key order.

## Step 7: statistics and the measurement table

The setup ends with:

- `CREATE STATISTICS post_id` on each table, so the first measured scan doesn't stop to
  build statistics and add those reads to the measurement;
- `dbo.scan_results`, where measurements go;
- the three procedures: `dbo.scan_test`, `dbo.scan_report` and `dbo.memory_report`.
  Lesson 05 explains how `scan_test` measures.

## Try it

**1. One file per table: sizes and read counters.**

```sql
USE FragmentationDemo;
GO

SELECT
    file_name = df.name,
    size_mb = FORMAT(df.size / 128.0, 'N0'),
    used_mb = FORMAT(FILEPROPERTY(df.name, 'SpaceUsed') / 128.0, 'N0'),
    reads_so_far = FORMAT(vfs.num_of_reads, 'N0'),
    mb_read_so_far = FORMAT(vfs.num_of_bytes_read / 1048576.0, 'N0')
FROM sys.database_files AS df
CROSS APPLY sys.dm_io_virtual_file_stats(DB_ID(), df.file_id) AS vfs
WHERE df.type_desc = N'ROWS'
ORDER BY
    df.file_id;
```

**2. How many leaf pages did each table allocate?**

`leaf_allocation_count` in `sys.dm_db_index_operational_stats` counts new leaf pages:
page splits in the middle *and* new pages at the end. Compare it with the number of leaf
pages the table has now.

```sql
SELECT
    table_name = OBJECT_NAME(ios.object_id),
    leaf_page_allocations = FORMAT(ios.leaf_allocation_count, 'N0'),
    leaf_pages_now = FORMAT(ps.in_row_data_page_count, 'N0')
FROM sys.dm_db_index_operational_stats(DB_ID(), NULL, 1, NULL) AS ios
JOIN sys.dm_db_partition_stats AS ps
  ON  ps.object_id = ios.object_id
  AND ps.index_id = ios.index_id
  AND ps.partition_number = ios.partition_number
WHERE OBJECTPROPERTY(ios.object_id, 'IsUserTable') = 1
ORDER BY
    ios.leaf_allocation_count DESC;
```

> These counters live in memory. They reset when SQL Server restarts, and can also reset
> when the table's metadata leaves the cache. So run this soon after the setup.

## What you should see

Query 1: the `random_order` file is the biggest data file apart from PRIMARY.
`out_of_order` has a small file again after the shrink.

Query 2: for `clean` and `empty_space`, the number of leaf allocations is about the number
of leaf pages (one new page each time the last one filled up). For `random_order`, it's
well **above** the number of leaf pages it has, because many pages were created by
splits of other pages. For tables that were rebuilt, the rebuild may show up as extra
allocations, or reset the counters. Don't read too much into exact values here; the
pattern is what matters.

## Check yourself

1. Your clustered index key is `uniqueidentifier DEFAULT NEWID()`. What will its density
   drift towards after a lot of inserts, and why?
2. Why did the setup use FILLFACTOR 64 for `empty_space`, and not 70 or 80?
3. A colleague runs `DBCC SHRINKFILE` every night "to save disk space". What does it do
   to the logical fragmentation of the indexes in that file?

### Answers

1. About two-thirds full. Every insert lands at a random place, pages split into two
   half-full pages, fill up, and split again. The average settles at roughly 67–70%.
2. To give it the same number of pages as `random_order`, so that the two tables differ
   only in page order. Then any difference in cost is caused by order alone.
3. It moves pages from the end of the file to the front without caring about key order,
   so fragmentation goes up, often a lot. Then the nightly index job rebuilds them, which
   grows the file again, and the next shrink undoes the rebuild. Don't shrink on a
   schedule.
