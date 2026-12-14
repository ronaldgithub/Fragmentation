/*
Fragmentation: What The DMV Says vs. What It Costs

A 10-15 minute version of demos 01 to 04.

Run frogman_lamentation_setup.sql before you start
recording. It takes about 2 minutes, and builds
FragmentationDemo: the same 3 million rows in six
tables, with the pages laid out differently.

  table               pages full?   pages in order?
  ------------------  ------------  -----------------
  clean               yes           yes
  out_of_order        yes           no, backwards
  empty_space         about 67%     yes
  random_order        about 67%     no, all over
  clean_page          yes           yes   (PAGE compressed)
  random_order_page   about 68%     no    (PAGE compressed)

Two things get called fragmentation:
  * Logical: avg_fragmentation_in_percent. Pages that
    aren't in key order in the file.
  * Physical: avg_page_space_used_in_percent. Empty
    space on pages, also called page density.

*/
USE FragmentationDemo;
SET NOCOUNT ON;
GO


/*
Part 1: What the DMV says (about 2 minutes)

*/
SELECT
    table_name = OBJECT_NAME(ips.object_id),
    page_count = FORMAT(ips.page_count, 'N0'),
    logical_fragmentation = CONVERT(decimal(5,1), ips.avg_fragmentation_in_percent),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent)
FROM sys.dm_db_index_physical_stats
(
    DB_ID(),
    NULL,
    NULL,
    NULL,
    'SAMPLED'
) AS ips
WHERE ips.object_id IN
      (
          OBJECT_ID(N'dbo.clean'),
          OBJECT_ID(N'dbo.out_of_order'),
          OBJECT_ID(N'dbo.empty_space'),
          OBJECT_ID(N'dbo.random_order')
      )
ORDER BY
    ips.page_count;
GO

/*
  table          pages    logical frag  density
  -------------  -------  ------------  -------
  clean          130,634          0.0%    96.8%
  out_of_order   130,634        100.0%    96.8%
  empty_space    188,724          0.0%    67.2%
  random_order   189,548         99.2%    66.5%

out_of_order is the worst index in the database, by
the numbers. empty_space is perfect.

A maintenance job with a 30% threshold rebuilds
out_of_order and random_order, and never touches
empty_space. Let's see what each one actually costs.

*/


/*
Part 2: What it costs from disk (about 4 minutes)

CHECKPOINT writes any changed pages to disk, then
DBCC DROPCLEANBUFFERS drops every clean page from
memory. It's for the whole server, so only do this on
a test box.

One clear covers all four scans. Each table has its
own file, and scanning one table doesn't read pages
from another.

dbo.scan_test counts the rows in a table and measures
it. The read numbers come from
sys.dm_io_virtual_file_stats, for that table's file.

*/
CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO 2

EXECUTE dbo.scan_test 
    @table_name = N'dbo.clean', 
    @run_label = 'cold';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.out_of_order', 
    @run_label = 'cold';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.empty_space', 
    @run_label = 'cold';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.random_order', 
    @run_label = 'cold';

EXECUTE dbo.scan_report;
GO

/*
In testing:

  table          elapsed_ms  reads_from_disk  mb_from_disk  avg_kb_per_read
  -------------  ----------  ---------------  ------------  ---------------
  clean                 672            2,086         1,022              502
  out_of_order          630            2,090         1,022              501
  empty_space           780            3,028         1,477              499
  random_order        1,360           29,133         1,589               56

  * out_of_order: 100% fragmented, and it reads exactly
    like clean. Read-ahead knows which pages are coming
    up, and they're all in one chunk of the file.
  * empty_space: 0% fragmented, and it reads 45% more
    data than clean. Same rows, more pages.
  * random_order: about 14 times as many reads, at
    56KB each instead of 500KB. Twice as slow as clean.

The DMV said out_of_order and random_order were about
equally fragmented. Only one of them had a problem.

Two more columns for random_order:
  * read_stall_ms: about 19,000ms of disk time, on a
    query that took about 1,400ms. That adds up the
    wait for every read, and read-ahead keeps lots of
    reads going at once.
  * io_wait_ms: about 25ms. That's how long the query
    itself waited for reads. Read-ahead kept up.

So where did the extra time go? cpu_ms is close to
elapsed_ms on every row. On this storage, small reads
cost CPU, not waiting: there are 14 times as many of
them to handle. On slower storage, you'd see it as
PAGEIOLATCH waits instead.

The query plans don't help here. All four are the
same: a clustered index scan with Ordered = False, and
nothing that says index order or allocation order. If
you get the actual plan for random_order, the scan's
Actual Read Aheads is about 203,000, for 190,000 pages.
That's read-ahead reading free pages that sit between
its pages in the file.

*/


/*
Part 3: Why (about 2 minutes)

avg_fragmentation_in_percent asks a yes or no question
for every page: is the next page in key order also
the next page in the file? One page backwards is a no.
A gigabyte away is a no. They count the same.

Read-ahead cares about how far away the next page is.
This undocumented function shows each page's next page
pointer, so we can measure that. It reads every page,
so keep it away from production.

*/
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
AND   dpa.page_type = 1
AND   dpa.page_level = 0
AND   dpa.next_page_page_id > 0
GROUP BY
    v.table_name
ORDER BY
    AVG(ABS(CONVERT(bigint, dpa.next_page_page_id) - dpa.allocated_page_page_id));
GO

/*
In testing:

  table          leaf_pages  within_64_pages  avg_pages_to_next_page
  -------------  ----------  ---------------  ----------------------
  clean             130,633          130,629                       1
  out_of_order      130,617          130,611                       1
  empty_space       188,723          188,722                       1
  random_order      189,547              145                  92,608

64 pages is 512KB, as big as one read gets. For
random_order, 145 out of 189,547 next pages are that
close. On average the next page is about 700MB away.

*/


/*
Part 4: Allocation order scans (about 1 minute)

With TABLOCK (or NOLOCK, or a read only database),
SQL Server can read pages in file order and ignore the
page links. Then page order doesn't matter.

*/
CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO

EXECUTE dbo.scan_test 
    @table_name = N'dbo.random_order', 
    @run_label = 'cold', 
    @tablock = 1;

EXECUTE dbo.scan_report;
GO

/*
In testing: about 790ms, 5,242 reads at 293KB each,
down from 29,133 reads at 56KB. Close to empty_space,
which has the same pages in order. Same table, same
"fragmentation".

Watch the read counts and sizes more than the time.
They come out the same every run. Time moves around
with whatever else the disk is doing.

*/


/*
Part 5: What it costs in memory (about 2 minutes)

Scan everything once to get it into memory, then scan
again and measure.

*/
EXECUTE dbo.scan_test 
    @table_name = N'dbo.clean', 
    @run_label = 'load';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.out_of_order', 
    @run_label = 'load';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.empty_space', 
    @run_label = 'load';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.random_order', 
    @run_label = 'load';

TRUNCATE TABLE 
    dbo.scan_results;
GO

EXECUTE dbo.scan_test 
    @table_name = N'dbo.clean', 
    @run_label = 'warm';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.out_of_order', 
    @run_label = 'warm';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.empty_space', 
    @run_label = 'warm';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.random_order', 
    @run_label = 'warm';

EXECUTE dbo.scan_report;

EXECUTE dbo.memory_report;
GO

/*
In testing (averages over several runs):

  table          elapsed_ms  logical_reads  mb_in_memory
  -------------  ----------  -------------  ------------
  clean                 336        130,847         1,022
  out_of_order          338        130,847         1,022
  empty_space           359        189,030         1,477
  random_order          581        190,051         1,497

  * out_of_order: backwards is free in memory too.
  * random_order: about 230ms slower, with no disk at
    all. My best guess is CPU caches: jumping around
    is harder on them than going in sequence.
  * empty_space: 44% more logical reads, but only
    about 7% more CPU. The real cost is the 455MB of
    extra memory it takes up, the whole time it's in
    the buffer pool.

*/


/*
Part 6: Does page compression help? (about 2 minutes)

*/
SELECT
    table_name = OBJECT_NAME(ips.object_id),
    page_count = FORMAT(ips.page_count, 'N0'),
    logical_fragmentation = CONVERT(decimal(5,1), ips.avg_fragmentation_in_percent),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent)
FROM sys.dm_db_index_physical_stats
(
    DB_ID(),
    NULL,
    NULL,
    NULL,
    'SAMPLED'
) AS ips
WHERE ips.object_id IN
      (
          OBJECT_ID(N'dbo.clean_page'),
          OBJECT_ID(N'dbo.random_order_page')
      )
ORDER BY
    ips.page_count;
GO

CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO

EXECUTE dbo.scan_test 
    @table_name = N'dbo.clean_page', 
    @run_label = 'cold';

EXECUTE dbo.scan_test 
    @table_name = N'dbo.random_order_page', 
    @run_label = 'cold';

EXECUTE dbo.scan_report;
GO

/*
In testing:

  table              pages   logical frag  density  elapsed_ms  avg_kb_per_read
  -----------------  ------  ------------  -------  ----------  ---------------
  clean_page         68,011          0.0%    98.4%         438              501
  random_order_page  98,363         99.3%    68.3%         867               56

Compression about halves the pages, the reads, and the
time. It doesn't change either percentage.
random_order_page is just as scattered and just as
empty, still does 56KB reads, and is still slower than
uncompressed clean (672ms).

On this data, ROW compression alone gets nearly all of
that. sp_estimate_data_compression_savings with ROW
says 1,047MB down to 548MB. Check that before you pay
for PAGE.

*/


/*
Wrap-up

  * Logical fragmentation, the number, didn't predict
    anything. Backwards pages cost nothing. Scattered
    pages cost time, mostly when they come from disk
    in index order.
  * Physical fragmentation, empty space, costs memory
    and disk all the time, and the number maintenance
    jobs look at can't see it.
  * Compression shrinks both problems. It fixes
    neither.

Measure what costs you: reads, read sizes, memory.
Run this on your own hardware before you believe
anyone about it, including me.

*/
