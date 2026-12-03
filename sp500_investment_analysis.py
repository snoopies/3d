import yfinance as yf
import matplotlib.pyplot as plt
import pandas as pd

# 获取SPDR标普500 ETF（SPY）复权价格数据
data = yf.download(
    'SPY', start='2000-01-01', auto_adjust=False, progress=False,
)
data = data[('Adj Close', 'SPY')].dropna()

# 每月首个交易日定投100美元，按复权价格买入对应份额
investment_dates = pd.date_range(start='2000-01-01', end=data.index[-1], freq='MS')
monthly_investment = 100.0

total_shares = 0.0
total_cost = 0.0
profits = []
dates = []
cash_flows = []

for date in investment_dates:
    trading_dates = data.index[data.index >= date]
    if len(trading_dates) == 0:
        continue

    buy_date = trading_dates[0]
    price = float(data.loc[buy_date])
    total_shares += monthly_investment / price
    total_cost += monthly_investment
    cash_flows.append((buy_date, -monthly_investment))

    current_value = total_shares * price
    profits.append(current_value - total_cost)
    dates.append(buy_date)

final_value = total_shares * float(data.iloc[-1])
cash_flows.append((data.index[-1], final_value))


def xnpv(rate):
    start_date = cash_flows[0][0]
    return sum(
        amount / (1 + rate) ** ((date - start_date).days / 365.0)
        for date, amount in cash_flows
    )


# 用二分法求使现金流净现值为零的年化内部收益率（XIRR）
low, high = -0.9999, 1.0
while xnpv(high) > 0:
    high = high * 2 + 1
for _ in range(200):
    middle = (low + high) / 2
    if xnpv(middle) > 0:
        low = middle
    else:
        high = middle
annualized_return = (low + high) / 2

print(f"Period: {dates[0].date()} to {data.index[-1].date()}")
print(f"Total adjusted shares: {total_shares:,.4f}")
print(f"Total cost: ${total_cost:,.2f}")
print(f"Final value: ${final_value:,.2f}")
print(f"Total profit: ${final_value - total_cost:,.2f}")
print(f"Annualized return (XIRR): {annualized_return:.2%}")

# 用复权净值计算最大回撤，避免新增定投本金干扰
rolling_peak = data.cummax()
drawdowns = data / rolling_peak - 1
max_drawdown = float(drawdowns.min())
trough_date = drawdowns.idxmin()
peak_date = data.loc[:trough_date].idxmax()
print(
    f"Maximum drawdown: {max_drawdown:.2%} "
    f"({peak_date.date()} to {trough_date.date()})"
)

# 获取FRED联邦基金有效利率（月度，年化百分比）
fed_rates = pd.read_csv(
    'https://fred.stlouisfed.org/graph/fredgraph.csv?id=FEDFUNDS'
)
fed_rates.columns = ['Date', 'Rate']
fed_rates['Date'] = pd.to_datetime(fed_rates['Date'])
fed_rates['Rate'] = pd.to_numeric(fed_rates['Rate'], errors='coerce')
fed_rates = fed_rates.set_index('Date')['Rate'].dropna().loc['2000-01-01':]

# 美国劳工部联邦最低时薪及生效日期；最后一个点用于延伸当前时薪阶梯线
chart_end = max(data.index[-1], fed_rates.index[-1])
minimum_wages = pd.Series(
    [5.15, 5.85, 6.55, 7.25, 7.25],
    index=pd.to_datetime([
        '2000-01-01', '2007-07-24', '2008-07-24', '2009-07-24', chart_end,
    ]),
)

# 绘制定投收益、联邦基金利率和最低时薪，分别使用独立纵轴
fig, profit_axis = plt.subplots(figsize=(13, 6))
profit_axis.plot(dates, profits, label='Investment Profit', color='blue')
profit_axis.axhline(y=0, color='gray', linestyle='--')
profit_axis.set_xlabel('Date', fontsize=12)
profit_axis.set_ylabel('Investment Profit (USD)', color='blue', fontsize=12)
profit_axis.tick_params(axis='y', labelcolor='blue')
profit_axis.grid()

rate_axis = profit_axis.twinx()
rate_axis.plot(
    fed_rates.index, fed_rates.values,
    label='Effective Federal Funds Rate', color='darkorange', linewidth=1.5,
)
rate_axis.set_ylabel('Federal Funds Rate (%)', color='darkorange', fontsize=12)
rate_axis.tick_params(axis='y', labelcolor='darkorange')
rate_axis.set_ylim(bottom=0)

wage_axis = profit_axis.twinx()
wage_axis.spines['right'].set_position(('outward', 60))
wage_axis.step(
    minimum_wages.index, minimum_wages.values, where='post',
    label='Federal Minimum Wage', color='green', linewidth=1.5,
)
wage_axis.set_ylabel('Federal Minimum Wage (USD/hour)', color='green', fontsize=12)
wage_axis.tick_params(axis='y', labelcolor='green')
wage_axis.set_ylim(bottom=0)

profit_line, profit_label = profit_axis.get_legend_handles_labels()
rate_line, rate_label = rate_axis.get_legend_handles_labels()
wage_line, wage_label = wage_axis.get_legend_handles_labels()
profit_axis.legend(
    profit_line + rate_line + wage_line,
    profit_label + rate_label + wage_label,
    loc='upper left',
)
profit_axis.set_title(
    'SPY Investment Profit, Federal Funds Rate & Minimum Wage (Since 2000)',
    fontsize=14,
)
fig.tight_layout()
fig.savefig('sp500_investment_profit.png', dpi=150)
plt.show()
