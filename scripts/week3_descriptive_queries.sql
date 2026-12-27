-- Week 3 descriptive queries (DuckDB). Generated from the notebook dictionary Q.

-- w3_06_region
SELECT region, COUNT(DISTINCT order_id) AS orders, ROUND(SUM(sales),2) AS sales, ROUND(SUM(profit),2) AS profit,
  ROUND(100*SUM(profit)/SUM(sales),1) AS margin_pct, ROUND(AVG(discount),3) AS avg_discount FROM superstore GROUP BY 1 ORDER BY sales DESC;

-- w3_07_tiers
SELECT CASE WHEN discount=0 THEN '1: 0%' WHEN discount<=0.20 THEN '2: 1-20%' WHEN discount<=0.40 THEN '3: 21-40%' ELSE '4: >40%' END AS tier,
  COUNT(*) AS lines, ROUND(SUM(sales),2) AS sales, ROUND(SUM(profit),2) AS profit, ROUND(100*SUM(profit)/SUM(sales),1) AS margin_pct,
  ROUND(SUM(CASE WHEN profit<0 THEN 1 ELSE 0 END)*100.0/COUNT(*),1) AS loss_line_pct FROM superstore GROUP BY 1 ORDER BY 1;

-- w3_08_pareto
WITH s AS (SELECT sub_category, SUM(profit) AS profit, SUM(sales) AS sales FROM superstore GROUP BY 1)
  SELECT sub_category, ROUND(profit,2) AS profit, ROUND(100*profit/SUM(profit) OVER (),1) AS share_pct,
  ROUND(100*SUM(profit) OVER (ORDER BY profit DESC)/SUM(profit) OVER (),1) AS cum_pct, ROUND(100*profit/sales,1) AS margin_pct FROM s ORDER BY profit DESC;

-- w3_04_kpi_superstore
SELECT COUNT(*) AS lines, COUNT(DISTINCT order_id) AS orders, ROUND(SUM(sales),2) AS sales, ROUND(SUM(profit),2) AS profit,
  ROUND(100*SUM(profit)/SUM(sales),2) AS margin_pct, SUM(quantity) AS units, ROUND(SUM(sales)/COUNT(DISTINCT order_id),2) AS aov FROM superstore;

-- w3_05_monthly_superstore
WITH m AS (SELECT strftime(order_date, '%Y-%m') AS month, SUM(sales) AS sales, COUNT(DISTINCT order_id) AS orders FROM superstore GROUP BY 1)
  SELECT month, ROUND(sales,2) AS sales, orders, ROUND(100*(sales/LAG(sales) OVER (ORDER BY month)-1),1) AS mom_pct FROM m ORDER BY month;

-- w3_15_top_products
WITH p AS (SELECT category, product_name, SUM(sales) AS sales, SUM(profit) AS profit FROM superstore GROUP BY 1,2),
  r AS (SELECT *, DENSE_RANK() OVER (PARTITION BY category ORDER BY sales DESC) AS rnk FROM p)
  SELECT category, rnk, product_name, ROUND(sales,2) AS sales, ROUND(profit,2) AS profit FROM r WHERE rnk<=3 ORDER BY category, rnk;

-- w3_16_rolling
WITH m AS (SELECT strftime(order_date, '%Y-%m') AS month, SUM(sales) AS sales FROM superstore GROUP BY 1)
  SELECT month, ROUND(sales,2) AS sales, ROUND(AVG(sales) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW),2) AS rolling_3m FROM m ORDER BY month;

