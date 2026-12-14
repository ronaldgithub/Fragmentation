# 01. Pages, extents and the B-tree

[Course index](README.md) · Next: [02. Two kinds of fragmentation](02-two-kinds-of-fragmentation.md)

## Goal

Before we can talk about fragmentation, you need a picture of how an index is stored.
After this lesson you can explain:

- what a page and an extent are;
- what the levels of a B-tree are;
- how the leaf pages are linked together, and why that link matters for the rest of the
  course.

## Drawing 1: a page

Everything SQL Server stores in a data file is stored in **pages** of 8 KB
(8,192 bytes). A page is the smallest unit SQL Server reads from disk or keeps in memory.
Even if you need one row, the whole page comes along.

```text
 one page = 8,192 bytes
+--------------------------------------------------+
| page header (96 bytes)                           |
|   page id         1:1234                         |
|   previous page   1:1233   <-- page chain        |
|   next page       1:1235   <-- page chain        |
+--------------------------------------------------+
| row 1                                            |
| row 2                                            |
| row 3                                            |
| ...                                              |
| row 23                                           |
|                                                  |
|                 free space                       |
|                                                  |
+--------------------------------------------------+
| slot array: where each row starts (2 bytes/row)  |
+--------------------------------------------------+
```

The parts:

- **Page header**: what the page is, which object owns it, and the pointers to the
  previous and next page. Remember those two pointers; they're the heart of this course.
- **Rows**: about 8,060 bytes are available for rows. In the demo tables, a row is
  around 340 bytes on average, so a full page holds about 23 rows.
- **Free space**: whatever isn't used yet. A page that is 67% full has a third of its
  bytes doing nothing, both on disk and in memory.
- **Slot array**: a small list at the end of the page that says where each row starts,
  in key order. The rows themselves don't have to be in order on the page; the slot array
  is.

A page is identified by its **file id** and its **page number** in that file, written
like `1:1234`. Page 1234 is at byte offset 1234 × 8,192 in file 1. So page numbers tell
you exactly *where in the file* a page lives. Pages 1234 and 1235 are neighbours on disk.

## Drawing 2: an extent

SQL Server doesn't hand out space to a table one page at a time. It hands out
**extents**: 8 pages that sit next to each other in the file, 64 KB.

```text
 data file
 ... | extent 154                     | extent 155                     | ...
     +---+---+---+---+---+---+---+---+---+---+---+---+---+---+---+---+
     |   |   |   |   |   |   |   |   |   |   |   |   |   |   |   |   |
     +---+---+---+---+---+---+---+---+---+---+---+---+---+---+---+---+
      1232 ...                    1239 1240 ...                   1247
     \______________________________/
          8 pages = 64 KB
```

Why it matters: a table that grows in whole extents gets runs of at least 8 neighbouring
pages. Reading 8 neighbours is one 64 KB read instead of eight 8 KB reads. Read-ahead
goes further and combines up to 64 neighbouring pages (512 KB) into one read. You'll see
those exact sizes, 512 KB versus 56 KB per read, in lesson 05.

## Drawing 3: the B-tree

A clustered index is stored as a **B-tree**. "B" stands for *balanced*: every path from
the top to the bottom has the same length.

```text
                         +------------------+
 root level (level 2)    | 1   | 1.1M | 2.2M |
                         +------------------+
                         /        |          \
             +-----------+   +-----------+   +-----------+
 level 1     | 1|23|46|..|   |1.1M|...   |   |2.2M|...   |   intermediate
             +-----------+   +-----------+   +-----------+   pages: keys +
              /   |    \                                     page pointers
             v    v     v
 leaf     +------+  +------+  +------+          +------+
 level 0  | 1-23 |<->|24-46|<->|47-69|<-> ... <->| ..3M |   the rows
          +------+  +------+  +------+          +------+
             ^                                      ^
        first page                              last page
```

The levels:

- **Leaf level (level 0)**: in a clustered index, this is where the rows live. In the
  demo, `dbo.clean` has about 130,600 leaf pages for its 3 million rows.
- **Intermediate levels**: pages that hold only a key and a pointer to a page one level
  down. Those entries are small, so one intermediate page points to hundreds of pages.
- **Root**: one page at the top. A seek for `id = 1,500,000` starts here and goes down,
  one page per level.

Because each level fans out so much, even a large table only has a few levels. The demo
tables are 3 levels deep: 1 root page, a few hundred intermediate pages, and about
130,000 leaf pages. Almost all of the index is the leaf level, so that's what the rest of
the course is about.

## Drawing 4: the page chain, and two ways to read it

The arrows `<->` between the leaf pages are the **previous** and **next page** pointers
from the page header. Together they form the **page chain**: a list of all leaf pages in
**key order**.

There are two ways to read every page of a table:

```text
 Index order scan: follow the chain (key order)

     first page --> next --> next --> next --> ... --> last page

 Allocation order scan: walk the file (file order), ignore the chain

     file:  [ page ][ page ][ page ][ page ][ page ][ page ] ...
              -->     -->     -->     -->     -->     -->
```

- An **index order scan** starts at the first leaf page and keeps following "next page".
  This is what a normal scan does, because it returns rows in key order for free.
- An **allocation order scan** asks "which pages belong to this table?" (from a special
  page called the IAM) and reads them in file order. The rows come back in no particular
  order. SQL Server only does this when it's safe, for example with a `TABLOCK` hint.
  Lesson 07 covers it.

Now the key point of this lesson. In an index order scan, two questions decide how fast
the scan is:

1. **How far apart in the file are a page and its next page?** If the next page is the
   page right after it, read-ahead can grab both, plus 62 more, in one big read. If the
   next page is a gigabyte away, that's a separate small read.
2. **How full is each page?** Half-empty pages mean twice as many pages for the same rows:
   twice the reads, twice the memory.

```text
 Next page is close (good)        Next page is far away (bad)

 file: [p1][p2][p3][p4]           file: [p1]......[p3]......[p2]......[p4]
         \__/ \__/ \__/                    \__________________/
       one big read                      each hop is its own read
```

These two questions are exactly the **two kinds of fragmentation** in lesson 02.

## Try it

Run these in `FragmentationDemo` after the setup script has finished.

**1. How many levels and pages does each level have?**

`DETAILED` reads every page of the index, so it takes a little while. That's fine on a
test server.

```sql
USE FragmentationDemo;
GO

SELECT
    ips.index_level,
    page_count = FORMAT(ips.page_count, 'N0'),
    record_count = FORMAT(ips.record_count, 'N0'),
    avg_record_size_in_bytes = CONVERT(decimal(7,1), ips.avg_record_size_in_bytes),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent)
FROM sys.dm_db_index_physical_stats
(
    DB_ID(),
    OBJECT_ID(N'dbo.clean'),
    1,
    NULL,
    'DETAILED'
) AS ips
ORDER BY
    ips.index_level DESC;
```

**2. Look at the page chain of the first few leaf pages.**

`sys.dm_db_database_page_allocations` is undocumented. It's fine for a test server and for
learning, but keep it away from production: it reads a lot.

```sql
SELECT TOP (5)
    page = dpa.allocated_page_page_id,
    previous_page = dpa.previous_page_page_id,
    next_page = dpa.next_page_page_id
FROM sys.dm_db_database_page_allocations
(
    DB_ID(),
    OBJECT_ID(N'dbo.clean'),
    1,
    NULL,
    'DETAILED'
) AS dpa
WHERE dpa.is_allocated = 1
AND   dpa.page_type = 1   /*data page*/
AND   dpa.page_level = 0  /*leaf level*/
ORDER BY
    dpa.allocated_page_page_id;
```

Then run query 2 again with `dbo.out_of_order` instead of `dbo.clean`, and compare.

## What you should see

Query 1, for `dbo.clean`, roughly:

| index_level | page_count | what it is |
| --- | --- | --- |
| 2 | 1 | the root |
| 1 | a few hundred | intermediate pages |
| 0 | about 130,600 | the leaf pages, with the 3,000,000 rows |

Leaf `page_density` is about 97%: the pages are full. The average record size is around
340 bytes, which is why about 23 rows fit on a page.

Query 2, for `dbo.clean`: each page's `next_page` is its own page number + 1, and
`previous_page` is its own page number − 1. The chain runs forward through the file:
neighbour after neighbour. A `0` means "no page": the first leaf page has no previous
page.

For `dbo.out_of_order`: each page's `next_page` is its own page number **− 1**. The chain
runs **backwards** through the file. The lowest page in the file holds the *highest* keys,
so its `next_page` is `0`: it's the last page in key order. Every single page is "out of order", yet the next
page is still right next door. Hold on to that thought; it's the twist in lessons 04 and
05.

## Check yourself

1. A table has 1,000,000 rows of about 400 bytes each, on full pages. About how many leaf
   pages does it have, and how many MB is that?
2. The same table is rebuilt with a fill factor of 50. What happens to the number of
   leaf pages, and to the memory needed to keep the whole table cached?
3. Why can a page whose next page is the page *before* it in the file still be read
   efficiently?

### Answers

1. About 8,060 / 400 ≈ 20 rows per page, so 1,000,000 / 20 = 50,000 pages.
   50,000 × 8 KB ≈ 390 MB.
2. Each page is left half full, so there are about twice as many pages: around 100,000,
   and about 780 MB of memory to cache it all. Same rows, double the cost.
3. Because the two pages are neighbours in the file. The distance is what matters for
   reading, not the direction. Lesson 05 shows read-ahead handling a fully backwards
   chain with no extra cost.
