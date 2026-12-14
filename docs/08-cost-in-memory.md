# 08. What it costs in memory

[Course index](README.md) · Previous: [07. Allocation order scans](07-allocation-order-scans.md) ·
Next: [09. Does page compression help?](09-page-compression.md)

Demo: **Part 5** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

Most of the time, on a well-sized server, the pages your queries need are already in
memory. After this lesson you can:

- explain what the **buffer pool** is, and that it stores **whole pages**;
- measure what each layout costs when nothing comes from disk;
- explain why empty space is the fragmentation that costs you all day, every day.

## Drawing: the buffer pool holds pages, not rows

When SQL Server reads a page from disk, it keeps a copy of the **whole 8 KB page** in the
buffer pool. Empty space on the page comes along and takes up memory too.

```text
 buffer pool (memory)
 +----------------------------------------------------------------+
 | clean          [###][###][###][###][###][###]       1,022 MB   |
 | empty_space    [## ][## ][## ][## ][## ][## ][## ]  1,477 MB   |
 |                    ^ the free space is cached too                |
 | other tables   [###][###][###] ...                              |
 +----------------------------------------------------------------+
```

Memory is limited. Every MB that caches free space is a MB that can't cache some other
table. When memory runs short, SQL Server must throw pages out, and read them from disk
again later. So low density costs memory for as long as the table is in use, and that can
turn into more disk reads for **other** tables too.

## Try it

First a scan of each table to load it into memory (`load`). Then clear the results, and
scan again with everything in memory (`warm`). Finally, see how much memory each table
takes.

```sql
USE FragmentationDemo;
GO

EXECUTE dbo.scan_test @table_name = N'dbo.clean',        @run_label = 'load';
EXECUTE dbo.scan_test @table_name = N'dbo.out_of_order', @run_label = 'load';
EXECUTE dbo.scan_test @table_name = N'dbo.empty_space',  @run_label = 'load';
EXECUTE dbo.scan_test @table_name = N'dbo.random_order', @run_label = 'load';

TRUNCATE TABLE dbo.scan_results;
GO

EXECUTE dbo.scan_test @table_name = N'dbo.clean',        @run_label = 'warm';
EXECUTE dbo.scan_test @table_name = N'dbo.out_of_order', @run_label = 'warm';
EXECUTE dbo.scan_test @table_name = N'dbo.empty_space',  @run_label = 'warm';
EXECUTE dbo.scan_test @table_name = N'dbo.random_order', @run_label = 'warm';

EXECUTE dbo.scan_report;

EXECUTE dbo.memory_report;
GO
```

`dbo.memory_report` counts the pages of each demo table in
`sys.dm_os_buffer_descriptors`: one row per page in the buffer pool. It also shows the
average free bytes per cached page.

Your server needs enough memory for all four tables (about 5 GB) for this to work. If
`reads_from_disk` isn't 0 in the warm runs, the tables didn't all fit.

## What you should see

Averages over several runs:

| table | elapsed_ms | logical_reads | mb_in_memory |
| --- | --- | --- | --- |
| clean | 336 | 130,847 | 1,022 |
| out_of_order | 338 | 130,847 | 1,022 |
| empty_space | 359 | 189,030 | 1,477 |
| random_order | 581 | 190,051 | 1,497 |

Read it table by table:

- **out_of_order**: backwards costs nothing in memory either. Same time, same reads.
- **empty_space**: 44% more logical reads, but only about **7%** more time. Touching a page
  that is already in memory is cheap. The real cost is the **455 MB of extra memory** it
  takes up, the whole time it's in the buffer pool.
- **random_order**: about **230 ms slower**, with no disk at all. The best guess is CPU
  caches: the CPU keeps recently used memory close by, and is good at predicting
  "next address, next address". A page chain that jumps all over the buffer pool is harder
  on those caches than one that moves through memory in sequence.

```text
 memory, in order:      [p1][p2][p3][p4][p5] ...       CPU: "I see where this is going"
 memory, scattered:     [p7] ... [p2] ...... [p9] ...  CPU: "where to now?"
```

The size of this effect depends a lot on the CPU. Measure it on your own hardware.

## The bigger picture

```text
                        from disk (05)            in memory (08)
 page order (scatter)   big cost: 14x reads       small cost: CPU, ~70% slower here
 empty space (density)  more reads (+45%)         more memory, all the time (+455 MB)
```

Page scattering hurts mostly when a big scan reads from disk in index order. Empty space
hurts on disk **and** in memory, for every query and every hour the table is cached.
And empty space is the one the usual maintenance job can't see (lesson 04).

## Check yourself

1. Why is the time difference between `clean` and `empty_space` so small in memory, while
   the page difference is 44%?
2. Your server's Page Life Expectancy is low and the buffer pool is full. Which kind of
   fragmentation do you look at first?
3. Why can low density in one table slow down queries on a **different** table?

### Answers

1. Reading a page that's already in memory costs very little CPU, mostly per row, not per
   page. The rows are the same, so the work is mostly the same. The cost of empty space in
   memory is not time, it's space.
2. Page density. Low-density indexes cache free space. Fixing them frees memory for
   everything else.
3. The buffer pool is shared. Memory used to cache free space in one table isn't
   available for the other table's pages, so those get pushed out and read from disk more
   often.
