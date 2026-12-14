/*
dbo.IndexAnalysis

Collects the index facts that the fragmentation demo
showed actually matter, and logs one row per index
to dbo.CommandLog, next to the rows that Ola
Hallengren's IndexOptimize writes.

CommandType is INDEX_ANALYSIS. The facts go in the
ExtendedInfo XML:

  from sys.dm_db_index_physical_stats
    PageCount, Fragmentation, PageDensity, WastedMB,
    RecordCount, AvgRecordSize, FragmentCount, Mode
  from the catalog
    FillFactor, DataCompression, PartitionCount
  from sys.dm_os_buffer_descriptors (@BufferPool = 'Y')
    BufferPoolMB
  from sys.dm_db_index_usage_stats
    UserSeeks, UserScans, UserLookups, UserUpdates,
    LastUserScan
  from sys.dm_db_index_operational_stats
    LeafAllocations, RangeScans, SingletonLookups
  from sys.dm_db_database_page_allocations
  (@PageDistance = 'Y', undocumented, reads every page)
    NextPageCount, NextPageWithin64Pages,
    NextPageWithin64Percent, AvgPagesToNextPage
  and SqlServerStartTime, because the usage and
  operational counters start from zero at a restart.

Install it in the same database as dbo.CommandLog,
which is master in this course. Ola's procedures are
not changed.

Needs SQL Server 2016 SP1 or later, VIEW SERVER STATE,
and access to every database you analyze. sysadmin is
the simple answer.

Examples:

  EXECUTE dbo.IndexAnalysis
      @Databases = N'FragmentationDemo';

  EXECUTE dbo.IndexAnalysis
      @Databases = N'FragmentationDemo',
      @PageDistance = N'Y',
      @LogToTable = N'N';

  EXECUTE dbo.IndexAnalysis
      @Databases = N'USER_DATABASES, -Archive%',
      @MinPageCount = 10000;

*/

USE master;
GO

CREATE OR ALTER PROCEDURE
    dbo.IndexAnalysis
(
    @Databases nvarchar(max) = NULL, /*USER_DATABASES, SYSTEM_DATABASES, ALL_DATABASES, names, % wildcards, -name to exclude; comma separated*/
    @MinPageCount bigint = 1000, /*skip partitions with fewer in-row pages*/
    @Mode nvarchar(10) = N'SAMPLED', /*LIMITED, SAMPLED or DETAILED, passed to sys.dm_db_index_physical_stats*/
    @PageDistance nvarchar(1) = N'N', /*Y = also measure the distance to the next page; reads every page*/
    @BufferPool nvarchar(1) = N'Y', /*Y = also measure memory use; scans sys.dm_os_buffer_descriptors once per database*/
    @LogToTable nvarchar(1) = N'Y' /*Y = insert into dbo.CommandLog; the results are always returned*/
)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE
        @sql nvarchar(max) = N'',
        @exec nvarchar(300),
        @database_name sysname,
        @id integer,
        @object_id integer,
        @index_id integer,
        @partition_number integer,
        @partition_id bigint,
        @start_time datetime2(7),
        @sqlserver_start_time datetime2(7),
        @error_number integer,
        @error_message nvarchar(2048),
        @databases_text nvarchar(2048) = LEFT(@Databases, 2048);

    /*Check the parameters*/
    IF @Databases IS NULL
    OR LTRIM(RTRIM(@Databases)) = N''
    BEGIN
        RAISERROR('@Databases is required, for example N''USER_DATABASES''.', 16, 1) WITH NOWAIT;
        RETURN;
    END;

    IF @Mode NOT IN (N'LIMITED', N'SAMPLED', N'DETAILED')
    OR @Mode IS NULL
    BEGIN
        RAISERROR('@Mode must be LIMITED, SAMPLED or DETAILED.', 16, 1) WITH NOWAIT;
        RETURN;
    END;

    IF ISNULL(@PageDistance, N'') NOT IN (N'Y', N'N')
    OR ISNULL(@BufferPool, N'') NOT IN (N'Y', N'N')
    OR ISNULL(@LogToTable, N'') NOT IN (N'Y', N'N')
    BEGIN
        RAISERROR('@PageDistance, @BufferPool and @LogToTable must be Y or N.', 16, 1) WITH NOWAIT;
        RETURN;
    END;

    IF @MinPageCount IS NULL
    OR @MinPageCount < 0
    BEGIN
        RAISERROR('@MinPageCount must be 0 or more.', 16, 1) WITH NOWAIT;
        RETURN;
    END;

    IF @LogToTable = N'Y'
    AND OBJECT_ID(N'dbo.CommandLog', N'U') IS NULL
    BEGIN
        RAISERROR('dbo.CommandLog does not exist in this database. Install Ola Hallengren''s MaintenanceSolution.sql, or use @LogToTable = N''N''.', 16, 1) WITH NOWAIT;
        RETURN;
    END;

    SELECT
        @sqlserver_start_time = osi.sqlserver_start_time
    FROM sys.dm_os_sys_info AS osi;

    /*Which databases*/
    CREATE TABLE
        #items
    (
        item nvarchar(300) NOT NULL
    );

    INSERT INTO
        #items
    (
        item
    )
    SELECT
        item = LTRIM(RTRIM(ss.value))
    FROM STRING_SPLIT(@Databases, N',') AS ss
    WHERE LTRIM(RTRIM(ss.value)) <> N'';

    CREATE TABLE
        #databases
    (
        database_name sysname NOT NULL PRIMARY KEY
    );

    INSERT INTO
        #databases
    (
        database_name
    )
    SELECT
        d.name
    FROM sys.databases AS d
    WHERE d.state = 0 /*ONLINE*/
    AND   d.source_database_id IS NULL /*not a snapshot*/
    AND   d.name <> N'tempdb'
    AND   HAS_DBACCESS(d.name) = 1
    AND   EXISTS
          (
              SELECT
                  1/0
              FROM #items AS i
              WHERE (i.item = N'ALL_DATABASES')
              OR    (i.item = N'USER_DATABASES' AND d.database_id > 4)
              OR    (i.item = N'SYSTEM_DATABASES' AND d.database_id <= 4)
              OR    (i.item NOT LIKE N'-%' AND d.name LIKE i.item)
          )
    AND   NOT EXISTS
          (
              SELECT
                  1/0
              FROM #items AS i
              WHERE i.item LIKE N'-%'
              AND   d.name LIKE SUBSTRING(i.item, 2, 300)
          );

    IF NOT EXISTS (SELECT 1/0 FROM #databases)
    BEGIN
        RAISERROR('No online databases match @Databases = %s.', 16, 1, @databases_text) WITH NOWAIT;
        RETURN;
    END;

    /*One row per index partition*/
    CREATE TABLE
        #indexes
    (
        id integer IDENTITY NOT NULL PRIMARY KEY,
        database_name sysname NOT NULL,
        schema_name sysname NOT NULL,
        object_id integer NOT NULL,
        object_name sysname NOT NULL,
        object_type char(2) NOT NULL,
        index_id integer NOT NULL,
        index_name sysname NULL,
        index_type tinyint NOT NULL,
        partition_number integer NOT NULL,
        partition_id bigint NOT NULL,
        partition_count integer NOT NULL,
        fill_factor tinyint NOT NULL,
        data_compression nvarchar(60) NULL,
        /*physical stats*/
        page_count bigint NULL,
        fragmentation float NULL,
        page_density float NULL,
        record_count bigint NULL,
        avg_record_size float NULL,
        fragment_count bigint NULL,
        /*memory*/
        buffer_pool_pages bigint NULL,
        /*usage, since the last restart*/
        user_seeks bigint NULL,
        user_scans bigint NULL,
        user_lookups bigint NULL,
        user_updates bigint NULL,
        last_user_scan datetime NULL,
        /*operational stats, since the metadata was cached*/
        leaf_allocations bigint NULL,
        range_scans bigint NULL,
        singleton_lookups bigint NULL,
        /*page distance*/
        next_page_count bigint NULL,
        next_page_within_64 bigint NULL,
        avg_pages_to_next_page bigint NULL,
        /*logging*/
        command nvarchar(max) NULL,
        start_time datetime2(7) NULL,
        end_time datetime2(7) NULL,
        error_number integer NULL,
        error_message nvarchar(max) NULL
    );

    /*
    Step 1, per database: find the index partitions
    that are big enough, with their usage stats, and
    optionally how much of each is in memory. All of
    this is cheap: no index pages are read.
    */
    DECLARE
        database_cursor CURSOR LOCAL FAST_FORWARD
    FOR
    SELECT
        d.database_name
    FROM #databases AS d
    ORDER BY
        d.database_name;

    OPEN database_cursor;

    FETCH NEXT
    FROM database_cursor
    INTO @database_name;

    WHILE @@FETCH_STATUS = 0
    BEGIN
        SELECT
            @exec = QUOTENAME(@database_name) + N'.sys.sp_executesql';

        SELECT
            @sql = N'
INSERT INTO
    #indexes
(
    database_name,
    schema_name,
    object_id,
    object_name,
    object_type,
    index_id,
    index_name,
    index_type,
    partition_number,
    partition_id,
    partition_count,
    fill_factor,
    data_compression,
    user_seeks,
    user_scans,
    user_lookups,
    user_updates,
    last_user_scan
)
SELECT
    database_name = DB_NAME(),
    schema_name = s.name,
    object_id = o.object_id,
    object_name = o.name,
    object_type = RTRIM(o.type),
    index_id = i.index_id,
    index_name = i.name,
    index_type = i.type,
    partition_number = p.partition_number,
    partition_id = p.partition_id,
    partition_count = pc.partition_count,
    fill_factor = i.fill_factor,
    data_compression = p.data_compression_desc,
    user_seeks = ius.user_seeks,
    user_scans = ius.user_scans,
    user_lookups = ius.user_lookups,
    user_updates = ius.user_updates,
    last_user_scan = ius.last_user_scan
FROM sys.indexes AS i
JOIN sys.objects AS o
  ON o.object_id = i.object_id
JOIN sys.schemas AS s
  ON s.schema_id = o.schema_id
JOIN sys.partitions AS p
  ON  p.object_id = i.object_id
  AND p.index_id = i.index_id
JOIN sys.dm_db_partition_stats AS ps
  ON ps.partition_id = p.partition_id
CROSS APPLY
(
    SELECT
        partition_count = COUNT_BIG(*)
    FROM sys.partitions AS p2
    WHERE p2.object_id = i.object_id
    AND   p2.index_id = i.index_id
) AS pc
LEFT JOIN sys.dm_db_index_usage_stats AS ius
  ON  ius.database_id = DB_ID()
  AND ius.object_id = i.object_id
  AND ius.index_id = i.index_id
WHERE o.type IN (''U'', ''V'')
AND   o.is_ms_shipped = 0
AND   i.type IN (0, 1, 2) /*heap, clustered, nonclustered rowstore*/
AND   i.is_disabled = 0
AND   i.is_hypothetical = 0
AND   ps.in_row_used_page_count >= @MinPageCount;';

        BEGIN TRY
            EXECUTE @exec
                @sql,
                N'@MinPageCount bigint',
                @MinPageCount;

            IF @BufferPool = N'Y'
            BEGIN
                SELECT
                    @sql = N'
UPDATE
    x
SET
    x.buffer_pool_pages = ISNULL(bp.pages, 0)
FROM #indexes AS x
LEFT JOIN
(
    SELECT
        p.partition_id,
        pages = COUNT_BIG(*)
    FROM sys.dm_os_buffer_descriptors AS bd
    JOIN sys.allocation_units AS au
      ON au.allocation_unit_id = bd.allocation_unit_id
    JOIN sys.partitions AS p
      ON  au.container_id = p.hobt_id
      AND au.type = 1 /*IN_ROW_DATA*/
    WHERE bd.database_id = DB_ID()
    GROUP BY
        p.partition_id
) AS bp
  ON bp.partition_id = x.partition_id
WHERE x.database_name = DB_NAME();';

                EXECUTE @exec
                    @sql;
            END;
        END TRY
        BEGIN CATCH
            SELECT
                @error_message = ERROR_MESSAGE();

            RAISERROR('Skipped database %s: %s', 10, 1, @database_name, @error_message) WITH NOWAIT;
        END CATCH;

        FETCH NEXT
        FROM database_cursor
        INTO @database_name;
    END;

    CLOSE database_cursor;
    DEALLOCATE database_cursor;

    /*
    Step 2, per index partition: physical stats,
    operational stats, and optionally page distance.
    This is the part that reads index pages. Each one
    gets its own start and end time and error handling,
    like the rows IndexOptimize logs.
    */
    DECLARE
        index_cursor CURSOR LOCAL FAST_FORWARD
    FOR
    SELECT
        x.id,
        x.database_name,
        x.object_id,
        x.index_id,
        x.partition_number,
        x.partition_id
    FROM #indexes AS x
    ORDER BY
        x.database_name,
        x.schema_name,
        x.object_name,
        x.index_id,
        x.partition_number;

    OPEN index_cursor;

    FETCH NEXT
    FROM index_cursor
    INTO
        @id,
        @database_name,
        @object_id,
        @index_id,
        @partition_number,
        @partition_id;

    WHILE @@FETCH_STATUS = 0
    BEGIN
        SELECT
            @exec = QUOTENAME(@database_name) + N'.sys.sp_executesql',
            @start_time = SYSDATETIME(),
            @error_number = NULL,
            @error_message = NULL;

        SELECT
            @sql = N'
UPDATE
    x
SET
    x.page_count = ips.page_count,
    x.fragmentation = ips.avg_fragmentation_in_percent,
    x.page_density = ips.avg_page_space_used_in_percent,
    x.record_count = ips.record_count,
    x.avg_record_size = ips.avg_record_size_in_bytes,
    x.fragment_count = ips.fragment_count
FROM #indexes AS x
CROSS JOIN sys.dm_db_index_physical_stats
(
    DB_ID(),
    @object_id,
    @index_id,
    @partition_number,
    @Mode
) AS ips
WHERE x.id = @id
AND   ips.index_level = 0
AND   ips.alloc_unit_type_desc = N''IN_ROW_DATA'';

UPDATE
    x
SET
    x.leaf_allocations = ios.leaf_allocation_count,
    x.range_scans = ios.range_scan_count,
    x.singleton_lookups = ios.singleton_lookup_count
FROM #indexes AS x
CROSS JOIN sys.dm_db_index_operational_stats
(
    DB_ID(),
    @object_id,
    @index_id,
    @partition_number
) AS ios
WHERE x.id = @id;

IF @PageDistance = N''Y''
AND @index_id > 0 /*a heap has no page chain*/
BEGIN
    UPDATE
        x
    SET
        x.next_page_count = d.next_page_count,
        x.next_page_within_64 = d.next_page_within_64,
        x.avg_pages_to_next_page = d.avg_pages_to_next_page
    FROM #indexes AS x
    CROSS JOIN
    (
        SELECT
            next_page_count = COUNT_BIG(*),
            next_page_within_64 =
                SUM
                (
                    CASE
                        WHEN dpa.next_page_file_id = dpa.allocated_page_file_id
                        AND  ABS(CONVERT(bigint, dpa.next_page_page_id) - dpa.allocated_page_page_id) <= 64
                        THEN 1
                        ELSE 0
                    END
                ),
            avg_pages_to_next_page =
                AVG
                (
                    CASE
                        WHEN dpa.next_page_file_id = dpa.allocated_page_file_id
                        THEN ABS(CONVERT(bigint, dpa.next_page_page_id) - dpa.allocated_page_page_id)
                    END
                )
        FROM sys.dm_db_database_page_allocations
        (
            DB_ID(),
            @object_id,
            @index_id,
            NULL,
            ''DETAILED''
        ) AS dpa
        WHERE dpa.allocation_unit_id IN
              (
                  SELECT
                      au.allocation_unit_id
                  FROM sys.partitions AS p
                  JOIN sys.allocation_units AS au
                    ON  au.container_id = p.hobt_id
                    AND au.type = 1 /*IN_ROW_DATA*/
                  WHERE p.partition_id = @partition_id
              )
        AND   dpa.is_allocated = 1
        AND   dpa.page_type IN (1, 2) /*data page, index page*/
        AND   dpa.page_level = 0
        AND   dpa.next_page_page_id > 0 /*the last page has no next page*/
    ) AS d
    WHERE x.id = @id;
END;';

        BEGIN TRY
            EXECUTE @exec
                @sql,
                N'@id integer, @object_id integer, @index_id integer, @partition_number integer, @partition_id bigint, @Mode nvarchar(10), @PageDistance nvarchar(1)',
                @id,
                @object_id,
                @index_id,
                @partition_number,
                @partition_id,
                @Mode,
                @PageDistance;
        END TRY
        BEGIN CATCH
            SELECT
                @error_number = ERROR_NUMBER(),
                @error_message = ERROR_MESSAGE();
        END CATCH;

        UPDATE
            x
        SET
            x.command =
                N'sys.dm_db_index_physical_stats(DB_ID(N''' + REPLACE(x.database_name, N'''', N'''''') + N'''), ' +
                N'OBJECT_ID(N''' + REPLACE(QUOTENAME(x.schema_name) + N'.' + QUOTENAME(x.object_name), N'''', N'''''') + N'''), ' +
                CONVERT(nvarchar(11), x.index_id) + N', ' +
                CONVERT(nvarchar(11), x.partition_number) + N', ''' + @Mode + N''')' +
                CASE
                    WHEN @PageDistance = N'Y'
                    AND  x.index_id > 0
                    THEN N' + sys.dm_db_database_page_allocations(DETAILED)'
                    ELSE N''
                END,
            x.start_time = @start_time,
            x.end_time = SYSDATETIME(),
            x.error_number = @error_number,
            x.error_message = @error_message
        FROM #indexes AS x
        WHERE x.id = @id;

        IF @LogToTable = N'Y'
        BEGIN
            INSERT INTO
                dbo.CommandLog
            (
                DatabaseName,
                SchemaName,
                ObjectName,
                ObjectType,
                IndexName,
                IndexType,
                PartitionNumber,
                ExtendedInfo,
                Command,
                CommandType,
                StartTime,
                EndTime,
                ErrorNumber,
                ErrorMessage
            )
            SELECT
                x.database_name,
                x.schema_name,
                x.object_name,
                x.object_type,
                x.index_name,
                x.index_type,
                /*like IndexOptimize: only for partitioned indexes*/
                PartitionNumber =
                    CASE
                        WHEN x.partition_count > 1
                        THEN x.partition_number
                    END,
                ExtendedInfo =
                (
                    SELECT
                        PageCount = x.page_count,
                        Fragmentation = CONVERT(decimal(5,1), x.fragmentation),
                        PageDensity = CONVERT(decimal(5,1), x.page_density),
                        WastedMB = CONVERT(decimal(19,1), x.page_count * (1 - x.page_density / 100.0) / 128.0),
                        RecordCount = x.record_count,
                        AvgRecordSize = CONVERT(decimal(9,1), x.avg_record_size),
                        FragmentCount = x.fragment_count,
                        Mode = @Mode,
                        [FillFactor] = x.fill_factor,
                        DataCompression = x.data_compression,
                        PartitionCount = x.partition_count,
                        BufferPoolMB = CONVERT(decimal(19,1), x.buffer_pool_pages / 128.0),
                        UserSeeks = x.user_seeks,
                        UserScans = x.user_scans,
                        UserLookups = x.user_lookups,
                        UserUpdates = x.user_updates,
                        LastUserScan = x.last_user_scan,
                        LeafAllocations = x.leaf_allocations,
                        RangeScans = x.range_scans,
                        SingletonLookups = x.singleton_lookups,
                        NextPageCount = x.next_page_count,
                        NextPageWithin64Pages = x.next_page_within_64,
                        NextPageWithin64Percent =
                            CONVERT(decimal(5,1), 100.0 * x.next_page_within_64 / NULLIF(x.next_page_count, 0)),
                        AvgPagesToNextPage = x.avg_pages_to_next_page,
                        SqlServerStartTime = @sqlserver_start_time
                    FOR XML
                        PATH(N'ExtendedInfo'),
                        TYPE
                ),
                Command = x.command,
                CommandType = N'INDEX_ANALYSIS',
                StartTime = x.start_time,
                EndTime = x.end_time,
                ErrorNumber = x.error_number,
                ErrorMessage = x.error_message
            FROM #indexes AS x
            WHERE x.id = @id;
        END;

        FETCH NEXT
        FROM index_cursor
        INTO
            @id,
            @database_name,
            @object_id,
            @index_id,
            @partition_number,
            @partition_id;
    END;

    CLOSE index_cursor;
    DEALLOCATE index_cursor;

    /*Always return what was measured*/
    SELECT
        x.database_name,
        x.schema_name,
        x.object_name,
        x.index_name,
        x.index_type,
        x.partition_number,
        page_count = x.page_count,
        fragmentation = CONVERT(decimal(5,1), x.fragmentation),
        page_density = CONVERT(decimal(5,1), x.page_density),
        wasted_mb = CONVERT(decimal(19,1), x.page_count * (1 - x.page_density / 100.0) / 128.0),
        buffer_pool_mb = CONVERT(decimal(19,1), x.buffer_pool_pages / 128.0),
        next_page_within_64_percent =
            CONVERT(decimal(5,1), 100.0 * x.next_page_within_64 / NULLIF(x.next_page_count, 0)),
        avg_pages_to_next_page = x.avg_pages_to_next_page,
        x.fill_factor,
        x.data_compression,
        x.user_seeks,
        x.user_scans,
        x.user_lookups,
        x.user_updates,
        x.range_scans,
        x.leaf_allocations,
        duration_ms = DATEDIFF(MILLISECOND, x.start_time, x.end_time),
        x.error_number,
        x.error_message
    FROM #indexes AS x
    ORDER BY
        x.database_name,
        x.schema_name,
        x.object_name,
        x.index_id,
        x.partition_number;
END;
GO
