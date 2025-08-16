import streamlit as st
import pandas as pd
import numpy as np
import math

st.set_page_config(page_title="たのめーる SKU 年次シミュレーター", layout="wide")
st.title("📦 たのめーる SKU 年次シミュレーター（100万/年 × 配分 → 売上・人件費）")

# =========================
# Sidebar: 基本設定
# =========================
st.sidebar.header("設定")

T = st.sidebar.number_input("シミュレーション年数（T）", min_value=1, max_value=30, value=10, step=1)

# 年間追加SKU（既定100万、変更可）
YEARLY_ADD = st.sidebar.number_input("年間 追加SKU（固定）", min_value=0, step=10000, value=1_000_000)

# 販売パラメータ（ランプ＆陳腐化）
st.sidebar.subheader("販売パラメータ（ランプ/陳腐化）")
q  = st.sidebar.number_input("年間販売回数 q（1SKUあたり/年）", min_value=0.0, step=0.1, value=1.0)
r0 = st.sidebar.number_input("r0（導入年の売上係数）", min_value=0.0, max_value=2.0, step=0.05, value=0.6)
r1 = st.sidebar.number_input("r1（翌年の売上係数）", min_value=0.0, max_value=2.0, step=0.05, value=0.9)
r2 = st.sidebar.number_input("r2（3年目以降の基礎係数）", min_value=0.0, max_value=2.0, step=0.05, value=1.0)
d  = st.sidebar.number_input("陳腐化係数 d（3年目以降に毎年乗算、1.0で無効）", min_value=0.5, max_value=1.0, step=0.01, value=1.0)

# 登録オペ前提（人件費）
st.sidebar.subheader("登録オペレーション（人件費）")
minutes_per_sku      = st.sidebar.number_input("1SKUあたり登録時間（分）", min_value=1, step=1, value=40)
hourly_wage          = st.sidebar.number_input("時給（円）", min_value=0, step=100, value=2000)
hours_per_fte_month  = st.sidebar.number_input("1人あたり可働（時間/月）", min_value=1, step=1, value=160)

# マスタ読み込み（任意）
st.sidebar.subheader("カテゴリ平均単価マスタ（CSV 任意）")
uploaded_file = st.sidebar.file_uploader("CSVをアップロード（列: カテゴリ, 平均単価）", type=["csv"])
unit_price_factor = st.sidebar.slider("平均単価に掛ける係数（全体調整）", 0.5, 1.5, 1.0, 0.01)

# 参考値（固定）※出力には足さない
BASE_SKU   = 2_000_000
BASE_SALES = 2096 * 10**8  # 2,096億円→円

def yen(n): 
    try:
        return f"¥{int(round(n)):,}"
    except:
        return "¥0"

# =========================
# 標準マスタ（たのめーる）
# =========================
if uploaded_file:
    master = pd.read_csv(uploaded_file)[["カテゴリ","平均単価"]].copy()
else:
    master = pd.DataFrame({
        "カテゴリ": [
            "コピー用紙","OA・PC消耗品","CAD・製図用品","ファイル","文具・事務用品",
            "梱包・工具・作業用品","食品・飲料","衣料・生活用品","事務機器","オフィス家具",
            "清掃・衛生用品","防災・防犯用品","医療・介護用品","店舗用品","電池・照明",
            "プリンター・複合機","パソコン・周辺機器","ソフトウェア・サプライ"
        ],
        "平均単価": [
            900,12000,2500,400,126,
            3000,3000,1500,20000,12000,
            2000,5000,4000,1200,1500,
            45000,80000,8000
        ]
    })
master["平均単価"] = (master["平均単価"].astype(float) * unit_price_factor).round(0).astype(int)

st.caption(f"参考：現状 {BASE_SKU:,} SKU で {yen(BASE_SALES)}（表示は“増分”のみ。ベースには加算しません）")

# =========================
# 配分の入力（％ or 実数）
# =========================
st.markdown("### 1️⃣ 年間100万SKUのカテゴリ内訳を入力")
mode = st.radio("配分の入力方法", ["割合（％）で指定", "実数（SKU/年）で指定"], horizontal=True)

dist_df = pd.DataFrame({"カテゴリ": master["カテゴリ"].tolist()})
if mode == "割合（％）で指定":
    # 既定：等分
    dist_df["配分％"] = round(100.0 / len(dist_df), 2)
    dist_edit = st.data_editor(dist_df, num_rows="fixed", use_container_width=True, key="dist_pct")
    # 正規化（合計100%に補正）
    w = dist_edit["配分％"].astype(float).clip(lower=0.0)
    s = w.sum()
    if s <= 0:
        st.warning("配分％の合計が0%です。1つ以上のカテゴリに正の値を入力してください。")
        weights = np.ones(len(w)) / len(w)
    else:
        weights = (w / s).values
    # 年間割当（四捨五入＋余り調整）
    raw_alloc = (weights * YEARLY_ADD).astype(float)
    rounded   = np.floor(raw_alloc).astype(int)
    remainder = YEARLY_ADD - int(rounded.sum())
    # 端数の大きい順に1つずつ加算
    frac_idx = np.argsort(-(raw_alloc - rounded))
    for i in range(remainder):
        rounded[frac_idx[i % len(rounded)]] += 1
    alloc_per_cat = pd.Series(rounded, index=dist_edit["カテゴリ"])
    st.info(f"合計 {alloc_per_cat.sum():,} SKU/年 をカテゴリに割付けました。")
else:
    dist_df["配分SKU/年"] = 0
    dist_edit = st.data_editor(dist_df, num_rows="fixed", use_container_width=True, key="dist_abs")
    counts = dist_edit["配分SKU/年"].astype(int).clip(lower=0)
    total_input = int(counts.sum())
    st.write(f"現在の合計：{total_input:,} / 年")
    auto_scale = st.checkbox("合計を自動的に年間追加SKUにスケーリングする", value=True)
    if auto_scale and total_input > 0:
        ratio = YEARLY_ADD / total_input
        raw_alloc = (counts.values * ratio).astype(float)
        rounded   = np.floor(raw_alloc).astype(int)
        remainder = YEARLY_ADD - int(rounded.sum())
        frac_idx  = np.argsort(-(raw_alloc - rounded))
        for i in range(remainder):
            rounded[frac_idx[i % len(rounded)]] += 1
        alloc_per_cat = pd.Series(rounded, index=dist_edit["カテゴリ"])
        st.info(f"入力値をスケーリングし、合計 {alloc_per_cat.sum():,} SKU/年 に補正しました。")
    else:
        # そのまま（不足・超過を許容）
        alloc_per_cat = pd.Series(counts.values, index=dist_edit["カテゴリ"])
        if total_input != YEARLY_ADD:
            st.warning(f"合計が {YEARLY_ADD:,} と一致していません（現在 {total_input:,}）。そのまま計算します。")

# 確認テーブル
check_df = pd.DataFrame({
    "カテゴリ": alloc_per_cat.index,
    "割当SKU/年": alloc_per_cat.values,
    "平均単価": [int(p) for p in master.set_index("カテゴリ").loc[alloc_per_cat.index, "平均単価"].values]
})
st.dataframe(check_df, use_container_width=True)

# =========================
# 計算ロジック（売上・人件費）
# =========================
def ramp(age: int) -> float:
    if age == 0: return r0
    if age == 1: return r1
    return r2 * (d ** (age - 2))

year_cols = [f"Y{y}" for y in range(1, T+1)]
price_map = master.set_index("カテゴリ")["平均単価"].to_dict()

# 年次売上（増分）
total_sales_year = [0.0] * T
# カテゴリ別の最終年構成を見るために蓄積
cat_sales_year = {cat: [0.0]*T for cat in alloc_per_cat.index}

# 各年に「同じ割当SKU/年」を投入
for y in range(T):  # 0..T-1（= Y1..YT）
    # その年に投入するSKU（カテゴリ別）
    add_this_year = alloc_per_cat
    # その年の新規投入が、今年〜将来に効く（ランプ適用）
    for future in range(y, T):
        age = future - y
        factor = ramp(age)
        # 年 future における売上寄与
        for cat, add_cnt in add_this_year.items():
            inc = add_cnt * price_map[cat] * q * factor
            total_sales_year[future] += inc
            cat_sales_year[cat][future] += inc

# 人件費（追加登録は毎年 YEARLY_ADD）
hours_per_sku = minutes_per_sku / 60.0
H_year   = [YEARLY_ADD * hours_per_sku for _ in range(T)]
H_month  = [h / 12.0 for h in H_year]
FTE_mon  = [math.ceil(hm / hours_per_fte_month) if hm > 0 else 0 for hm in H_month]
Cost_yr  = [fte * hours_per_fte_month * hourly_wage * 12 for fte in FTE_mon]
profit_y = [total_sales_year[i] - Cost_yr[i] for i in range(T)]

# 累計
total_sku_added = int(YEARLY_ADD * T)
sales_cum  = sum(total_sales_year)
cost_cum   = sum(Cost_yr)
profit_cum = sales_cum - cost_cum

# =========================
# KPI
# =========================
k1, k2, k3, k4 = st.columns(4)
k1.metric("年間 追加SKU（固定）", f"{YEARLY_ADD:,}")
k2.metric("T年 合計追加SKU", f"{total_sku_added:,}")
k3.metric("累計 増分売上（T年）", yen(sales_cum))
k4.metric("累計 登録人件費（T年）", yen(cost_cum))

k5, = st.columns(1)
k5.metric("累計 差引（売上 − 登録人件費）", yen(profit_cum))

# =========================
# グラフ & テーブル
# =========================
st.markdown("### 2️⃣ 年次サマリー")
summary_df = pd.DataFrame({
    "年": [i+1 for i in range(T)],
    "増分売上": total_sales_year,
    "登録人件費": Cost_yr,
    "差引（売上−人件費）": profit_y,
    "月間必要人数": FTE_mon
})
show_sum = summary_df.copy()
for c in ["増分売上","登録人件費","差引（売上−人件費）"]:
    show_sum[c] = show_sum[c].round(0).astype(int)
st.dataframe(show_sum, use_container_width=True)

st.line_chart(summary_df.set_index("年")[["増分売上","登録人件費","差引（売上−人件費）"]], height=300)

st.markdown("### 3️⃣ 最終年のカテゴリ別構成（上位）")
last_year = pd.DataFrame({
    "カテゴリ": list(cat_sales_year.keys()),
    "売上": [cat_sales_year[c][-1] for c in cat_sales_year]
}).sort_values("売上", ascending=False)
last_year["売上"] = last_year["売上"].round(0).astype(int)
st.bar_chart(last_year.head(20).set_index("カテゴリ"), height=320)

# =========================
# ダウンロード
# =========================
st.markdown("---")
csv_summary = summary_df.to_csv(index=False).encode("utf-8-sig")
st.download_button("サマリーCSV（年次 売上/人件費/差引/人数）", data=csv_summary, file_name="summary_yearly.csv", mime="text/csv")

plan_out = pd.DataFrame({"カテゴリ": alloc_per_cat.index, "割当SKU/年": alloc_per_cat.values})
plan_out["平均単価"] = plan_out["カテゴリ"].map(price_map).astype(int)
csv_plan = plan_out.to_csv(index=False).encode("utf-8-sig")
st.download_button("配分計画CSV（カテゴリ×割当SKU/年）", data=csv_plan, file_name="allocation_per_year.csv", mime="text/csv")
