# 13. Reporting on CommandLog

[Course index](README.md) · Previous: [12. dbo.IndexAnalysis](12-index-analysis-procedure.md)

Script: [sql/commandlog_reports.sql](../sql/commandlog_reports.sql)

## Goal

Now `CommandLog` has both what IndexOptimize **did** and what each index **looked like**.
After this lesson you can answer, with queries:

- which indexes waste the most space and memory;
- which ones the nightly job never fixes;
- whether a rebuild helped;
- which rebuilds were probably a waste of time.

## Drawing: joining the two kinds of rows

Both kinds of rows name the index the same way: `DatabaseName`, `SchemaName`,
`ObjectName`, `IndexName`, `PartitionNumber`. Put them on a timeline for one index:

```text
 time --->

 INDEX_ANALYSIS   A1              A2                         A3
                  density 66%     density 66%                density 97%
                  distance 92k    distance 92k               distance 1
                                     |                        ^
 ALTER_INDEX                         +--- R1: REBUILD --------+
                                          fragmentation 99%

 "before" for R1 = the last analysis before it (A2), at most 2 days old
 "after"  for R1 = the first analysis after it (A3)
```

In SQL that's two `OUTER APPLY ... TOP (1)` subqueries: one looks backwards in time, one
forwards.

Two details make the join work:

- Both procedures leave `PartitionNumber` **NULL** for an index that isn't partitioned. So
  compare `ISNULL(PartitionNumber, 0)` on both sides.
- A heap has no index name. Compare `ISNULL(IndexName, N'')`.

## The reports

Open [sql/commandlog_reports.sql](../sql/commandlog_reports.sql) and run one report at a
time.

### Report 1: the latest analysis of every index

`ROW_NUMBER()` per index, newest first, keep row 1. All the useful `ExtendedInfo` elements
become columns. Sorted by `wasted_mb`: the top of the list is where space and memory go.

### Report 2: the blind spot

Indexes with low density that **IndexOptimize hasn't touched in the last 7 days**: the
`empty_space` tables of your servers.

```text
 latest analysis:  page_count >= 1,000
                   page_density < (fill factor, or 100) - 15     <- not on purpose
        AND NOT EXISTS an ALTER_INDEX row for it in the last 7 days
```

The fill factor check matters. An index rebuilt at FILLFACTOR 80 is *meant* to be about
80% full, so 78% is fine, and 60% isn't. The 15-point margin is a starting point; tune it.

### Report 3: before and after

Every `ALTER_INDEX` from the last 30 days, with density, page count and distance before
and after, and `mb_saved`. This answers "did the rebuild help?" with numbers.

For it to work you need an analysis shortly **before** the command (the job step from
lesson 12) and one **after** it (the next night's run).

### Report 4: commands that probably didn't help

`ALTER_INDEX` rows where the analysis just before said the pages were already full
(density ≥ 90%) **and** either:

- the next pages were close (distance ≤ 64 pages, needs `@PageDistance = 'Y'`): the
  `out_of_order` case; or
- the index isn't scanned at all, only seeks.

These are rebuilds triggered by the fragmentation number alone. Sorted by duration: the
top rows are where your maintenance window goes for nothing.

### Report 5: the history of one index

Every analysis and every command for one index, in time order. Fill in the four variables
at the top. With a few weeks of history you can see the typical sawtooth of an index with a
random key:

```text
 density
 100% |  *                    *                    *
      |   *                    *                    *
  80% |     *                    *                    *
      |        *                    *                    *
  67% |            * * * * *            * * * * *
      +------------------------------------------------------> time
         ^ rebuild             ^ rebuild            ^ rebuild
```

After each rebuild, page splits bring density back to about two-thirds (lesson 03).
If it's back down within a day or two, the rebuild buys very little. Then the better
questions are: does this index need a different key, or a fill factor that matches where it
ends up anyway, or just statistics updates?

### Report 6: errors

`INDEX_ANALYSIS` rows with an `ErrorNumber`. Usually locks, timeouts, or objects dropped
during the run.

## Try it: the whole course in one run

A complete loop on the demo database:

```sql
/*1. Fresh demo: run frogman_lamentation_setup.sql again.*/

/*2. Analyze before*/
EXECUTE master.dbo.IndexAnalysis
    @Databases = N'FragmentationDemo',
    @PageDistance = N'Y';

/*3. Normal IndexOptimize, logging on*/
EXECUTE master.dbo.IndexOptimize
    @Databases = N'FragmentationDemo',
    @LogToTable = N'Y';

/*4. Analyze after*/
EXECUTE master.dbo.IndexAnalysis
    @Databases = N'FragmentationDemo',
    @PageDistance = N'Y';
```

Then run reports 2, 3 and 4.

## What you should see

- **Report 2** lists `empty_space`, with about 485 MB wasted, and no `ALTER_INDEX` for it.
  The blind spot, found.
- **Report 3** shows the rebuilds of `out_of_order`, `random_order` and
  `random_order_page`:
  - `random_order`: density from about 66% to about 97%, distance from about 92,000 to 1,
    and about 450 MB saved. A rebuild that helped.
  - `out_of_order`: density 97% → 97%, distance 1 → 1, 0 MB saved. A rebuild that didn't.
- **Report 4** lists `out_of_order`: "pages full, next pages close".

```text
                 IndexOptimize alone          with IndexAnalysis
 out_of_order    rebuilt (100%)               rebuilt, and flagged as useless
 empty_space     invisible                    top of the blind-spot list
 random_order    rebuilt                      rebuilt, and shown to have helped
```

## Where to go from here

- Run `dbo.IndexAnalysis` on a test copy of a real database. Compare the "worst" indexes
  by fragmentation with the worst by `wasted_mb`. They're usually not the same list.
- Use Report 4 to argue for a higher fragmentation threshold, or statistics-only
  maintenance, on indexes that are only ever seeked.
- Use Report 2 to plan targeted rebuilds with `@Indexes` (lesson 10).
- And as the demo says: measure what costs you (reads, read sizes, memory) on your own
  hardware, before you believe anyone about it.

## Check yourself

1. Report 3 shows `density_before` as NULL for a rebuild. Name two possible reasons.
2. Why does Report 2 compare density with the fill factor instead of with a fixed 90%?
3. An index shows up in Report 4 every night. What would you change?

### Answers

1. There was no `INDEX_ANALYSIS` row for that index in the 2 days before the command (the
   analysis didn't run, or the index was below `@MinPageCount`). Or the analysis ran in
   `LIMITED` mode, which has no density. (An analysis that failed has an `ErrorNumber` and
   is skipped too.)
2. Because some indexes are deliberately rebuilt with a lower fill factor. Those are
   *supposed* to have free space, and shouldn't show up as a problem.
3. Stop rebuilding it on fragmentation. For example, exclude it from the fragmentation
   based run with `@Indexes = N'ALL_INDEXES, -Db.Schema.Table.Index'` and keep updating
   its statistics. The rebuild time goes back to your maintenance window.
