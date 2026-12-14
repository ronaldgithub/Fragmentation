# 04. What the DMV says

[Course index](README.md) · Previous: [03. How the setup breaks the tables](03-how-the-setup-breaks-tables.md) ·
Next: [05. What it costs from disk](05-cost-from-disk.md)

Demo: **Part 1** of [frogman_lamentation.sql](../frogman_lamentation.sql).

## Goal

See the demo tables the way a maintenance job sees them, and predict what it would do.
After this lesson you can:

- read the output of `sys.dm_db_index_physical_stats`;
- explain what Ola Hallengren's `IndexOptimize` decides for each table, with its default
  settings;
- spot the two tables where that decision is questionable.

## Drawing: how a maintenance job decides

Most index maintenance, including Ola Hallengren's `IndexOptimize` with its defaults,
looks only at **page count** and **logical fragmentation**:

```text
                       +-----------------------+
 every index --------> | page_count < 1,000 ?  |--- yes --> skip (too small to matter)
                       +-----------------------+
                                  | no
                                  v
                       +-----------------------+
                       | fragmentation < 5% ?  |--- yes --> do nothing     (Low)
                       +-----------------------+
                                  | no
                                  v
                       +-----------------------+
                       | fragmentation < 30% ? |--- yes --> REORGANIZE     (Medium)
                       +-----------------------+
                                  | no
                                  v
                                REBUILD                      (High)
```

The numbers are Ola's defaults: `@MinNumberOfPages = 1000`,
`@FragmentationLevel1 = 5`, `@FragmentationLevel2 = 30`. With the default
`@FragmentationLow = NULL`, nothing happens below 5%. In Medium, the first action in the
list that's possible is used, normally a reorganize. In High, it rebuilds online if
possible, offline otherwise.

**Page density isn't in this picture.** It isn't even calculated: the scan mode is
`LIMITED`, which returns `NULL` for density (lesson 02).

## Try it

**1. Part 1 of the demo.**

```sql
USE FragmentationDemo;
GO

SELECT
    table_name = OBJECT_NAME(ips.object_id),
    page_count = FORMAT(ips.page_count, 'N0'),
    logical_fragmentation = CONVERT(decimal(5,1), ips.avg_fragmentation_in_percent),
    page_density = CONVERT(decimal(5,1), ips.avg_page_space_used_in_percent),
    ips.fragment_count,
    avg_fragment_size_in_pages = CONVERT(decimal(9,1), ips.avg_fragment_size_in_pages)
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
AND   ips.index_level = 0
ORDER BY
    ips.page_count;
```

This is the demo query with two extra columns. A **fragment** is a run of leaf pages that
are next to each other in the file *and* in key order. You might hope that fragment size
tells `out_of_order` and `random_order` apart. Look at what it says for both.

**2. Ask `IndexOptimize` what it would do, without doing it.**

With `@Execute = 'N'`, IndexOptimize prints the commands it would run, and runs nothing.
`@LogToTable = 'N'` keeps these test runs out of `CommandLog`.

```sql
EXECUTE master.dbo.IndexOptimize
    @Databases = N'FragmentationDemo',
    @FragmentationLow = NULL,
    @FragmentationMedium = N'INDEX_REORGANIZE,INDEX_REBUILD_ONLINE,INDEX_REBUILD_OFFLINE',
    @FragmentationHigh = N'INDEX_REBUILD_ONLINE,INDEX_REBUILD_OFFLINE',
    @FragmentationLevel1 = 5,
    @FragmentationLevel2 = 30,
    @MinNumberOfPages = 1000,
    @UpdateStatistics = NULL,
    @LogToTable = N'N',
    @Execute = N'N';
```

Look at the **Messages** tab. For each index it acts on, you see the page count, the
fragmentation, and the `ALTER INDEX` command.

## What you should see

Query 1, from the original test runs:

| table | pages | logical fragmentation | density |
| --- | --- | --- | --- |
| clean | 130,634 | 0.0% | 96.8% |
| out_of_order | 130,634 | 100.0% | 96.8% |
| empty_space | 188,724 | 0.0% | 67.2% |
| random_order | 189,548 | 99.2% | 66.5% |

`clean` and `empty_space` show a few large fragments. Expect `out_of_order` and
`random_order` to both show a huge number of tiny fragments. Fragments don't measure
distance either: a backwards neighbour ends a fragment just like a page a gigabyte away.

Query 2: IndexOptimize would rebuild **`out_of_order`**, **`random_order`** and
**`random_order_page`**. It would do nothing with `clean`, `clean_page`, and
**`empty_space`**.

```text
                         IndexOptimize says        what it actually costs (lessons 05-08)
 clean                   leave it                  nothing to fix
 out_of_order            REBUILD (100%!)           nothing to fix
 empty_space             leave it (0%)             455 MB wasted on disk and in memory
 random_order            REBUILD (99%)             slow cold scans, and 455 MB wasted
```

By the numbers, `out_of_order` is the worst index in the database and `empty_space` is
perfect. The next lessons measure what each table really costs, and it comes out almost
the other way around.

## Check yourself

1. Why does a maintenance job that uses `LIMITED` mode never act on low page density?
2. An index has 800 pages and 95% fragmentation. What does IndexOptimize do with it by
   default, and why is that reasonable?
3. Is rebuilding `random_order` a good idea? What does the rebuild fix?

### Answers

1. `LIMITED` doesn't read the leaf pages, so density comes back `NULL`. The decision can
   only use fragmentation and page count.
2. Nothing: it's below `@MinNumberOfPages = 1000`. 800 pages is about 6 MB; even read
   badly, it's cheap.
3. Yes. A rebuild writes all pages full (at the fill factor) and in order, so it fixes
   **both** the scattering and the empty space. The job gets this one right, but only
   because of fragmentation. If `random_order` had been in order but still two-thirds
   full, like `empty_space`, the job would leave it alone.
