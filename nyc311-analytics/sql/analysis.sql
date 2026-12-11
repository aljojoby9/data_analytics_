-- Analysis queries against the star schema in data/model/nyc311.db (SQLite).
-- Each query starts with a "-- name:" line; scripts/run_analysis.py runs them in order and
-- writes the results to docs/insights.md.
--
-- Unless a query says otherwise, bulk submissions (one location filing hundreds of identical
-- complaints a day) are excluded, because they distort every volume ranking.


-- name: headline_kpis
-- title: Headline KPIs
SELECT
    COUNT(*)                                                              AS total_requests,
    SUM(f.is_bulk_submission)                                             AS bulk_submissions,
    SUM(1 - f.is_bulk_submission)                                         AS genuine_requests,
    ROUND(100.0 * SUM(CASE WHEN f.is_bulk_submission = 0 THEN f.is_closed END)
          / SUM(1 - f.is_bulk_submission), 1)                             AS pct_closed,
    ROUND(AVG(CASE WHEN f.is_bulk_submission = 0 THEN f.resolution_hours END), 1) AS avg_resolution_hours
FROM fact_service_requests AS f;


-- name: monthly_volume
-- title: Monthly request volume by category
SELECT
    d.year_month,
    COUNT(*)                                                                   AS requests,
    SUM(CASE WHEN c.complaint_category = 'Noise' THEN 1 ELSE 0 END)            AS noise,
    SUM(CASE WHEN c.complaint_category = 'Housing & Buildings' THEN 1 ELSE 0 END) AS housing,
    SUM(CASE WHEN c.complaint_category = 'Parking & Vehicles' THEN 1 ELSE 0 END)  AS parking,
    SUM(CASE WHEN c.complaint_category = 'Sanitation & Cleanliness' THEN 1 ELSE 0 END) AS sanitation
FROM fact_service_requests AS f
JOIN dim_date      AS d ON d.date_key = f.created_date_key
JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
WHERE f.is_bulk_submission = 0
GROUP BY d.year_month
ORDER BY d.year_month;


-- name: top_complaint_types
-- title: Top 15 complaint types
SELECT
    c.complaint_type,
    c.complaint_category,
    COUNT(*)                                                    AS requests,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)          AS pct_of_total
FROM fact_service_requests AS f
JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
WHERE f.is_bulk_submission = 0
GROUP BY c.complaint_type, c.complaint_category
ORDER BY requests DESC
LIMIT 15;


-- name: borough_per_capita
-- title: Requests per 1,000 residents by borough
SELECT
    l.borough,
    COUNT(*)                                                    AS requests,
    b.population_2020,
    ROUND(1000.0 * COUNT(*) / b.population_2020, 1)             AS requests_per_1000_residents,
    ROUND(AVG(f.resolution_hours), 1)                           AS avg_resolution_hours
FROM fact_service_requests AS f
JOIN dim_location AS l ON l.location_key = f.location_key
JOIN dim_borough  AS b ON b.borough = l.borough
WHERE f.is_bulk_submission = 0
  AND b.population_2020 IS NOT NULL
GROUP BY l.borough, b.population_2020
ORDER BY requests_per_1000_residents DESC;


-- name: agency_resolution
-- title: Median and 90th-percentile resolution time by agency (agencies with 1,000+ measurable requests)
WITH measurable AS (
    SELECT
        a.agency,
        a.agency_name,
        f.resolution_hours,
        ROW_NUMBER() OVER (PARTITION BY a.agency ORDER BY f.resolution_hours) AS position,
        COUNT(*)     OVER (PARTITION BY a.agency)                             AS measurable_requests
    FROM fact_service_requests AS f
    JOIN dim_agency AS a ON a.agency_key = f.agency_key
    WHERE f.resolution_hours IS NOT NULL
)
SELECT
    agency,
    agency_name,
    measurable_requests,
    MAX(CASE WHEN position = (measurable_requests + 1) / 2 THEN resolution_hours END)          AS median_hours,
    MAX(CASE WHEN position = CAST(measurable_requests * 0.9 AS INTEGER) THEN resolution_hours END) AS p90_hours
FROM measurable
WHERE measurable_requests >= 1000
GROUP BY agency, agency_name, measurable_requests
ORDER BY median_hours DESC;


-- name: slowest_complaint_types
-- title: Slowest complaint types to resolve (median hours, 500+ measurable requests)
WITH measurable AS (
    SELECT
        c.complaint_type,
        f.resolution_hours,
        ROW_NUMBER() OVER (PARTITION BY c.complaint_type ORDER BY f.resolution_hours) AS position,
        COUNT(*)     OVER (PARTITION BY c.complaint_type)                             AS measurable_requests
    FROM fact_service_requests AS f
    JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
    WHERE f.resolution_hours IS NOT NULL
)
SELECT
    complaint_type,
    measurable_requests,
    MAX(CASE WHEN position = (measurable_requests + 1) / 2 THEN resolution_hours END) AS median_hours
FROM measurable
WHERE measurable_requests >= 500
GROUP BY complaint_type, measurable_requests
ORDER BY median_hours DESC
LIMIT 10;


-- name: heat_season
-- title: Heat / hot water complaints by month (heat season is October-May)
SELECT
    d.year_month,
    MAX(d.is_heat_season)                                       AS is_heat_season,
    COUNT(*)                                                    AS heat_complaints
FROM fact_service_requests AS f
JOIN dim_date      AS d ON d.date_key = f.created_date_key
JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
WHERE c.complaint_type = 'Heat/Hot Water'
  AND f.is_bulk_submission = 0
GROUP BY d.year_month
ORDER BY d.year_month;


-- name: noise_by_weekday_hour
-- title: Residential noise complaints by weekday and time of day
SELECT
    d.weekday_number,
    d.weekday_name,
    SUM(CASE WHEN f.created_hour BETWEEN 0 AND 5 THEN 1 ELSE 0 END)   AS "00-05",
    SUM(CASE WHEN f.created_hour BETWEEN 6 AND 11 THEN 1 ELSE 0 END)  AS "06-11",
    SUM(CASE WHEN f.created_hour BETWEEN 12 AND 17 THEN 1 ELSE 0 END) AS "12-17",
    SUM(CASE WHEN f.created_hour BETWEEN 18 AND 23 THEN 1 ELSE 0 END) AS "18-23"
FROM fact_service_requests AS f
JOIN dim_date      AS d ON d.date_key = f.created_date_key
JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
WHERE c.complaint_type = 'Noise - Residential'
  AND f.is_bulk_submission = 0
GROUP BY d.weekday_number, d.weekday_name
ORDER BY d.weekday_number;


-- name: channel_mix
-- title: How requests are submitted
SELECT
    ch.channel,
    COUNT(*)                                                    AS requests,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)          AS pct_of_total
FROM fact_service_requests AS f
JOIN dim_channel AS ch ON ch.channel_key = f.channel_key
WHERE f.is_bulk_submission = 0
GROUP BY ch.channel
ORDER BY requests DESC;


-- name: bulk_submissions
-- title: Bulk submissions (included here on purpose, to size the problem)
SELECT
    l.borough,
    l.incident_zip,
    c.complaint_type,
    COUNT(*)                                                    AS bulk_requests,
    COUNT(DISTINCT f.created_date_key)                          AS active_days,
    DATE(SUBSTR(MIN(f.created_date_key), 1, 4) || '-' || SUBSTR(MIN(f.created_date_key), 5, 2) || '-'
         || SUBSTR(MIN(f.created_date_key), 7, 2))              AS first_day,
    DATE(SUBSTR(MAX(f.created_date_key), 1, 4) || '-' || SUBSTR(MAX(f.created_date_key), 5, 2) || '-'
         || SUBSTR(MAX(f.created_date_key), 7, 2))              AS last_day
FROM fact_service_requests AS f
JOIN dim_location  AS l ON l.location_key = f.location_key
JOIN dim_complaint AS c ON c.complaint_key = f.complaint_key
WHERE f.is_bulk_submission = 1
GROUP BY l.borough, l.incident_zip, c.complaint_type
ORDER BY bulk_requests DESC
LIMIT 10;
