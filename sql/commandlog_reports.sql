/*
CommandLog reports

Queries over dbo.CommandLog that combine Ola
Hallengren's ALTER_INDEX rows with the INDEX_ANALYSIS
rows from dbo.IndexAnalysis. Run them one at a time.
Lesson 13 in docs/ walks through each one.

An index is identified by DatabaseName, SchemaName,
ObjectName, IndexName and PartitionNumber. Both
procedures leave PartitionNumber NULL for indexes
that aren't partitioned, and a heap has a NULL
IndexName, so the joins use ISNULL on both.

*/

USE master;
SET NOCOUNT ON;
GO


/*
Report 1: the latest analysis of every index

The most wasted space first.

*/
WITH
    analysis AS
(
    SELECT
        cl.ID,
        cl.DatabaseName,
        cl.SchemaName,
        cl.ObjectName,
        cl.IndexName,
        cl.PartitionNumber,
        cl.StartTime,
        cl.ExtendedInfo,
        n =
            ROW_NUMBER() OVER
            (
                PARTITION BY
                    cl.DatabaseName,
                    cl.SchemaName,
                    cl.ObjectName,
                    cl.IndexName,
                    cl.PartitionNumber
                ORDER BY
                    cl.StartTime DESC
            )
    FROM dbo.CommandLog AS cl
    WHERE cl.CommandType = N'INDEX_ANALYSIS'
    AND   cl.ErrorNumber IS NULL
)
SELECT
    a.StartTime,
    a.DatabaseName,
    a.SchemaName,
    a.ObjectName,
    a.IndexName,
    a.PartitionNumber,
    page_count = a.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
    fragmentation = a.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'decimal(5,1)'),
    page_density = a.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
    wasted_mb = a.ExtendedInfo.value('(/ExtendedInfo/WastedMB)[1]', 'decimal(19,1)'),
    buffer_pool_mb = a.ExtendedInfo.value('(/ExtendedInfo/BufferPoolMB)[1]', 'decimal(19,1)'),
    next_page_within_64_percent = a.ExtendedInfo.value('(/ExtendedInfo/NextPageWithin64Percent)[1]', 'decimal(5,1)'),
    avg_pages_to_next_page = a.ExtendedInfo.value('(/ExtendedInfo/AvgPagesToNextPage)[1]', 'bigint'),
    fill_factor = a.ExtendedInfo.value('(/ExtendedInfo/FillFactor)[1]', 'tinyint'),
    user_seeks = a.ExtendedInfo.value('(/ExtendedInfo/UserSeeks)[1]', 'bigint'),
    user_scans = a.ExtendedInfo.value('(/ExtendedInfo/UserScans)[1]', 'bigint'),
    user_updates = a.ExtendedInfo.value('(/ExtendedInfo/UserUpdates)[1]', 'bigint')
FROM analysis AS a
WHERE a.n = 1
ORDER BY
    wasted_mb DESC;
GO


/*
Report 2: the blind spot

Indexes with a lot of empty space that IndexOptimize
hasn't touched in the last 7 days. These are the
empty_space tables of your servers.

"Not on purpose" means the density is well below
what the fill factor asked for. A fill factor of 0
means 100.

*/
WITH
    analysis AS
(
    SELECT
        cl.DatabaseName,
        cl.SchemaName,
        cl.ObjectName,
        cl.IndexName,
        cl.PartitionNumber,
        cl.StartTime,
        page_count = cl.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
        fragmentation = cl.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'decimal(5,1)'),
        page_density = cl.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
        wasted_mb = cl.ExtendedInfo.value('(/ExtendedInfo/WastedMB)[1]', 'decimal(19,1)'),
        buffer_pool_mb = cl.ExtendedInfo.value('(/ExtendedInfo/BufferPoolMB)[1]', 'decimal(19,1)'),
        fill_factor = cl.ExtendedInfo.value('(/ExtendedInfo/FillFactor)[1]', 'tinyint'),
        n =
            ROW_NUMBER() OVER
            (
                PARTITION BY
                    cl.DatabaseName,
                    cl.SchemaName,
                    cl.ObjectName,
                    cl.IndexName,
                    cl.PartitionNumber
                ORDER BY
                    cl.StartTime DESC
            )
    FROM dbo.CommandLog AS cl
    WHERE cl.CommandType = N'INDEX_ANALYSIS'
    AND   cl.ErrorNumber IS NULL
)
SELECT
    a.DatabaseName,
    a.SchemaName,
    a.ObjectName,
    a.IndexName,
    a.PartitionNumber,
    a.page_count,
    a.fragmentation,
    a.page_density,
    target_density = ISNULL(NULLIF(a.fill_factor, 0), 100),
    a.wasted_mb,
    a.buffer_pool_mb,
    analyzed_at = a.StartTime
FROM analysis AS a
WHERE a.n = 1
AND   a.page_count >= 1000
AND   a.page_density < ISNULL(NULLIF(a.fill_factor, 0), 100) - 15
AND   NOT EXISTS
      (
          SELECT
              1/0
          FROM dbo.CommandLog AS io
          WHERE io.CommandType = N'ALTER_INDEX'
          AND   io.StartTime >= DATEADD(DAY, -7, SYSDATETIME())
          AND   io.DatabaseName = a.DatabaseName
          AND   io.SchemaName = a.SchemaName
          AND   io.ObjectName = a.ObjectName
          AND   ISNULL(io.IndexName, N'') = ISNULL(a.IndexName, N'')
          AND   ISNULL(io.PartitionNumber, 0) = ISNULL(a.PartitionNumber, 0)
      )
ORDER BY
    a.wasted_mb DESC;
GO


/*
Report 3: before and after every index command

For each ALTER_INDEX row from the last 30 days, the
analysis just before it and the first one after it.
Did density go up? Did the next pages move closer?

The analysis before must be at most 2 days old, so
it describes the index the command actually saw.

*/
SELECT
    io.StartTime,
    io.DatabaseName,
    io.SchemaName,
    io.ObjectName,
    io.IndexName,
    action =
        CASE
            WHEN io.Command LIKE N'%REORGANIZE%' THEN 'reorganize'
            WHEN io.Command LIKE N'%REBUILD%' THEN 'rebuild'
        END,
    duration_s = DATEDIFF(SECOND, io.StartTime, io.EndTime),
    fragmentation_seen = CONVERT(decimal(5,1), io.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'float')),
    density_before = b.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
    density_after = a.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
    pages_before = b.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
    pages_after = a.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
    mb_saved =
        CONVERT
        (
            decimal(19,1),
            (
                b.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint') -
                a.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint')
            ) / 128.0
        ),
    distance_before = b.ExtendedInfo.value('(/ExtendedInfo/AvgPagesToNextPage)[1]', 'bigint'),
    distance_after = a.ExtendedInfo.value('(/ExtendedInfo/AvgPagesToNextPage)[1]', 'bigint')
FROM dbo.CommandLog AS io
OUTER APPLY
(
    SELECT TOP (1)
        cl.ExtendedInfo
    FROM dbo.CommandLog AS cl
    WHERE cl.CommandType = N'INDEX_ANALYSIS'
    AND   cl.ErrorNumber IS NULL
    AND   cl.DatabaseName = io.DatabaseName
    AND   cl.SchemaName = io.SchemaName
    AND   cl.ObjectName = io.ObjectName
    AND   ISNULL(cl.IndexName, N'') = ISNULL(io.IndexName, N'')
    AND   ISNULL(cl.PartitionNumber, 0) = ISNULL(io.PartitionNumber, 0)
    AND   cl.StartTime < io.StartTime
    AND   cl.StartTime >= DATEADD(DAY, -2, io.StartTime)
    ORDER BY
        cl.StartTime DESC
) AS b
OUTER APPLY
(
    SELECT TOP (1)
        cl.ExtendedInfo
    FROM dbo.CommandLog AS cl
    WHERE cl.CommandType = N'INDEX_ANALYSIS'
    AND   cl.ErrorNumber IS NULL
    AND   cl.DatabaseName = io.DatabaseName
    AND   cl.SchemaName = io.SchemaName
    AND   cl.ObjectName = io.ObjectName
    AND   ISNULL(cl.IndexName, N'') = ISNULL(io.IndexName, N'')
    AND   ISNULL(cl.PartitionNumber, 0) = ISNULL(io.PartitionNumber, 0)
    AND   cl.StartTime > io.EndTime
    ORDER BY
        cl.StartTime ASC
) AS a
WHERE io.CommandType = N'ALTER_INDEX'
AND   io.StartTime >= DATEADD(DAY, -30, SYSDATETIME())
ORDER BY
    io.StartTime DESC;
GO


/*
Report 4: commands that probably didn't help

Index commands from the last 30 days where the
analysis just before said:
  * the pages were already full (density 90% or more), and
  * either the next pages were close (measured with
    @PageDistance = 'Y'), or the index isn't scanned
    at all (only seeks, which don't follow the chain).

That's the out_of_order case: a high fragmentation
number, and nothing to gain. Candidates for a higher
threshold, or for statistics updates only.

*/
SELECT
    io.StartTime,
    io.DatabaseName,
    io.SchemaName,
    io.ObjectName,
    io.IndexName,
    duration_s = DATEDIFF(SECOND, io.StartTime, io.EndTime),
    fragmentation_seen = CONVERT(decimal(5,1), io.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'float')),
    density_before = b.page_density,
    distance_before = b.avg_pages_to_next_page,
    b.user_scans,
    b.user_seeks,
    reason =
        CASE
            WHEN b.avg_pages_to_next_page <= 64
            THEN 'pages full, next pages close'
            ELSE 'pages full, index never scanned'
        END
FROM dbo.CommandLog AS io
CROSS APPLY
(
    SELECT TOP (1)
        page_density = cl.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
        avg_pages_to_next_page = cl.ExtendedInfo.value('(/ExtendedInfo/AvgPagesToNextPage)[1]', 'bigint'),
        user_scans = cl.ExtendedInfo.value('(/ExtendedInfo/UserScans)[1]', 'bigint'),
        user_seeks = cl.ExtendedInfo.value('(/ExtendedInfo/UserSeeks)[1]', 'bigint')
    FROM dbo.CommandLog AS cl
    WHERE cl.CommandType = N'INDEX_ANALYSIS'
    AND   cl.ErrorNumber IS NULL
    AND   cl.DatabaseName = io.DatabaseName
    AND   cl.SchemaName = io.SchemaName
    AND   cl.ObjectName = io.ObjectName
    AND   ISNULL(cl.IndexName, N'') = ISNULL(io.IndexName, N'')
    AND   ISNULL(cl.PartitionNumber, 0) = ISNULL(io.PartitionNumber, 0)
    AND   cl.StartTime < io.StartTime
    AND   cl.StartTime >= DATEADD(DAY, -2, io.StartTime)
    ORDER BY
        cl.StartTime DESC
) AS b
WHERE io.CommandType = N'ALTER_INDEX'
AND   io.StartTime >= DATEADD(DAY, -30, SYSDATETIME())
AND   b.page_density >= 90
AND
(
      b.avg_pages_to_next_page <= 64
   OR ISNULL(b.user_scans, 0) = 0
)
ORDER BY
    duration_s DESC;
GO


/*
Report 5: the history of one index

Change the four values below. Shows every analysis
and every index command for that index, in time
order, so you can see density drift down between
rebuilds.

*/
DECLARE
    @database_name sysname = N'FragmentationDemo',
    @schema_name sysname = N'dbo',
    @object_name sysname = N'random_order',
    @index_name sysname = N'random_order_id';

SELECT
    cl.StartTime,
    cl.CommandType,
    page_count = cl.ExtendedInfo.value('(/ExtendedInfo/PageCount)[1]', 'bigint'),
    fragmentation = CONVERT(decimal(5,1), cl.ExtendedInfo.value('(/ExtendedInfo/Fragmentation)[1]', 'float')),
    page_density = cl.ExtendedInfo.value('(/ExtendedInfo/PageDensity)[1]', 'decimal(5,1)'),
    wasted_mb = cl.ExtendedInfo.value('(/ExtendedInfo/WastedMB)[1]', 'decimal(19,1)'),
    avg_pages_to_next_page = cl.ExtendedInfo.value('(/ExtendedInfo/AvgPagesToNextPage)[1]', 'bigint'),
    leaf_allocations = cl.ExtendedInfo.value('(/ExtendedInfo/LeafAllocations)[1]', 'bigint'),
    duration_s = DATEDIFF(SECOND, cl.StartTime, cl.EndTime),
    cl.Command
FROM dbo.CommandLog AS cl
WHERE cl.CommandType IN (N'INDEX_ANALYSIS', N'ALTER_INDEX')
AND   cl.DatabaseName = @database_name
AND   cl.SchemaName = @schema_name
AND   cl.ObjectName = @object_name
AND   cl.IndexName = @index_name
ORDER BY
    cl.StartTime;
GO


/*
Report 6: did IndexAnalysis itself have problems?

*/
SELECT
    cl.StartTime,
    cl.DatabaseName,
    cl.SchemaName,
    cl.ObjectName,
    cl.IndexName,
    cl.ErrorNumber,
    cl.ErrorMessage
FROM dbo.CommandLog AS cl
WHERE cl.CommandType = N'INDEX_ANALYSIS'
AND   cl.ErrorNumber IS NOT NULL
ORDER BY
    cl.StartTime DESC;
GO
