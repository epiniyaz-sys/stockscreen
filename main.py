# -*- coding: utf-8 -*-
"""
台股每日選股篩選程式
邏輯：
  1. 當日成交量 >= 近一年最大量的70%（或本身就是最大量）
  2. DIF (MACD的DIF線, EMA12-EMA26) 今日 > 0
  3. 找出「最近一次DIF由負轉正(或當日DIF>0)」那一天，往前推一年抓最高收盤價，
     今日收盤價必須大於那個最高價
  4. 月K棒收盤價創8年新高，或達8年最高的8折以上

篩選範圍：每日「上市+上櫃」漲幅排名前200檔
資料來源：TWSE / TPEx OpenAPI（每日行情）+ FinMind（歷史資料）
通知管道：LINE Messaging API + Email
"""

import os
import requests
import pandas as pd
from datetime import datetime, timedelta

# ============ 設定（從環境變數讀取，部署時於 GitHub Actions Secrets 設定）============
FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")  # 免費註冊: https://finmindtrade.com/
LINE_CHANNEL_TOKEN = os.environ.get("LINE_CHANNEL_TOKEN", "")  # LINE Messaging API channel access token
LINE_USER_ID = os.environ.get("LINE_USER_ID", "")  # 你的 LINE userId
EMAIL_FROM = os.environ.get("EMAIL_FROM", "")
EMAIL_PASSWORD = os.environ.get("EMAIL_PASSWORD", "")  # Gmail建議用「應用程式密碼」
EMAIL_TO = os.environ.get("EMAIL_TO", "")
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))

TOP_N = 200          # 每日漲幅前N檔
VOL_RATIO = 0.7       # 成交量門檻（近一年最大量的70%）
MONTHLY_LOOKBACK_YEARS = 8
DAILY_LOOKBACK_YEARS = 1


# ============ 第一步：抓每日全市場漲跌幅，取前200檔 ============
def get_twse_daily_all():
    """上市股票 - 當日全部個股行情"""
    url = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    data = r.json()
    df = pd.DataFrame(data)
    return df


def get_tpex_daily_all():
    """上櫃股票 - 當日全部個股行情"""
    url = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    data = r.json()
    df = pd.DataFrame(data)
    return df


def get_top_gainers(top_n=TOP_N):
    """
    合併上市+上櫃當日資料，依漲跌幅排序，回傳前 top_n 檔的股票代號清單。
    注意：兩邊資料集欄位名稱不同，需要各自標準化後再合併。
    實際部署前建議先分別印出 df.columns 確認欄位名稱是否有異動（政府開放資料格式偶爾會調整）。
    """
    twse = get_twse_daily_all()
    tpex = get_tpex_daily_all()

    # --- 標準化 TWSE 欄位 ---
    twse = twse.rename(columns={
        "Code": "stock_id", "Name": "name", "ClosingPrice": "close",
        "Change": "change", "TradeVolume": "volume"
    })
    twse["close"] = pd.to_numeric(twse["close"], errors="coerce")
    twse["change"] = pd.to_numeric(twse["change"], errors="coerce")
    twse["volume"] = pd.to_numeric(twse["volume"], errors="coerce")

    # --- 標準化 TPEx 欄位（實際欄位名稱請依openapi回傳實際結構調整）---
    tpex = tpex.rename(columns={
        "SecuritiesCompanyCode": "stock_id", "CompanyName": "name",
        "Close": "close", "Change": "change", "TradingShares": "volume"
    })
    tpex["close"] = pd.to_numeric(tpex["close"], errors="coerce")
    tpex["change"] = pd.to_numeric(tpex["change"], errors="coerce")
    tpex["volume"] = pd.to_numeric(tpex["volume"], errors="coerce")

    all_df = pd.concat([
        twse[["stock_id", "name", "close", "change", "volume"]],
        tpex[["stock_id", "name", "close", "change", "volume"]]
    ], ignore_index=True)

    all_df = all_df.dropna(subset=["close", "change"])
    all_df["prev_close"] = all_df["close"] - all_df["change"]
    all_df["pct_change"] = (all_df["change"] / all_df["prev_close"]) * 100

    all_df = all_df.sort_values("pct_change", ascending=False)
    return all_df.head(top_n)["stock_id"].tolist()


# ============ 第二步：抓個股歷史資料（FinMind）============
def get_finmind_price(stock_id, start_date, end_date):
    url = "https://api.finmindtrade.com/api/v4/data"
    params = {
        "dataset": "TaiwanStockPrice",
        "data_id": stock_id,
        "start_date": start_date,
        "end_date": end_date,
        "token": FINMIND_TOKEN,
    }
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    js = r.json()
    df = pd.DataFrame(js.get("data", []))
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    return df


# ============ 第三步：計算指標 ============
def compute_dif(close_series):
    """DIF = EMA12 - EMA26"""
    ema12 = close_series.ewm(span=12, adjust=False).mean()
    ema26 = close_series.ewm(span=26, adjust=False).mean()
    return ema12 - ema26


def check_conditions(df_daily, df_monthly):
    """
    df_daily: 至少含近1年+一些餘裕的每日資料（date, close, Trading_Volume）
    df_monthly: 至少近8年的月資料（用日資料 resample 產生）
    回傳 (符合條件與否, 說明dict)
    """
    if len(df_daily) < 60 or df_monthly.empty:
        return False, {}

    df_daily = df_daily.copy()
    df_daily["dif"] = compute_dif(df_daily["close"])

    today_row = df_daily.iloc[-1]
    today_close = today_row["close"]
    today_volume = today_row["Trading_Volume"]
    today_dif = today_row["dif"]

    # 條件1：近一年最大量 or 70%
    one_year_ago = today_row["date"] - pd.Timedelta(days=365)
    df_1y = df_daily[df_daily["date"] >= one_year_ago]
    max_vol_1y = df_1y["Trading_Volume"].max()
    cond1 = today_volume >= max_vol_1y * VOL_RATIO

    # 條件2：DIF > 0
    cond2 = today_dif > 0

    # 條件3：找最近一次 DIF>0 的那天，往前推一年抓最高收盤價，今日收盤 > 該最高價
    dif_positive_days = df_daily[df_daily["dif"] > 0]
    if dif_positive_days.empty:
        cond3 = False
    else:
        anchor_date = dif_positive_days.iloc[-1]["date"]
        window_start = anchor_date - pd.Timedelta(days=365)
        window_df = df_daily[(df_daily["date"] >= window_start) & (df_daily["date"] <= anchor_date)]
        max_close_window = window_df["close"].max()
        cond3 = today_close > max_close_window

    # 條件4：月K收盤創8年新高 or 8折高
    monthly_close = df_monthly["close"]
    max_month_8y = monthly_close.max()
    current_month_close = today_close  # 用今日收盤代表當月進行中的月K
    cond4 = current_month_close >= max_month_8y * 0.8

    passed = cond1 and cond2 and cond3 and cond4
    detail = {
        "close": today_close, "volume": today_volume, "dif": round(today_dif, 3),
        "max_vol_1y": max_vol_1y, "max_close_window": None if dif_positive_days.empty else round(max_close_window, 2),
        "max_month_8y": round(max_month_8y, 2),
        "cond1_volume": cond1, "cond2_dif": cond2, "cond3_breakout": cond3, "cond4_monthly": cond4,
    }
    return passed, detail


def screen_stock(stock_id):
    end_date = datetime.today().strftime("%Y-%m-%d")
    start_date = (datetime.today() - timedelta(days=365 * MONTHLY_LOOKBACK_YEARS + 30)).strftime("%Y-%m-%d")

    df = get_finmind_price(stock_id, start_date, end_date)
    if df.empty:
        return False, {}

    df_daily_1y = df[df["date"] >= (datetime.today() - timedelta(days=400))]
    df_monthly = df.set_index("date").resample("M")["close"].last().reset_index()

    return check_conditions(df_daily_1y, df_monthly)


# ============ 第四步：發送通知 ============
def send_line(message):
    if not LINE_CHANNEL_TOKEN or not LINE_USER_ID:
        print("[LINE] 未設定 token/userId，略過")
        return
    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_CHANNEL_TOKEN}"
    }
    body = {"to": LINE_USER_ID, "messages": [{"type": "text", "text": message[:4900]}]}
    r = requests.post(url, headers=headers, json=body, timeout=15)
    if r.status_code != 200:
        print("[LINE] 發送失敗:", r.status_code, r.text)


def send_email(subject, message):
    if not EMAIL_FROM or not EMAIL_PASSWORD or not EMAIL_TO:
        print("[Email] 未設定寄送資訊，略過")
        return
    import smtplib
    from email.mime.text import MIMEText

    msg = MIMEText(message, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = EMAIL_FROM
    msg["To"] = EMAIL_TO

    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
        server.starttls()
        server.login(EMAIL_FROM, EMAIL_PASSWORD)
        server.send_message(msg)


# ============ 主流程 ============
def main():
    today_str = datetime.today().strftime("%Y-%m-%d")
    print(f"=== {today_str} 開始篩選 ===")

    candidates = get_top_gainers(TOP_N)
    print(f"今日漲幅前{TOP_N}檔候選: {len(candidates)} 檔")

    hits = []
    for i, stock_id in enumerate(candidates):
        try:
            passed, detail = screen_stock(stock_id)
            if passed:
                hits.append((stock_id, detail))
                print(f"[命中] {stock_id}: {detail}")
        except Exception as e:
            print(f"[錯誤] {stock_id}: {e}")

    if hits:
        lines = [f"{today_str} 選股結果（共{len(hits)}檔）："]
        for stock_id, d in hits:
            lines.append(f"- {stock_id} 收盤{d['close']} DIF={d['dif']}")
        message = "\n".join(lines)
    else:
        message = f"{today_str} 今日無符合條件的股票。"

    print(message)
    send_line(message)
    send_email(f"台股選股結果 {today_str}", message)


if __name__ == "__main__":
    main()
