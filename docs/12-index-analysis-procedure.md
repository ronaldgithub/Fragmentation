# 12. `dbo.IndexAnalysis`: logging better index information

[Course index](README.md) · Previous: [11. What Ola's CommandLog already records](11-commandlog-basics.md) ·
Next: [13. Reporting on CommandLog](13-reporting-on-commandlog.md)

Script: [sql/index_analysis.sql](../sql/index_analysis.sql)

## Goal

Fill the blind spots from lesson 11. After this lesson you can:

- install and run `dbo.IndexAnalysis`;
- explain where each number it logs comes from, and what it costs to collect;
- schedule it next to `IndexOptimize`.

## Drawing: where it fits

```text
 SQL Agent job "IndexOptimize - USER_DATABASES"

   step 1: master.dbo.IndexAnalysis   ---->  CommandLog rows  CommandType = INDEX_ANALYSIS
           (every index, even the ones                         ExtendedInfo = density, wasted MB,
            nobody will touch)                                 memory, usage, distance ...

   step 2: master.dbo.IndexOptimize   ---->  CommandLog rows  CommandType = ALTER_INDEX
           (unchanged)                                         ExtendedInfo = page count, fragmentation

                         same table, same index columns
                         -> join them in lesson 13
```

Ola's procedures aren't changed. When you upgrade the Maintenance Solution, nothing breaks.
Our rows use their own `CommandType`, so Ola's own reports and the cleanup job just see
some extra rows.

## What it collects, and from where

| ExtendedInfo element | source | what it tells you | cost |
| --- | --- | --- | --- |
| `PageCount`, `Fragmentation` | `sys.dm_db_index_physical_stats` | what IndexOptimize sees | depends on `@Mode` |
| `PageDensity`, `WastedMB` | same, `SAMPLED` or `DETAILED` | lesson 02, 08: the empty space | depends on `@Mode` |
| `RecordCount`, `AvgRecordSize`, `FragmentCount` | same | rows, row size, fragments | |
| `FillFactor`, `DataCompression`, `PartitionCount` | catalog views | was the empty space on purpose? | free |
| `BufferPoolMB` | `sys.dm_os_buffer_descriptors` | lesson 08: memory it takes now | one pass per database |
| `UserSeeks`, `UserScans`, `UserLookups`, `UserUpdates`, `LastUserScan` | `sys.dm_db_index_usage_stats` | lesson 10: is it scanned at all? | free |
| `LeafAllocations`, `RangeScans`, `SingletonLookups` | `sys.dm_db_index_operational_stats` | lesson 03: page splits and new pages | cheap |
| `NextPageCount`, `NextPageWithin64Pages`, `NextPageWithin64Percent`, `AvgPagesToNextPage` | `sys.dm_db_database_page_allocations` | lesson 06: distance | **reads every page** |
| `SqlServerStartTime` | `sys.dm_os_sys_info` | when the usage counters started at zero | free |

`WastedMB` is `PageCount × (1 − PageDensity / 100) / 128`: how many MB the empty space adds
up to. For `empty_space` in the demo that's about 485 MB of free space inside its pages.
Compared with `clean`, which is about 3% empty too, the difference is the 455 MB from
lesson 08.

The usage and operational counters **reset when SQL Server restarts**. "0 scans" one day
after a restart means something different from "0 scans" after three months. That's why
`SqlServerStartTime` is logged with every row.

## Drawing: how the procedure works

```text
 @Databases = 'USER_DATABASES, -Archive%'
        |
        v
 1. which databases?      sys.databases: online, not a snapshot, not tempdb,
                          matches the list, not excluded
        |
        v
 2. per database (cheap)  sys.indexes + sys.partitions + sys.dm_db_partition_stats
                          -> every rowstore index partition with >= @MinPageCount pages
                          + usage stats
                          + buffer pool pages (if @BufferPool = 'Y')
        |
        v
 3. per index partition   start time
    (reads pages)         sys.dm_db_index_physical_stats (@Mode)
                          sys.dm_db_index_operational_stats
                          sys.dm_db_database_page_allocations (if @PageDistance = 'Y')
                          end time, error number and message if something failed
                          -> one INSERT into dbo.CommandLog (if @LogToTable = 'Y')
        |
        v
 4. return everything as a result set
```

Step 3 handles each index on its own, with `TRY ... CATCH`. If one index fails (it was
dropped during the run, a lock timeout, ...) that row gets an `ErrorNumber` and
`ErrorMessage`, just like a failed IndexOptimize command, and the procedure goes on.

## The parameters

| parameter | default | meaning |
| --- | --- | --- |
| `@Databases` | (required) | `USER_DATABASES`, `SYSTEM_DATABASES`, `ALL_DATABASES`, names, `%` wildcards, and `-name` to exclude, comma separated. Like Ola's, but simpler. |
| `@MinPageCount` | 1000 | skip index partitions with fewer in-row pages; same idea as Ola's `@MinNumberOfPages` |
| `@Mode` | `SAMPLED` | `LIMITED` (no density!), `SAMPLED` or `DETAILED` |
| `@PageDistance` | `N` | `Y` also measures distance to the next page. Undocumented function, reads every page. |
| `@BufferPool` | `Y` | `N` skips the memory measurement. Worth it on servers with a lot of memory: it walks the whole buffer pool once per database. |
| `@LogToTable` | `Y` | `N` only returns the result set, nothing is logged |

## Try it

**1. Install.**

Open [sql/index_analysis.sql](../sql/index_analysis.sql) and run it. It creates
`dbo.IndexAnalysis` in `master`, next to `dbo.CommandLog`.

**2. A dry run, nothing logged, with distance.**

```sql
EXECUTE master.dbo.IndexAnalysis
    @Databases = N'FragmentationDemo',
    @PageDistance = N'Y',
    @LogToTable = N'N';
```

**3. Log it for real.**

```sql
EXECUTE master.dbo.IndexAnalysis
    @Databases = N'FragmentationDemo',
    @PageDistance = N'Y';
```

**4. Look at the rows.**

```sql
SELECT TOP (10)
    cl.ID,
    cl.ObjectName,
    cl.IndexName,
    cl.CommandType,
    cl.StartTime,
    cl.EndTime,
    cl.ExtendedInfo
FROM master.dbo.CommandLog AS cl
WHERE cl.CommandType = N'INDEX_ANALYSIS'
ORDER BY
    cl.ID DESC;
```

Click an `ExtendedInfo` value in SSMS to open the XML.

## What you should see

Result set from step 2 (rounded; `comments_source` also shows up, it's a normal table):

| object_name | fragmentation | page_density | wasted_mb | avg_pages_to_next_page |
| --- | --- | --- | --- | --- |
| clean | 0 | ~97 | ~33 | 1 |
| out_of_order | 100 | ~97 | ~33 | 1 |
| empty_space | 0 | ~67 | ~485 | 1 |
| random_order | ~99 | ~67 | ~500 | ~92,000 |
| clean_page | 0 | ~98 | small | 1 |
| random_order_page | ~99 | ~68 | ~245 | large |

If you rebuilt `empty_space` in lesson 10, it now looks like `clean`.

Now the numbers tell the true story of the course in one row each:

- `out_of_order`: 100% fragmented, full pages, distance 1. **Nothing to fix.**
- `empty_space`: 0% fragmented, but about 485 MB of empty space. **Fix it** (and it's the
  one IndexOptimize skips).
- `random_order`: both problems.

An `ExtendedInfo` value looks like this:

```xml
<ExtendedInfo>
  <PageCount>189548</PageCount>
  <Fragmentation>99.2</Fragmentation>
  <PageDensity>66.5</PageDensity>
  <WastedMB>496.0</WastedMB>
  <RecordCount>3000000</RecordCount>
  <AvgRecordSize>340.1</AvgRecordSize>
  <FragmentCount>189000</FragmentCount>
  <Mode>SAMPLED</Mode>
  <FillFactor>0</FillFactor>
  <DataCompression>NONE</DataCompression>
  <PartitionCount>1</PartitionCount>
  <BufferPoolMB>0.0</BufferPoolMB>
  <UserSeeks>0</UserSeeks>
  <UserScans>12</UserScans>
  ...
  <NextPageWithin64Percent>0.1</NextPageWithin64Percent>
  <AvgPagesToNextPage>92608</AvgPagesToNextPage>
  <SqlServerStartTime>2026-12-14T08:00:00</SqlServerStartTime>
</ExtendedInfo>
```

(Example values. Elements that are NULL are left out of the XML.)

## Scheduling it

A reasonable start:

| when | how | why |
| --- | --- | --- |
| nightly or weekly, before IndexOptimize | `@Mode = 'SAMPLED'`, `@PageDistance = 'N'` | density, memory and usage for every index, cheap enough for most servers |
| monthly, or on demand, for a few databases | `@PageDistance = 'Y'` | distance reads every page. Not something to run on all of production every night. |

As a job step before IndexOptimize:

```sql
EXECUTE master.dbo.IndexAnalysis
    @Databases = N'USER_DATABASES',
    @Mode = N'SAMPLED';
```

Start with a single database, and look at how long the run takes (`EndTime - StartTime`
of the rows) before you schedule it everywhere. `SAMPLED` reads about 1% of each big
index, but on a multi-terabyte server that is still a lot of reading.

### Keep the history longer

The **CommandLog Cleanup** job deletes everything older than 30 days. For trends in
lesson 13, you may want to keep `INDEX_ANALYSIS` rows longer. That's a change to the **job
step**, not to Ola's code. For example:

```sql
DELETE FROM dbo.CommandLog
WHERE StartTime < DATEADD(DAY, -30, GETDATE())
AND   CommandType NOT IN (N'INDEX_ANALYSIS', N'ALTER_INDEX');

DELETE FROM dbo.CommandLog
WHERE StartTime < DATEADD(DAY, -365, GETDATE())
AND   CommandType IN (N'INDEX_ANALYSIS', N'ALTER_INDEX');
```

Keep an eye on the size of `CommandLog`: one row per index per run adds up.

## Check yourself

1. Why does `dbo.IndexAnalysis` log to its own `CommandType` instead of changing what
   IndexOptimize logs?
2. You run it with `@Mode = 'LIMITED'`. Which elements are missing from `ExtendedInfo`, and
   why?
3. An index shows `UserScans = 0`. Can you conclude that nobody scans it?

### Answers

1. So Ola's code stays untouched and upgrades stay safe, and so the analysis covers
   **every** index, including the ones IndexOptimize leaves alone.
2. `PageDensity` and `WastedMB`. `LIMITED` doesn't read leaf pages, so density is `NULL`,
   and NULL elements are left out.
3. Only since the last restart (`SqlServerStartTime`), and only for this replica. After a
   restart yesterday, or for an index scanned by a monthly report, 0 means little. Look at
   it over time, in several runs.
