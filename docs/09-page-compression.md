# 09. Does page compression help?

[Course index](README.md) · Previous: [08. What it costs in memory](08-cost-in-memory.md) ·
Next: [10. What to do in real life](10-what-to-do-in-real-life.md)

Demo: **Part 6** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

A common thought: "if pages hold more rows, fragmentation matters less". After this lesson
you can:

- explain what ROW and PAGE compression do to a page;
- say what compression fixes and what it doesn't;
- estimate compression savings before you pay for them.

## Drawing: more rows per page, same layout problems

```text
 uncompressed                 PAGE compressed
 +-------+                    +-------+
 |row 1  |                    |r1 r2 r3|
 |row 2  |                    |r4 r5 r6|      about twice as many rows per page
 |row 3  |                    |r7 r8 r9|      -> about half the pages
 +-------+                    +-------+

 random_order_page in the file:
   [7## ][2## ][9## ][4## ][1## ] ...    still scattered, still 2/3 full
```

- **ROW compression** stores each value in as few bytes as it needs. An `int` holding `5`
  takes 1 byte instead of 4, fixed-length types don't waste their unused bytes, and so on.
- **PAGE compression** does ROW compression, and then also removes repeated values and
  prefixes within each page.

Fewer pages means fewer reads and less memory. But compression doesn't decide **where**
the pages go or **how full** they are. Page splits still happen, and still put the new
page wherever there is room.

The cost: CPU. Every row must be decompressed when it's read, and compressed when it's
written. That's why `dbo.scan_test` reads a column (`post_id > 0`) of every row: so the
decompression really happens.

## Try it

**1. Part 6 of the demo.**

```sql
USE FragmentationDemo;
GO

SELECT
    table_name = OBJECT_NAME(ips.object_id),
    page_count = FORMAT(ips.page_count, 'N0'),
    logical_fragmentation = CONVERT(decimal(5,1), ips.avg_fragmentation_in_percent),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent)
FROM sys.dm_db_index_physical_stats(DB_ID(), NULL, NULL, NULL, 'SAMPLED') AS ips
WHERE ips.object_id IN
      (
          OBJECT_ID(N'dbo.clean_page'),
          OBJECT_ID(N'dbo.random_order_page')
      )
AND   ips.index_level = 0
ORDER BY
    ips.page_count;
GO

CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO

EXECUTE dbo.scan_test @table_name = N'dbo.clean_page',        @run_label = 'cold';
EXECUTE dbo.scan_test @table_name = N'dbo.random_order_page', @run_label = 'cold';

EXECUTE dbo.scan_report;
GO
```

**2. Estimate savings before compressing.**

`sp_estimate_data_compression_savings` copies a sample of the table into `tempdb`,
compresses it, and reports the result. Try ROW and PAGE on the uncompressed `clean`:

```sql
EXECUTE sys.sp_estimate_data_compression_savings
    @schema_name = N'dbo',
    @object_name = N'clean',
    @index_id = 1,
    @partition_number = NULL,
    @data_compression = N'ROW';

EXECUTE sys.sp_estimate_data_compression_savings
    @schema_name = N'dbo',
    @object_name = N'clean',
    @index_id = 1,
    @partition_number = NULL,
    @data_compression = N'PAGE';
```

## What you should see

| table | pages | logical frag | density | elapsed_ms | avg_kb_per_read |
| --- | --- | --- | --- | --- | --- |
| clean_page | 68,011 | 0.0% | 98.4% | 438 | 501 |
| random_order_page | 98,363 | 99.3% | 68.3% | 867 | 56 |

Compared with lesson 05:

```text
                     pages     cold elapsed_ms   avg KB per read
 clean              130,634         672               502
 clean_page          68,011         438               501
 random_order       189,548       1,360                56
 random_order_page   98,363         867                56   <- still 56 KB
```

- Compression **about halves** the pages, the reads, and the time.
- It changes **neither** percentage. `random_order_page` is just as scattered and just as
  empty, and still does 56 KB reads.
- `random_order_page` is still slower than uncompressed `clean` (867 ms vs 672 ms).

Query 2: on this data, ROW compression alone gets nearly all of the savings. With ROW, the
estimate goes from about 1,047 MB to 548 MB. Check this before you pay for PAGE, which
costs more CPU on every read and write.

## Check yourself

1. You PAGE-compress a table with 66% density and random inserts. What is its density
   right afterwards, and a few months later?
2. Why does `random_order_page` still do 56 KB reads?
3. ROW gives almost the same savings as PAGE. Which one do you choose, and why?

### Answers

1. Compressing means rebuilding the table (`ALTER TABLE ... REBUILD WITH
   (DATA_COMPRESSION = PAGE)`), so it comes out full and in order. But after that, random
   inserts will split pages again and density will go back towards two-thirds. The demo's
   `random_order_page` shows where it ends up: 68%.
2. Because its next pages are still scattered all over the file. Compression changes what's
   on a page, not where the page is.
3. ROW. It costs less CPU, and it gets nearly all the savings here.
