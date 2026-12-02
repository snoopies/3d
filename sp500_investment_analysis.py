import yfinance as yf
import matplotlib.pyplot as plt
import pandas as pd

# 获取标普500指数数据
data = yf.download('^GSPC', start='2020-01-01', end='2026-12-01')
data = data['Adj Close']

# 设置每月1日买入100股
investment_dates = pd.date_range(start='2020-01-01', end=data.index[-1], freq='MS')
monthly_investment = 100

total_shares = 0
total_cost = 0
profits = []
dates = []

for date in investment_dates:
    if date in data.index:
        price = data.loc[date]
        total_shares += monthly_investment
        total_cost += monthly_investment * price

        # 计算当前收益
        current_value = total_shares * data.iloc[-1]
        profit = current_value - total_cost
        profits.append(profit)
        dates.append(date)

# 绘制结果
plt.figure(figsize=(10, 5))
plt.plot(dates, profits, label='Investment Profit', color='blue')
plt.axhline(y=0, color='gray', linestyle='--')
plt.title('Profit from S&P 500 Monthly Investments (100 Shares)', fontsize=14)
plt.xlabel('Date', fontsize=12)
plt.ylabel('Profit (USD)', fontsize=12)
plt.legend()
plt.grid()
plt.tight_layout()
plt.show()