import yfinance as yf
import matplotlib.pyplot as plt
import pandas as pd

# 获取华泰柏瑞沪深300ETF（510300.SS）数据
data = yf.download('510300.SS', start='2020-01-01', end='2026-12-01', progress=False)
print("Available columns in data:", data.columns)
data = data[('Close', '510300.SS')].dropna()

# 每月投入1000元，在当月首个交易日按100份的整数倍买入，未计交易费用
investment_dates = pd.date_range(start='2020-01-01', end=data.index[-1], freq='MS')
monthly_investment = 1000
lot_size = 100

total_shares = 0
total_contributed = 0
cash_balance = 0.0
profits = []
dates = []

for date in investment_dates:
    trading_dates = data.index[data.index >= date]
    if len(trading_dates) == 0:
        continue

    buy_date = trading_dates[0]
    price = float(data.loc[buy_date])
    cash_balance += monthly_investment
    total_contributed += monthly_investment
    shares_to_buy = int(cash_balance // (price * lot_size)) * lot_size
    total_shares += shares_to_buy
    cash_balance -= shares_to_buy * price
    current_value = total_shares * price + cash_balance
    profits.append(current_value - total_contributed)
    dates.append(buy_date)
    print(f"Processing date: {buy_date}")
    print(f"Total shares: {total_shares}, Total contributed: {total_contributed} CNY")
    print(f"Cash balance: {cash_balance:.2f} CNY")
    print(f"Profit: {profits[-1]:.2f} CNY")
    print("----")

# 绘制并保存收益曲线
plt.figure(figsize=(10, 5))
plt.plot(dates, profits, label='Investment Profit', color='blue')
plt.axhline(y=0, color='gray', linestyle='--')
plt.title('Profit from CSI 300 ETF Monthly Investments (CNY 1,000 per Month)', fontsize=14)
plt.xlabel('Date', fontsize=12)
plt.ylabel('Profit (CNY)', fontsize=12)
plt.legend()
plt.grid()
plt.tight_layout()
plt.savefig('csi300_etf_investment_profit.png', dpi=150)
plt.show()