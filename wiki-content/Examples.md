# Examples

Real-world examples of using PipeFrame for data analysis.

## Table of Contents

- [Basic Data Cleaning](#basic-data-cleaning)
- [Sales Analysis](#sales-analysis)
- [Customer Segmentation](#customer-segmentation)
- [Time Series Analysis](#time-series-analysis)
- [Gaps, Charts and Per-Group Models](#gaps-charts-and-per-group-models)
- [Ranking Within Groups](#ranking-within-groups)
- [Data Joining](#data-joining)
- [Lazy Pipelines](#lazy-pipelines)

---

## Basic Data Cleaning

```python
from pipeframe import *

cleaned_data = (raw_data
    # Remove missing values
    >> drop_na('critical_column')

    # Remove duplicates
    >> distinct()

    # Fix data types
    >> define(
        date='pd.to_datetime(date)',
        amount='pd.to_numeric(amount, errors="coerce")'
    )

    # Remove outliers
    >> filter('amount > 0 & amount < 10000')

    # Standardize text
    >> define(category='category.str.upper().str.strip()')
)
```

---

## Sales Analysis

Analyze product sales by region and quarter:

```python
from pipeframe import *

sales_summary = (sales_data
    # Data preparation
    >> filter('date >= "2024-01-01" & revenue > 0')
    >> define(
        quarter='pd.to_datetime(date).dt.quarter',
        year='pd.to_datetime(date).dt.year',
        profit='revenue - cost',
        margin='(profit / revenue) * 100'
    )

    # Grouping and aggregation
    >> group_by('region', 'product', 'quarter')
    >> summarize(
        total_revenue='sum(revenue)',
        total_profit='sum(profit)',
        avg_margin='mean(margin)',
        num_transactions='count()'
    )

    # Filtering and sorting
    >> filter('total_revenue > 10000')
    >> arrange('region', 'quarter', '-total_revenue')

    # Final selection
    >> select('region', 'product', 'quarter',
              'total_revenue', 'total_profit', 'avg_margin')
)

print(sales_summary)
```

---

## Customer Segmentation

Segment customers based on purchase behavior:

```python
from pipeframe import *

customer_segments = (transactions
    # Calculate customer metrics
    >> group_by('customer_id')
    >> summarize(
        total_spent='sum(amount)',
        num_purchases='count()',
        avg_purchase='mean(amount)',
        last_purchase='max(date)'
    )

    # Create segments
    >> define(
        value_segment='''
            "High" if total_spent > 1000 else
            "Medium" if total_spent > 500 else
            "Low"
        ''',
        frequency_segment='''
            "Frequent" if num_purchases > 10 else
            "Occasional" if num_purchases > 3 else
            "Rare"
        '''
    )

    # Analyze segments
    >> group_by('value_segment', 'frequency_segment')
    >> summarize(
        customer_count='count()',
        avg_spent='mean(total_spent)',
        avg_purchases='mean(num_purchases)'
    )
    >> arrange('-customer_count')
)
```

---

## Time Series Analysis

Monthly totals with month-over-month growth and a rolling average per category:

```python
from pipeframe import *

monthly_trends = (daily_data
    # Prepare time data
    >> define(
        date='pd.to_datetime(date)',
        year_month='date.dt.to_period("M")'
    )

    # Monthly aggregation
    >> group_by('category', 'year_month')
    >> summarize(
        total_sales='sum(sales)',
        avg_daily_sales='mean(sales)',
        max_sales='max(sales)',
    )

    # Window functions run within each category, in month order
    >> arrange('year_month')
    >> group_by('category')
    >> define(
        mom_growth='pct_change(total_sales) * 100',
        rolling_3m='rolling_mean(total_sales, 3, min_periods=1)',
        running_total='cumsum(total_sales)',
        best_month='min_rank(desc(total_sales))',
    )
    >> ungroup()

    # Filter recent months
    >> filter('year_month >= "2024-01"')
)
```

Gaps in sensor readings can be filled from the previous reading of the same
sensor, and compared with that sensor's own baseline:

```python
clean_readings = (readings
    >> arrange('time')
    >> group_by('sensor')
    >> fill('temp')                                   # carry the last reading forward
    >> define(
        change='diff(temp)',
        day_avg="rolling_mean(temp, '24h', on=time)",  # the last 24 hours of this sensor
        anomaly='abs(temp - mean(temp)) > 3 * std(temp)',
    )
    >> ungroup()
)
```

---

## Gaps, Charts and Per-Group Models

Weekly revenue per store, with a 0 for the weeks a store sold nothing, drawn as
one line per store:

```python
weekly = (sales
    >> define(week="floor_date(date, 'week')")
    >> group_by('store', 'week')
    >> summarize(revenue='sum(revenue)')
    >> complete('store', week=full_seq('week'), fill={'revenue': 0})
)

ax = weekly >> group_by('store') >> plot('week', 'revenue', title='Weekly revenue')
ax.figure.savefig('weekly.png')
```

The same weeks as small multiples, one panel per month, and the spread of each
store's weekly revenue as quantiles:

```python
weekly = weekly >> define(month='week.dt.month')
panels = weekly >> plot('week', 'revenue', color='store', facet='month', ncols=2)

spread = (weekly
    >> group_by('store')
    >> reframe(q=[0.1, 0.5, 0.9], revenue='quantile(revenue, [0.1, 0.5, 0.9])')
)
```

A trend per store: `nest()` gives one row per store with its rows in a
DataFrame, and a function fits each one:

```python
import numpy as np

def trend(table):
    """Revenue change per day, from a straight-line fit."""
    days = (table['date'] - table['date'].min()).dt.days
    return np.polyfit(days, table['revenue'], 1)[0]

trends = (sales
    >> group_by('store')
    >> nest()
    >> define(
        days=lambda d: d['data'].map(len),
        trend=lambda d: d['data'].map(trend),
    )
    >> arrange('-trend')
)
```

---

## Ranking Within Groups

The three best-paid employees per department, and how far each is above the
department average:

```python
top_paid = (employees
    >> group_by('dept')
    >> define(above_avg='salary - mean(salary)')
    >> slice_max('salary', n=3)
    >> ungroup()
)
```

The same with a window function, which also gives each employee's share of the
department's pay bill:

```python
top_paid = (employees
    >> group_by('dept')
    >> filter('min_rank(desc(salary)) <= 3')
    >> define(
        above_avg='salary - mean(salary)',
        share_of_dept='salary / sum(salary)',
    )
    >> arrange('-salary', by_group=True)
    >> ungroup()
)
```

---

## Data Joining

Combine multiple datasets:

```python
from pipeframe import *

# Simple join
combined = (orders
    >> left_join(customers, by='customer_id')
    >> left_join(products, by='product_id')
)

# Join and aggregate
result = (orders
    >> inner_join(customers, by='customer_id')
    >> filter('customer_age > 25')
    >> group_by('customer_city')
    >> summarize(
        total_orders='count()',
        total_revenue='sum(order_amount)',
        unique_customers='customer_id.nunique()'
    )
    >> arrange('-total_revenue')
)

# Who has never ordered? Which orders point to unknown customers?
inactive = customers >> anti_join(orders, by='customer_id')
orphans = orders >> anti_join(customers, by='customer_id')

# Stack monthly extracts, remembering where each row came from
all_orders = january >> bind_rows(february, march, id='month')

# Each trade with the latest quote at or before it (an as-of join)
priced = trades >> left_join(quotes, by=join_by('ticker', 'closest(time >= quoted_at)'))
# ...but only quotes at most 5 minutes old
fresh = trades >> left_join(quotes, by=join_by('ticker', "closest(time >= quoted_at, max_gap='5min')"))

# Each event with the period it falls in, and sales made during a promotion
labelled = events >> inner_join(periods, by=join_by('between(date, start, end)'))
promoted = sales >> semi_join(promotions, by=join_by('store', 'between(date, promo_start, promo_end)'))

# Double bookings: the same room, overlapping times (back-to-back is fine)
clashes = (bookings
    >> inner_join(bookings, by=join_by('room', "overlaps(start, end, start, end, bounds='[)')"))
    >> filter('start_x != start_y')
)

# Group for one step only: no group_by() / ungroup()
store_totals = sales >> summarize(total='sum(revenue)', days='n()', by='store')
best_days = sales >> slice_max('revenue', n=3, by='store')
```

---

## Lazy Pipelines

The same join and aggregation, planned before it runs. The age filter only needs
the customers table, so it filters that table before the inner join, and the join
only carries the columns the summary reads:

```python
plan = (lazy(orders)
    >> inner_join(customers, by='customer_id')
    >> filter('customer_age > 25', 'order_amount > 20')
    >> group_by('customer_city')
    >> summarize(total_orders='n()', total_revenue='sum(order_amount)')
)
print(plan.explain())
# lazy plan for data of ...: 4 steps
#   1. filter('order_amount > 20')
#        - moved before inner_join(...): it only reads columns of the left table
#   2. inner_join(<table 39x5>, by='customer_id')
#        - filters the right table first: 'customer_age > 25'
#        - joins only the columns used later (and the keys): customer_city, order_amount
#   ...
result = plan >> collect()

# The five biggest orders of a product: the filter runs first, then a top-5
# that sorts only the rows that can make the cut
top = (lazy(orders)
    >> define(net='order_amount * 0.8')
    >> filter('product_id == 3')
    >> arrange('-net')
    >> head(5)
    >> collect()
)
```

Plans can start from a file. Only the columns the plan reads are parsed, and for
Parquet the simple filters at the start skip row groups while reading:

```python
uk_spend = (scan_parquet('events.parquet')
    >> filter("country == 'UK'", 'amount > 100')
    >> summarize(total='sum(amount)', sessions='n()', by='device')
)
print(uk_spend.explain())
# lazy plan for scan_parquet('events.parquet'): 3 steps
#   reads 3 of 6 columns: country, device, amount
#   filters while reading: "country == 'UK'"
#   filters while reading: 'amount > 100'
#   ...
uk_spend >> collect()

scan_csv('sales.csv') >> count('store') >> collect()   # parses only the store column
```

A scan can read many files - a pattern, a folder or a list - and a partitioned folder
opens only the partitions a filter needs. With `collect(streaming=True)` the files are
read in chunks, so they can be larger than memory, and a sink writes the result chunk
by chunk:

```python
# one CSV file per month, stacked, with the file of each row
monthly = scan_csv('sales/*.csv', id='file') >> count('file') >> collect()

# events/country=UK/part-0.parquet, ...: only the UK files are opened
uk = scan_parquet('events/') >> filter("country == 'UK'") >> count('device') >> collect()

# filter and count chunk by chunk: only the counts are kept in memory
busy = (scan_parquet('events/')
    >> filter('amount > 100')
    >> count('country', 'device', sort=True)
    >> collect(streaming=True)
)

# the spread of each country's amounts, and its 3 largest - still chunk by chunk
spread = scan_parquet('events/') >> summarize(sd='std(amount)', by='country') >> collect(streaming=True)
top = scan_parquet('events/') >> slice_max('amount', n=3, by='country') >> collect(streaming=True)

# a scan as the right table of a join: only the Leeds partition and 2 columns are read
leeds = (lazy(orders)
    >> inner_join(scan_parquet('customers/'), by='customer_id')
    >> filter("customer_city == 'Leeds'")
    >> summarize(total='sum(order_amount)', by='customer_status')
    >> collect())

# keep the large orders, one Parquet file per store, without holding them in memory
(scan_csv('sales/*.csv')
    >> filter('revenue > 500')
    >> sink_parquet('large_sales', partition_by='store'))
scan_parquet('large_sales') >> filter("store == 'a'") >> collect()   # opens store=a only
```

---

## Complex Pipeline Example

A complete end-to-end analysis:

```python
from pipeframe import *

final_report = (raw_sales
    # 1. Data Cleaning
    >> filter('date.notna() & amount > 0')
    >> drop_na('customer_id', 'product_id')
    >> distinct()

    # 2. Feature Engineering
    >> define(
        date='pd.to_datetime(date)',
        year='date.dt.year',
        quarter='date.dt.quarter',
        is_weekend='date.dt.day_of_week >= 5',
        revenue_category='''
            "Premium" if amount > 1000 else
            "Standard" if amount > 100 else
            "Budget"
        '''
    )

    # 3. Join with reference data
    >> left_join(products, by='product_id')
    >> left_join(customers, by='customer_id')

    # 4. Filter relevant data
    >> filter('year == 2024 & customer_status == "Active"')

    # 5. Grouping and aggregation
    >> group_by('product_category', 'quarter', 'revenue_category')
    >> summarize(
        total_revenue='sum(amount)',
        total_transactions='count()',
        unique_customers='customer_id.nunique()',
        avg_transaction='mean(amount)',
        weekend_sales='sum(amount * is_weekend)'
    )

    # 6. Calculate percentages
    >> define(
        weekend_pct='(weekend_sales / total_revenue) * 100',
        avg_per_customer='total_revenue / unique_customers'
    )

    # 7. Final sorting and selection
    >> arrange('quarter', '-total_revenue')
    >> select('product_category', 'quarter', 'revenue_category',
              'total_revenue', 'total_transactions',
              'unique_customers', 'weekend_pct')

    # 8. Top results only
    >> head(20)
)

# Export results
final_report.to_csv('quarterly_report.csv', index=False)
```

---

## Tips for Writing Pipelines

1. **One step at a time**: Test each operation before adding the next
2. **Use meaningful names**: `total_revenue` is better than `rev`
3. **Comment complex logic**: Help future you understand the code
4. **Chain related operations**: Group logical steps together
5. **Use `peek()`**: Debug by viewing intermediate results

## More Resources

- [Quick Start Guide](Quick-Start) - Learn the basics
- [API Reference](API-Reference) - All available functions
- [FAQ](FAQ) - Common questions
