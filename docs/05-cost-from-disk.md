# 05. What it costs from disk

[Course index](README.md) · Previous: [04. What the DMV says](04-what-the-dmv-says.md) ·
Next: [06. Distance to the next page](06-distance-to-next-page.md)

Demo: **Part 2** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

Measure what a full scan of each table costs when the pages must come from disk. After
this lesson you can explain:

- what **read-ahead** is, and why it loves neighbouring pages;
- how `dbo.scan_test` measures a scan, and what each column means;
- why `out_of_order` (100% fragmented) reads exactly like `clean`, and `random_order`
  doesn't.

## Drawing 1: what a scan from disk looks like

When a query scans an index, it doesn't wait for one page at a time. The **read-ahead**
mechanism runs ahead of the scan: it looks at the pages that are coming up (from the level
above the leaf), and issues reads for them before the query asks. When several of those
pages are **neighbours in the file**, it combines them into one big read, up to 64 pages
(512 KB).

```text
 the query:            reads pages from memory, one by one
                       ^
 buffer pool:   [p1][p2][p3][p4] ... (already there, thanks to read-ahead)
                                ^
 read-ahead:    "the next 64 pages are p65..p128, all neighbours:
                 one 512 KB read please"
                                ^
 disk:          [p65 ............................................ p128]
```

With a good layout, the query almost never has to wait: read-ahead keeps the buffer pool
filled just in front of it.

## Drawing 2: the same idea for each table

```text
 clean            [1][2][3][4][5][6][7][8] ...
                  \____________________/
                  one read of up to 64 pages (512 KB)

 out_of_order     [8][7][6][5][4][3][2][1] ...
                  \____________________/
                  backwards, but still neighbours: one read of 512 KB

 empty_space      [1][2][3][4][5][6][7][8] ...    (2/3 full)
                  \____________________/
                  512 KB reads, but 45% more of them (more pages)

 random_order     [7] .... [2] ......... [9] .... [4] ...
                   \_/      \_/           \_/      \_/
                  the next page is somewhere else: lots of small reads
```

Read-ahead doesn't care about **direction**. It looks at which pages are coming up, sorts
out which ones sit together in the file, and reads each group in one go. A backwards run is
still a run.

## How `dbo.scan_test` measures

From [frogman_lamentation_setup.sql](../frogman_lamentation_setup.sql). For one table, it:

1. reads the counters of that table's **file** from `sys.dm_io_virtual_file_stats`
   (number of reads, bytes read, read stall);
2. reads the session's CPU time and logical reads from `sys.dm_exec_requests`, and its
   `PAGEIOLATCH` waits from `sys.dm_exec_session_wait_stats`;
3. runs `SELECT COUNT_BIG(*) FROM <table> WHERE post_id > 0` at `MAXDOP 1`. The `WHERE`
   is always true. It's there so every row's `post_id` must actually be read;
4. reads all the counters again, and stores the differences in `dbo.scan_results`.

Because each table has its own file (lesson 03), the file counters belong to that one
scan.

| column | what it means |
| --- | --- |
| `elapsed_ms` | wall-clock time of the scan |
| `cpu_ms` | CPU time used by the session |
| `logical_reads` | pages the scan touched in memory |
| `reads_from_disk` | read operations against the table's file |
| `mb_from_disk` | how much data those reads brought in |
| `avg_kb_per_read` | `mb_from_disk / reads_from_disk`: how big a typical read was |
| `read_stall_ms` | total time all those reads took at the storage, added up |
| `io_wait_ms` | how long the **query** actually sat waiting for a page (`PAGEIOLATCH_*`) |

## Try it

Clear memory first, so every page must come from disk. `CHECKPOINT` writes changed pages
to disk, so `DBCC DROPCLEANBUFFERS` can then remove **every** page from memory.

> This clears the buffer pool for the **whole instance**. Only on a test server.

```sql
USE FragmentationDemo;
GO

CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO 2

EXECUTE dbo.scan_test @table_name = N'dbo.clean',        @run_label = 'cold';
EXECUTE dbo.scan_test @table_name = N'dbo.out_of_order', @run_label = 'cold';
EXECUTE dbo.scan_test @table_name = N'dbo.empty_space',  @run_label = 'cold';
EXECUTE dbo.scan_test @table_name = N'dbo.random_order', @run_label = 'cold';

EXECUTE dbo.scan_report;
GO
```

One clear is enough for all four scans: each table has its own file, and scanning one
doesn't bring in pages of another.

Run it two or three times. Watch which numbers stay the same and which move around.

## What you should see

From the original test runs:

| table | elapsed_ms | reads_from_disk | mb_from_disk | avg_kb_per_read |
| --- | --- | --- | --- | --- |
| clean | 672 | 2,086 | 1,022 | 502 |
| out_of_order | 630 | 2,090 | 1,022 | 501 |
| empty_space | 780 | 3,028 | 1,477 | 499 |
| random_order | 1,360 | 29,133 | 1,589 | 56 |

Read it table by table:

- **out_of_order**: 100% fragmented, and it reads **exactly like `clean`**. Same number of
  reads, same 500 KB per read. Read-ahead knew which pages were coming, and they were all
  in one chunk of the file.
- **empty_space**: 0% fragmented, and it reads **45% more data** than `clean`. Same rows,
  more pages. Each read is still a big one; there are just more of them.
- **random_order**: about **14 times as many reads**, at 56 KB instead of 500 KB, and twice
  as slow as `clean`. It also reads a bit *more* MB than `empty_space`, with the same number
  of pages: read-ahead sometimes reads free pages that happen to sit between its pages.

The DMV said `out_of_order` and `random_order` were about equally fragmented. Only one of
them had a problem.

### The two "waiting" columns for `random_order`

- `read_stall_ms` ≈ **19,000 ms**, for a scan that took ≈ 1,400 ms. That's not a mistake.
  It adds up the time of every read, and read-ahead keeps many reads going at the same time.

  ```text
  time --->
  read 1   |=========|
  read 2     |=========|
  read 3       |=========|        stall = sum of all bars (large)
  read 4         |=========|      elapsed = start to end  (small)
  ```

- `io_wait_ms` ≈ **25 ms**: the query itself hardly ever waited. Read-ahead kept up.

So where did the extra 700 ms go? `cpu_ms` is close to `elapsed_ms` on every row. On this
storage, small reads cost **CPU**: there are 14 times as many of them to issue and
complete. On slower storage, like a busy SAN or cloud disks with an IOPS limit, you'd see
the cost as `PAGEIOLATCH_SH` waits instead.

### The query plans don't help

All four plans are the same: a Clustered Index Scan with `Ordered = False`. Nothing in the
plan says whether pages were read in index order or file order. If you get the actual plan
for `random_order`, the scan's **Actual Read Aheads** is about 203,000 for 190,000 pages.
More pages read ahead than the table has: that's read-ahead also picking up free pages that
sit between its pages in the file.

### Which numbers to trust

Read counts and read sizes come out almost the same every run. **Time** moves around with
whatever else the disk and CPU are doing. When you compare layouts, compare reads and read
sizes first.

## Check yourself

1. `out_of_order` is 100% fragmented. Why does it need the same number of reads as
   `clean`?
2. A scan's `read_stall_ms` is 10 times its `elapsed_ms`. Is the storage too slow?
3. You move `random_order` to much faster storage. Which number improves, and which
   doesn't?

### Answers

1. Its pages are still neighbours in the file, just in reverse order. Read-ahead groups
   neighbouring pages into 512 KB reads no matter which direction the chain runs.
2. Not necessarily. Read-ahead runs many reads at once, and stall adds them all up. Look at
   `io_wait_ms` (or `PAGEIOLATCH` waits) to see whether the query actually waited.
3. Waiting per read gets shorter, so elapsed time can improve. But the **number** of reads
   stays about 14 times higher, and each read still costs CPU. Faster disks hide the
   problem; they don't remove it.
