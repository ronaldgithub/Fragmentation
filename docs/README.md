# Fragmentation, Step by Step

A course for junior DBAs, built on the demo scripts in this repo and the video
[Fragmentation: What The DMV Says vs. What It Costs](https://www.youtube.com/watch?v=GRFTr1_AmFE)
by Erik Darling Data.

It also stands on the work of Paul Randal, who wrote the 5% and 30% fragmentation
thresholds most maintenance jobs use, and Jeff Moden, who questioned whether index
maintenance based on those numbers helps at all.

By the end you will know:

- how SQL Server stores an index on disk and in memory;
- the two different things people call "fragmentation", and which one costs you;
- why the number most maintenance jobs look at can be misleading;
- how to collect better index information and log it next to Ola Hallengren's
  maintenance history in `master.dbo.CommandLog`.

## How to use this course

1. Run [frogman_lamentation_setup.sql](../frogman_lamentation_setup.sql) once on a
   **test server** (it takes a few minutes and needs about 12 GB of disk).
2. Do the lessons in order. Each one has the same parts:

   | Part | What it is |
   | --- | --- |
   | Goal | What you will understand after this lesson |
   | Drawing | A picture of what is going on inside SQL Server |
   | Explanation | The why, in plain words |
   | Try it | SQL to run yourself |
   | What you should see | Numbers from the original test runs |
   | Check yourself | A few questions; answers are at the bottom |

3. Don't skip "Try it". Your numbers will differ from the ones in the lesson, and that
   is part of the lesson.

> **Test server only.** Several lessons clear the buffer pool with
> `DBCC DROPCLEANBUFFERS`. That slows down every database on the instance.

## Lessons

| # | Lesson | Demo part |
| --- | --- | --- |
| 01 | [Pages, extents and the B-tree](01-pages-extents-btree.md) | background |
| 02 | [Two kinds of fragmentation](02-two-kinds-of-fragmentation.md) | background |
| 03 | [How the setup breaks the tables](03-how-the-setup-breaks-tables.md) | setup |
| 04 | [What the DMV says](04-what-the-dmv-says.md) | Part 1 |
| 05 | [What it costs from disk](05-cost-from-disk.md) | Part 2 |
| 06 | [Distance to the next page](06-distance-to-next-page.md) | Part 3 |
| 07 | [Allocation order scans](07-allocation-order-scans.md) | Part 4 |
| 08 | [What it costs in memory](08-cost-in-memory.md) | Part 5 |
| 09 | [Does page compression help?](09-page-compression.md) | Part 6 |
| 10 | [What to do in real life](10-what-to-do-in-real-life.md) | wrap-up |
| 11 | [What Ola's CommandLog already records](11-commandlog-basics.md) | logging |
| 12 | [`dbo.IndexAnalysis`: logging better index information](12-index-analysis-procedure.md) | logging |
| 13 | [Reporting on CommandLog](13-reporting-on-commandlog.md) | logging |

Every drawing in the lessons has a figure label, like *Figure 1.1*. Click a drawing to open
it full size. Open [figures/index.html](figures/index.html) in a browser to see all 39 of
them together.

Lessons 11 to 13 need Ola Hallengren's
[Maintenance Solution](https://ola.hallengren.com/) installed in `master`, and use the
scripts in [sql/](../sql/).

## Glossary

| Term | Meaning |
| --- | --- |
| Page | The 8 KB unit SQL Server reads and writes. Every row lives on a page. |
| Extent | 8 pages in a row in the file, 64 KB. Space is handed out to tables in extents. |
| B-tree | The shape of an index: a root page, middle levels, and leaf pages at the bottom. |
| Leaf level | The bottom level of the index. For a clustered index, the leaf pages hold the rows themselves. |
| Page chain | Each leaf page points to the previous and the next page in key order. |
| Index order scan | Reading the leaf pages by following the page chain. |
| Allocation order scan | Reading the pages in the order they sit in the file, ignoring the page chain. |
| Logical fragmentation | How many leaf pages have a "next page" that is not also the next page in the file. `avg_fragmentation_in_percent`. |
| Page density | How full the pages are on average. `avg_page_space_used_in_percent`. Low density is sometimes called *physical* or *internal* fragmentation. |
| Page split | What happens when a row must go on a full page: SQL Server moves about half the rows to a new page. |
| Fill factor | How full a rebuild leaves each leaf page. 100 (or 0) means full. |
| Read-ahead | SQL Server reading pages it expects to need soon, in big reads of up to 512 KB. |
| Buffer pool | The memory where SQL Server keeps pages it has read. |
| DMV | Dynamic management view (or function): a `sys.dm_...` object that shows what's going on inside SQL Server. |
| CommandLog | The table where Ola Hallengren's Maintenance Solution logs every command it runs. |
