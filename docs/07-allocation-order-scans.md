# 07. Allocation order scans

[Course index](README.md) · Previous: [06. Distance to the next page](06-distance-to-next-page.md) ·
Next: [08. What it costs in memory](08-cost-in-memory.md)

Demo: **Part 4** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

There's a second way to read a whole table, which ignores the page chain completely. After
this lesson you can:

- explain the difference between an **index order scan** and an **allocation order scan**;
- say when SQL Server is allowed to use an allocation order scan;
- explain why `NOLOCK` is **not** a fix for fragmentation.

## Drawing: two ways to read the same table

Every index has an **IAM page** (Index Allocation Map). It's a map of which extents in the
file belong to that index. Not in key order: in **file order**.

```text
 random_order in the file:

 file:  [7][2][9][4][1][8][3][6][5] ...

 Index order scan: follow the page chain, key order
        1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7 -> 8 -> 9
        jumps:  [1] is at position 5, [2] at position 2, [3] at 7 ...
        lots of small reads all over the file

 Allocation order scan: ask the IAM which extents belong to the index,
                        read them front to back
        [7][2][9][4][1][8][3][6][5]
        --------------------------->
        big reads, straight through the file
```

The allocation order scan reads the pages in the order they sit on disk. Page order
doesn't matter anymore. The price: rows come back in no particular order, and the scan
can't follow the chain to see changes that happen during the scan.

## When can SQL Server use it?

That last point is why it's not the default. If another session splits a page while an
allocation order scan is running, rows can move to a page the scan already passed, and get
missed, or to a page it hasn't reached yet, and get counted twice. So SQL Server only does
an allocation order scan when it's sure nobody can change the data during the scan, or when
you've said you don't care:

| situation | allocation order allowed? |
| --- | --- |
| normal `READ COMMITTED` scan | no, index order |
| `WITH (TABLOCK)` | yes: a shared table lock blocks all changes |
| read-only database | yes: nothing can change |
| `WITH (NOLOCK)` / `READ UNCOMMITTED` | yes, and you accept missed and doubled rows |

And only when the plan doesn't need the rows in key order (`Ordered = False`), and the
table is big enough (more than 64 pages).

> **`NOLOCK` is not a fragmentation fix.** It may make the scan faster, but it can return
> rows twice or not at all while other sessions change the table, besides reading data
> that's never committed. Use it to understand the mechanism, not in production code.

## Try it

```sql
USE FragmentationDemo;
GO

CHECKPOINT;
DBCC DROPCLEANBUFFERS;
GO

EXECUTE dbo.scan_test
    @table_name = N'dbo.random_order',
    @run_label = 'cold',
    @tablock = 1;

EXECUTE dbo.scan_report;
GO
```

`@tablock = 1` makes `dbo.scan_test` add `WITH (TABLOCK)` to its query. The
`scan_type` column in the report says `allocation order`.

## What you should see

| scan | elapsed_ms | reads_from_disk | avg_kb_per_read |
| --- | --- | --- | --- |
| random_order, index order (lesson 05) | 1,360 | 29,133 | 56 |
| random_order, allocation order | about 790 | 5,242 | 293 |
| empty_space, index order (lesson 05) | 780 | 3,028 | 499 |

Same table, same "99% fragmentation", and the reads drop from 29,133 to 5,242. It's now
close to `empty_space`, which has the same number of pages, in order. What's left is
mostly the density problem: there are still 45% more pages than in `clean`.

Why 293 KB and not 500 KB per read? Space was handed to `random_order` in bits and pieces
during the page splits, so its extents are mixed up with free space and stretches of the
file it doesn't own. Reads stop at those gaps.

## What this tells you

- When `random_order` is scanned in index order, the scattering costs a lot. In allocation
  order, it costs very little.
- The difference is **how** the data is read, not what's on the pages.
- Big reporting queries in a database set to `READ_ONLY` (for example a reporting copy
  that's loaded once a night, then made read-only) can get allocation order scans, and
  care much less about page order.

## Check yourself

1. Why is an allocation order scan not used for a normal `SELECT` under `READ COMMITTED`?
2. A report runs against a database that is set to `READ_ONLY` every night after loading.
   How much does logical fragmentation matter for its big scans?
3. After switching to allocation order, `random_order` still reads more than `clean`. Why?

### Answers

1. Without a lock that stops changes, a page split during the scan could make it miss rows
   or read them twice. Following the page chain avoids that.
2. Very little. Allocation order scans ignore page order. Page **density** still matters:
   emptier pages still mean more pages to read.
3. It has about 45% more pages, because they're only about two-thirds full. And its extents
   are mixed with free space, so reads are smaller than for a freshly loaded table.
