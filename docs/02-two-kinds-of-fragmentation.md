# 02. Two kinds of fragmentation

[Course index](README.md) · Previous: [01. Pages, extents and the B-tree](01-pages-extents-btree.md) ·
Next: [03. How the setup breaks the tables](03-how-the-setup-breaks-tables.md)

## Goal

"This index is fragmented" can mean two different things, and SQL Server reports them as
two different numbers. After this lesson you can:

- explain **logical fragmentation** and **page density**, and what each one measures;
- place the four main demo tables in a 2 × 2 grid of "in order / not in order" and
  "full / not full";
- explain why the logical fragmentation number says nothing about *how far* pages are
  apart.

## Recap from lesson 01

An index order scan follows the page chain. Two things decide how much that costs:

1. **Where is the next page in the file?** Close by means big, cheap reads.
2. **How full is each page?** Emptier pages mean more pages for the same rows.

Each of those has its own kind of fragmentation.

## Kind 1: logical fragmentation (page order)

Reported as `avg_fragmentation_in_percent` by `sys.dm_db_index_physical_stats`.

SQL Server walks the leaf pages in key order and asks one **yes or no** question for each
page:

> Is the next page in the chain also the next page in the file?

Every "no" counts as an **out-of-order page**. The percentage is
`out-of-order pages / all leaf pages × 100`.

```text
 In order: the next page is the next page in the file

 file:  [ 1 ][ 2 ][ 3 ][ 4 ][ 5 ]        the number is the page's
           --> --> --> -->                 position in key order
 answer:  yes  yes  yes  yes             0% fragmented


 Out of order: the next page is somewhere else

 file position:   a    b    c    d    e
 file:          [ 1 ][ 3 ][ 5 ][ 2 ][ 4 ]

 key 1 (a) -> key 2 (d)   is d right after a?  no  (3 pages forward)
 key 2 (d) -> key 3 (b)   is b right after d?  no  (2 pages back)
 key 3 (b) -> key 4 (e)   is e right after b?  no  (3 pages forward)
 key 4 (e) -> key 5 (c)   is c right after e?  no  (2 pages back)
                                             100% fragmented
```

Notice what the question **doesn't** ask: *how far away* the next page is. A page whose
next page sits one page back counts exactly the same as a page whose next page is a
gigabyte away. Both are just "no".

## Kind 2: page density (empty space)

Reported as `avg_page_space_used_in_percent`. It is the average of "how full is each
page", over all leaf pages. People also call low density *physical* or *internal*
fragmentation.

```text
 Full pages (density ~97%)            Pages 2/3 full (density ~67%)

 +-------+ +-------+ +-------+        +-------+ +-------+ +-------+ +-------+
 |#######| |#######| |#######|        |       | |       | |       | |       |
 |#######| |#######| |#######|        |#######| |#######| |#######| |#######|
 |#######| |#######| |#######|        |#######| |#######| |#######| |#######|
 +-------+ +-------+ +-------+        +-------+ +-------+ +-------+ +-------+
  3 pages for 69 rows                  4 pages for the same 69 rows (rounded)
```

Low density costs you **every time** the pages are used:

- more pages to read from disk;
- more pages to keep in memory (the buffer pool);
- more pages to back up, check with `DBCC CHECKDB`, and copy to replicas.

There's a good reason to leave some space free on purpose. Inserts into the middle of a
full page cause **page splits** (lesson 03), and a bit of free space can prevent them.
That's what **fill factor** is for. But unplanned empty space is pure cost.

## Drawing: the four demo tables

The setup script builds each table with the same 3 million rows. Only the page layout
differs. Here's each table drawn as a strip of its file. The number is the page's position
in key order, and `###` shows how full it is.

```text
 clean            [1###][2###][3###][4###][5###][6###]
                    -->   -->   -->   -->   -->           full, in order

 out_of_order     [6###][5###][4###][3###][2###][1###]
                    <--   <--   <--   <--   <--           full, backwards

 empty_space      [1## ][2## ][3## ][4## ][5## ][6## ][7## ][8## ][9## ]
                    -->   -->   -->   -->   -->   -->   -->   -->
                                                          2/3 full, in order

 random_order     [7## ][2## ][9## ][4## ][1## ][8## ][3## ][6## ][5## ]
                   ...the chain jumps all over the file...
                                                          2/3 full, scattered
```

And as a grid:

```text
                          pages in order?
                     yes                    no
                +-----------------------+-----------------------+
   pages   yes  | clean                 | out_of_order          |
   full?        | frag 0%,  density 97% | frag 100%, density 97%|
                +-----------------------+-----------------------+
           no   | empty_space           | random_order          |
                | frag 0%,  density 67% | frag 99%,  density 67%|
                +-----------------------+-----------------------+
```

Look at the two right-hand cells. **Both** are close to 100% fragmented, but they're very
different:

- In `out_of_order`, every next page is **one page away**, just in the wrong direction.
- In `random_order`, the next page is **anywhere** in the file.

Logical fragmentation can't tell those apart, because it doesn't measure distance. In
lesson 06 we measure the distance directly, and it turns out to be the number that
predicts the cost.

And look at the bottom-left cell. `empty_space` has **0%** fragmentation, so most
maintenance jobs think it's perfect. But it's about 45% bigger than `clean`.

## Where the numbers come from: the scan mode

`sys.dm_db_index_physical_stats` takes a **mode** as its last argument. It changes what
you get back, and how much work it takes:

| Mode | Reads | Logical fragmentation | Page density |
| --- | --- | --- | --- |
| `LIMITED` | only the level above the leaf | yes | **NULL** |
| `SAMPLED` | about 1% of leaf pages (all of them for small indexes) | yes | yes, estimated |
| `DETAILED` | every page | yes | yes, exact |

`LIMITED` is fast because it never reads the leaf pages. It can still work out page
order, because the level above the leaf lists the leaf pages in key order. But it can't
see how full a leaf page is without reading it, so page density comes back as `NULL`.

> **Remember this for lesson 11.** Ola Hallengren's `IndexOptimize` uses `LIMITED` by
> default. So the number it decides on, and logs, is logical fragmentation. Page density
> is never looked at.

## Try it

**1. Both numbers in `LIMITED` and `SAMPLED` mode, side by side.**

```sql
USE FragmentationDemo;
GO

SELECT
    table_name = OBJECT_NAME(ips.object_id),
    mode = m.mode,
    page_count = FORMAT(ips.page_count, 'N0'),
    logical_fragmentation = CONVERT(decimal(5,1), ips.avg_fragmentation_in_percent),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent)
FROM
(
    VALUES
        ('LIMITED'),
        ('SAMPLED')
) AS m (mode)
CROSS APPLY sys.dm_db_index_physical_stats
(
    DB_ID(),
    NULL,
    1,
    NULL,
    m.mode
) AS ips
WHERE ips.object_id IN
      (
          OBJECT_ID(N'dbo.clean'),
          OBJECT_ID(N'dbo.out_of_order'),
          OBJECT_ID(N'dbo.empty_space'),
          OBJECT_ID(N'dbo.random_order')
      )
AND   ips.index_level = 0
ORDER BY
    table_name,
    m.mode;
```

**2. How much space does the empty space cost?**

Compare each table's leaf pages to `clean`, which holds the same rows on full pages.

```sql
SELECT
    table_name = OBJECT_NAME(ps.object_id),
    leaf_pages = FORMAT(ps.in_row_data_page_count, 'N0'),
    mb = FORMAT(ps.in_row_data_page_count / 128.0, 'N0'),
    extra_mb_vs_clean =
        FORMAT
        (
            (ps.in_row_data_page_count - c.in_row_data_page_count) / 128.0,
            'N0'
        )
FROM sys.dm_db_partition_stats AS ps
CROSS JOIN
(
    SELECT
        cps.in_row_data_page_count
    FROM sys.dm_db_partition_stats AS cps
    WHERE cps.object_id = OBJECT_ID(N'dbo.clean')
    AND   cps.index_id = 1
) AS c
WHERE ps.object_id IN
      (
          OBJECT_ID(N'dbo.clean'),
          OBJECT_ID(N'dbo.out_of_order'),
          OBJECT_ID(N'dbo.empty_space'),
          OBJECT_ID(N'dbo.random_order')
      )
AND   ps.index_id = 1
ORDER BY
    ps.in_row_data_page_count;
```

`in_row_data_page_count` counts the leaf pages plus the few hundred pages above them. That
is close enough here, and `sys.dm_db_partition_stats` is cheap: it reads no pages at all.

## What you should see

Query 1, from the original test runs (`SAMPLED`):

| table | pages | logical fragmentation | density |
| --- | --- | --- | --- |
| clean | 130,634 | 0.0% | 96.8% |
| out_of_order | 130,634 | 100.0% | 96.8% |
| empty_space | 188,724 | 0.0% | 67.2% |
| random_order | 189,548 | 99.2% | 66.5% |

The `LIMITED` rows show the same page counts and fragmentation, and `NULL` for density.

Query 2: `clean` and `out_of_order` are about 1,020 MB each. `empty_space` and
`random_order` are about 1,470–1,480 MB, about **455 MB extra** for the same 3 million
rows.

Now picture a maintenance job with the usual rule, "rebuild above 30% fragmentation":

| table | the job does | what it should worry about |
| --- | --- | --- |
| clean | nothing | nothing |
| out_of_order | **rebuild** | nothing (lesson 05 shows why) |
| empty_space | **nothing** | 455 MB of wasted disk and memory |
| random_order | **rebuild** | both: scattered pages and wasted space |

## Check yourself

1. A table's next page is always 2 pages further on in the file (it skips one page each
   time). What is its logical fragmentation?
2. Why does `LIMITED` mode return `NULL` for page density?
3. Two tables both show 99% logical fragmentation. Can you tell from that number which
   one will be slower to scan from disk?

### Answers

1. 100%. Every page's next page is not the very next page in the file, so every answer is
   "no", even though each hop is tiny.
2. It only reads the level above the leaf. That level knows which leaf pages exist and in
   what order, but not how full they are. You'd have to read the leaf pages for that.
3. No. The number doesn't say how far apart the pages are. `out_of_order` and
   `random_order` both look this bad. In lesson 05, one scans as fast as `clean` and the
   other takes twice as long.
