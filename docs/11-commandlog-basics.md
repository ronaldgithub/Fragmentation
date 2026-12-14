# 11. What Ola's CommandLog already records

[Course index](README.md) · Previous: [10. What to do in real life](10-what-to-do-in-real-life.md) ·
Next: [12. dbo.IndexAnalysis](12-index-analysis-procedure.md)

## Goal

Ola Hallengren's Maintenance Solution logs what it does in `dbo.CommandLog`. In this
course it lives in `master`. After this lesson you can:

- read `dbo.CommandLog` and its `ExtendedInfo` XML;
- find what `IndexOptimize` did, and how long it took;
- name the **blind spots**: what the log can't tell you about your indexes.

## Drawing: how a run of IndexOptimize ends up in the log

```text
 SQL Agent job "IndexOptimize - USER_DATABASES"
        |
        v
 master.dbo.IndexOptimize            for every index:
        |                              1. sys.dm_db_index_physical_stats (LIMITED)
        |                              2. decide: nothing / reorganize / rebuild
        |                              3. if something: run it via dbo.CommandExecute
        v
 master.dbo.CommandExecute  -------->  master.dbo.CommandLog
                                       one row per command it RAN
```

Note **"per command it ran"**: an index that IndexOptimize decided to leave alone gets
**no row at all**. `empty_space` (0% fragmented) never shows up in the log.

## The table

| column | example | meaning |
| --- | --- | --- |
| `ID` | 1234 | identity |
| `DatabaseName`, `SchemaName`, `ObjectName` | `FragmentationDemo`, `dbo`, `empty_space` | what was worked on |
| `ObjectType` | `U` | `U` = table, `V` = indexed view |
| `IndexName`, `IndexType` | `empty_space_id`, `1` | index and its type (1 = clustered, 2 = nonclustered) |
| `StatisticsName` | | for `UPDATE_STATISTICS` rows |
| `PartitionNumber` | `NULL` | only filled in for partitioned indexes |
| `ExtendedInfo` | XML | extra facts, see below |
| `Command` | `ALTER INDEX ... REBUILD ...` | the exact command that ran |
| `CommandType` | `ALTER_INDEX` | what kind of command |
| `StartTime`, `EndTime` | | duration = `EndTime - StartTime` |
| `ErrorNumber`, `ErrorMessage` | | NULL when it worked |

Common `CommandType` values: `ALTER_INDEX`, `UPDATE_STATISTICS`, `BACKUP_DATABASE`,
`BACKUP_LOG`, `DBCC_CHECKDB`, `RESTORE_VERIFYONLY`. Lesson 12 adds our own:
`INDEX_ANALYSIS`.

## ExtendedInfo

For `ALTER_INDEX`, `ExtendedInfo` holds the two numbers the decision was based on:

```xml
<ExtendedInfo>
  <PageCount>188724</PageCount>
  <Fragmentation>0.0123</Fragmentation>
</ExtendedInfo>
```

To read a value out of the XML, use `.value()` with an XPath:

```sql
cl.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint')
```

Read it as: "in the XML, find the first `PageCount` element under `ExtendedInfo`, and give
it to me as a `bigint`".

## Try it

**1. The last 50 index commands, with their numbers and duration.**

```sql
USE master;
GO

SELECT TOP (50)
    cl.StartTime,
    duration_s = DATEDIFF(SECOND, cl.StartTime, cl.EndTime),
    cl.DatabaseName,
    cl.SchemaName,
    cl.ObjectName,
    cl.IndexName,
    page_count = cl.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
    fragmentation = CONVERT(decimal(5,1), cl.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'float')),
    action =
        CASE
            WHEN cl.Command LIKE N'%REORGANIZE%' THEN 'reorganize'
            WHEN cl.Command LIKE N'%REBUILD%' THEN 'rebuild'
        END,
    cl.ErrorNumber,
    cl.Command
FROM dbo.CommandLog AS cl
WHERE cl.CommandType = N'ALTER_INDEX'
ORDER BY
    cl.ID DESC;
```

If you did the targeted rebuild in lesson 10, `empty_space` is at the top.

**2. Where does index maintenance spend its time?**

```sql
SELECT TOP (20)
    cl.DatabaseName,
    cl.ObjectName,
    cl.IndexName,
    times_done = COUNT_BIG(*),
    total_minutes = SUM(DATEDIFF(SECOND, cl.StartTime, cl.EndTime)) / 60.0,
    avg_fragmentation_before =
        CONVERT(decimal(5,1), AVG(cl.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'float')))
FROM dbo.CommandLog AS cl
WHERE cl.CommandType = N'ALTER_INDEX'
AND   cl.StartTime >= DATEADD(DAY, -30, SYSDATETIME())
GROUP BY
    cl.DatabaseName,
    cl.ObjectName,
    cl.IndexName
ORDER BY
    total_minutes DESC;
```

An index that's rebuilt over and over, at high fragmentation each time, is probably one
with a random key. Ask whether those rebuilds help at all (lessons 05–08), or whether only
statistics would do.

**3. How long is history kept?**

```sql
SELECT
    oldest_row = MIN(cl.StartTime),
    newest_row = MAX(cl.StartTime),
    rows_ = COUNT_BIG(*)
FROM dbo.CommandLog AS cl;
```

The Maintenance Solution installs a job, **CommandLog Cleanup**, that deletes rows older
than 30 days by default. Keep that in mind when you want trends over months (lesson 13).

## What you should see

Query 1: rows with `CommandType = 'ALTER_INDEX'`, each with `PageCount` and
`Fragmentation`. For the `empty_space` rebuild from lesson 10, fragmentation is close to
**0**: it was rebuilt because we told it to, not because of that number.

## The blind spots

Compare what the log knows with what the course showed matters:

| what matters (lessons 05–08) | in CommandLog? |
| --- | --- |
| page count | yes, but only for indexes it acted on |
| logical fragmentation | yes, same |
| **page density** / wasted MB | **no**, `LIMITED` mode doesn't measure it |
| **distance** to the next page | **no** |
| how the index is **used** (scans or seeks?) | **no** |
| how much **memory** it takes | **no** |
| the indexes it **left alone** | **no rows at all** |
| what the index looked like **after** the rebuild | **no** |

With only this log, you can't answer the questions that matter: "which indexes waste the
most memory?", "did that rebuild help?", "is this index even scanned?". Lesson 12 fills
those gaps, in the same table, so everything is in one place.

## Check yourself

1. Why is there no `CommandLog` row for `empty_space` after a normal nightly
   IndexOptimize run?
2. What does `ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint')` return for a
   `BACKUP_DATABASE` row?
3. Why can't you tell from `CommandLog` whether a rebuild made things better?

### Answers

1. Its fragmentation is about 0%, below the 5% threshold, so IndexOptimize does nothing,
   and only commands that run are logged.
2. `NULL`: that row's `ExtendedInfo` has no `PageCount` element (or no XML at all).
3. It only logs the state **before** the command. Nothing measures the index after it.
