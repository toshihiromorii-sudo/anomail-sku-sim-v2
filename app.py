import streamlit as st
import pandas as pd
import numpy as np
import math
import base64, json, urllib.parse

st.set_page_config(page_title="たのめーる SKU 追加シミュレーター", layout="wide")
st.title("📦 たのめーる SKU 追加シミュレーター（年次 × ランプ × 陳腐化 + 登録人件費）")

# =========================
# Sidebar: 基本パラメータ
# =========================
st.sidebar.header("シミュレーション設定")

# 期間
T = st.sidebar.number_input("シミュレーション年数（T）", min_value=1, max_value=30, step=1, value=10)

# 販売パラメータ
st.sidebar.subheader("販売パラメータ")
q = st.sidebar.number_input("年間販売回数 q（1SKUあたり/年）", min_value=0.0, step=0.1, value=1.0)
r0 = st.sidebar.number_input("r0（導入年の売上係数）", min_value=0.0, max_value=2.0, step=0.05, value=0.6)
r1 = st.sidebar.number_input("r1（翌年の売上係数）", min_value=0.0, max_value=2.0, step=0.05, value=0.9)
r2 = st.sidebar.number_input("r2（3年目以降の基礎係数）", min_value=0.0, max_value=2.0, step=0.05, value=1.0)
d  = st.sidebar.number_input("陳腐化係数 d（3年目以降に毎年乗算、1.0で無効）", min_value=0.5, max_value=1.0, step=0.01, value=1.0)

# 登録オペ前提
st.sidebar.subheader("登録オペレーション（人件費）")
minutes_per_sku = st.sidebar.number_input("1SKUあたり登録時間（分）", min_value=1, step=1, value=40)
hourly_wage = st.sidebar.number_input("時給（円）", min_value=0, step=100, value=2000)
hours_per_fte_month = st.sidebar.number_input("1人あたり可働（時間/月）", min_value=1, step=1, value=160)

# マスタ読み込み（任意）
st.sidebar.subheader("カテゴリ平均単価マスタ")
uploaded_file = st.sidebar.file_uploader("CSVをアップロード（列: カテゴリ, 平均単価）", type=["csv"])
unit_price_factor = st.sidebar.slider("平均単価に掛ける係数（全体調整）", 0.5, 1.5, 1.0, 0.01)

# ベースライン（固定）
BASE_SKU   = 2_000_000
BASE_SALES = 2096 * 10**8  # 2,096億円を円に
BASE_AVG_SALES_PER_SKU = BASE_SALES / BASE_SKU  # 参考 ≈ 104,800 円/SKU

def yen(n): 
    try:
        return f"¥{int(round(n)):,}"
    except:
        return "¥0"

# =========================
# デフォルトカテゴリマスタ（たのめーる）
# =========================
if uploaded_file:
    master = pd.read_csv(uploaded_file)
    master = master[["カテゴリ","平均単価"]].copy()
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

# =========================
# 省力化：プリセット生成＆重み付け配分
# =========================
st.markdown("### 🔧 入力を省力化：プリセット生成 / 重み付け配分")

def even_split(total, T):
    base = total // T
    arr = [base] * T
    for i in range(total % T):
        arr[i] += 1
    return arr

def linear_increase(start, step, T):
    return [max(0, int(start + step*i)) for i in range(T)]

def cagr_series(y1, cagr, T):
    vals = [y1]
    for i in range(1, T):
        vals.append(int(round(vals[-1]*(1.0 + cagr))))
    return vals

def front_loaded(total, T):
    w = [1.2**(T-1-i) for i in range(T)]
    s = sum(w)
    raw = [total * x / s for x in w]
    return [int(round(v)) for v in raw]

def back_loaded(total, T):
    w = [1.2**i for i in range(T)]
    s = sum(w)
    raw = [total * x / s for x in w]
    return [int(round(v)) for v in raw]

year_cols = [f"Y{y}" for y in range(1, T+1)]
plan_base = master[["カテゴリ"]].copy()
for col in year_cols:
    plan_base[col] = 0
plan_base_idx = plan_base.set_index("カテゴリ")[year_cols]

with st.expander("全カテゴリに一括プリセット（まずは大づかみ）", expanded=False):
    mode_all = st.radio(
        "プロファイルを選択",
        ["毎年固定値", "線形に増やす", "CAGR成長", "合計値を均等割", "前半偏重", "後半偏重"],
        horizontal=True
    )
    if mode_all == "毎年固定値":
        val = st.number_input("毎年の追加SKU", min_value=0, step=1000, value=0)
        if st.button("全カテゴリへ適用", key="apply_all_const"):
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = [val]*T
    elif mode_all == "線形に増やす":
        start = st.number_input("Y1", min_value=0, step=1000, value=0)
        step  = st.number_input("年ごとの増分（+△）", step=1000, value=0)
        if st.button("全カテゴリへ適用", key="apply_all_linear"):
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = linear_increase(start, step, T)
    elif mode_all == "CAGR成長":
        y1   = st.number_input("Y1", min_value=0, step=1000, value=0)
        cagr = st.number_input("CAGR（例：0.10で+10%/年）", min_value=0.0, step=0.01, value=0.0, format="%.2f")
        if st.button("全カテゴリへ適用", key="apply_all_cagr"):
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = cagr_series(y1, cagr, T)
    elif mode_all == "合計値を均等割":
        total = st.number_input("T年合計SKU", min_value=0, step=10000, value=0)
        if st.button("全カテゴリへ適用", key="apply_all_even"):
            row = even_split(total, T)
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = row
    elif mode_all == "前半偏重":
        total = st.number_input("T年合計SKU", min_value=0, step=10000, value=0)
        if st.button("全カテゴリへ適用", key="apply_all_front"):
            row = front_loaded(total, T)
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = row
    elif mode_all == "後半偏重":
        total = st.number_input("T年合計SKU", min_value=0, step=10000, value=0)
        if st.button("全カテゴリへ適用", key="apply_all_back"):
            row = back_loaded(total, T)
            for cat in plan_base_idx.index:
                plan_base_idx.loc[cat] = row

with st.expander("重み付け配分（カテゴリ配分％で T年合計SKU を自動割付）", expanded=False):
    total_all = st.number_input("T年合計SKU（全カテゴリ合算）", min_value=0, step=10000, value=0, key="weighted_total")
    year_shape = st.radio("年内の配分形", ["均等（毎年同じ）", "前半偏重", "後半偏重"], horizontal=True)
    w_df = pd.DataFrame({"カテゴリ": list(plan_base_idx.index),
                         "配分％": [round(100.0/len(plan_base_idx.index), 2)] * len(plan_base_idx.index)})
    w_edit = st.data_editor(w_df, num_rows="fixed", use_container_width=True, key="weight_editor")
    if st.button("この配分で自動割付する", key="apply_weighted"):
        w = w_edit.set_index("カテゴリ")["配分％"].astype(float).clip(lower=0)
        s = w.sum()
        if s <= 0:
            st.warning("配分％の合計が0です。1つ以上のカテゴリに正の値を入れてください。")
        else:
            w = w / s
            def per_year_series(total_cat, T):
                if year_shape == "均等（毎年同じ）":
                    return even_split(int(total_cat), T)
                elif year_shape == "前半偏重":
                    return front_loaded(int(total_cat), T)
                else:
                    return back_loaded(int(total_cat), T)
            for cat, ratio in w.items():
                total_cat = int(round(total_all * ratio))
                plan_base_idx.loc[cat] = per_year_series(total_cat, T)
        st.success("重み付け配分を適用しました。下の表で微調整できます。")

# ここまでの“たたき台”を editor 初期値に反映
plan_init_idx = plan_base_idx.copy()

# =========================
# URLクエリ：保存/復元
# =========================
def df_to_token(df: pd.DataFrame) -> str:
    d = df.fillna(0).astype(float).round(6)
    payload = {"index": list(d.index), "columns": list(d.columns), "data": d.values.tolist()}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")

def token_to_df(token: str) -> pd.DataFrame:
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    p = json.loads(raw.decode("utf-8"))
    df = pd.DataFrame(p["data"], index=p["index"], columns=p["columns"])
    return df.apply(pd.to_numeric, errors="coerce").fillna(0)

def set_query_params(**kwargs):
    qp = {k: v for k, v in kwargs.items() if v is not None}
    st.query_params.clear()
    st.query_params.update(qp)

plan_token_in = st.query_params.get("plan", None)
if plan_token_in:
    try:
        restored = token_to_df(plan_token_in)
        restored = restored.reindex(index=plan_init_idx.index).reindex(columns=plan_init_idx.columns, fill_value=0)
        plan_init_idx = restored.fillna(0)
    except Exception:
        pass

# =========================
# 追加SKU計画（年別入力）
# =========================
st.markdown("### 追加SKU計画（カテゴリ別 × 年次）")
plan = st.data_editor(plan_init_idx.reset_index(), num_rows="fixed", use_container_width=True, key="plan_editor")
plan_idx = plan.set_index("カテゴリ")[year_cols]

# =========================
# 売上計算（ランプ/陳腐化）＆ 人件費
# =========================
def ramp_factor(age: int) -> float:
    if age == 0:
        return r0
    elif age == 1:
        return r1
    else:
        return r2 * (d ** (age - 2))  # 3年目以降に陳腐化 d を乗算

rows = []
for _, row in master.iterrows():
    cat   = row["カテゴリ"]
    price = float(row["平均単価"])
    added = plan_idx.loc[cat, year_cols].astype(float).values  # A[t], t=0..T-1
    sales_y = []
    for y in range(T):  # 0..T-1
        s = 0.0
        for t in range(y+1):
            age = y - t
            s += added[t] * price * q * ramp_factor(age)
        sales_y.append(s)
    rows.append({
        "カテゴリ": cat,
        **{f"Y{y+1}": sales_y[y] for y in range(T)},
        "合計売上_増分": sum(sales_y),
        "合計追加SKU": plan_idx.loc[cat, year_cols].sum()
    })
result_df = pd.DataFrame(rows)

# 年次売上（増分）と合計
total_sales_year = [result_df[f"Y{y}"].sum() for y in range(1, T+1)]
total_sales_incremental = sum(total_sales_year)
total_sku_added = int(plan_idx.sum().sum())

# 登録人件費（年次）
hours_per_sku = minutes_per_sku / 60.0
annual_hours_per_fte = hours_per_fte_month * 12

added_y = [plan_idx[f"Y{y}"].sum() for y in range(1, T+1)]
H_year  = [a * hours_per_sku for a in added_y]
H_month = [h / 12.0 for h in H_year]
FTE_mon = [math.ceil(hm / hours_per_fte_month) if hm > 0 else 0 for hm in H_month]
Cost_month = [fte * hours_per_fte_month * hourly_wage for fte in FTE_mon]
Cost_year  = [cm * 12 for cm in Cost_month]
total_cost = sum(Cost_year)

# ベース込み売上
total_sales_year_with_base = [BASE_SALES + v for v in total_sales_year]
total_sales_with_base      = BASE_SALES * T + total_sales_incremental

# 差引（増分ベース）
profit_like_year  = [total_sales_year[i] - Cost_year[i] for i in range(T)]
profit_like_total = total_sales_incremental - total_cost

# =========================
# KPI
# =========================
k1, k2, k3, k4 = st.columns(4)
k1.metric("合計 追加SKU（T年）", f"{total_sku_added:,}")
k2.metric("累計 増分売上（T年）", yen(total_sales_incremental))
k3.metric("累計 登録人件費（T年）", yen(total_cost))
k4.metric("累計 売上（ベース込み）", yen(total_sales_with_base))

# =========================
# グラフ & テーブル
# =========================
st.markdown("#### 年次売上（増分 vs ベース込み）")
chart_df = pd.DataFrame({
    "年": list(range(1, T+1)),
    "増分売上": total_sales_year,
    "合計売上（ベース込み）": total_sales_year_with_base
})
st.line_chart(chart_df.set_index("年"), height=300)

st.markdown("#### 年次サマリー（売上・登録人件費・差引・人数）")
summary_df = pd.DataFrame({
    "年": list(range(1, T+1)),
    "増分売上": total_sales_year,
    "登録人件費": Cost_year,
    "差引（増分売上−登録人件費）": profit_like_year,
    "月間必要人数": FTE_mon,
    "合計売上（ベース込み）": total_sales_year_with_base
})
show_sum = summary_df.copy()
for c in ["増分売上","登録人件費","差引（増分売上−登録人件費）","合計売上（ベース込み）"]:
    show_sum[c] = show_sum[c].round(0).astype(int)
st.dataframe(show_sum, use_container_width=True)

st.markdown("#### カテゴリ別・年次売上（ランプ適用後）")
show_cat = result_df.copy()
for y in range(1, T+1):
    show_cat[f"Y{y}"] = show_cat[f"Y{y}"].round(0).astype(int)
show_cat["合計売上_増分"] = show_cat["合計売上_増分"].round(0).astype(int)
st.dataframe(show_cat[["カテゴリ"] + [f"Y{y}" for y in range(1, T+1)] + ["合計売上_増分","合計追加SKU"]], use_container_width=True)

# =========================
# 共有リンク（URLに現在状態を保存）
# =========================
st.markdown("---")
st.subheader("🔗 シェア用リンク")
plan_token_out = df_to_token(plan_idx)
share_params = {
    "T": str(T), "q": str(q),
    "r0": str(r0), "r1": str(r1), "r2": str(r2), "d": str(d),
    "plan": plan_token_out
}
set_query_params(**share_params)
qp_encoded = urllib.parse.urlencode(share_params, doseq=False)
st.code(f"?{qp_encoded}", language="text")
st.caption("ブラウザのアドレス欄のURL（末尾に ?T=...&plan=...）をコピーして貼れば、同じ状態を再現できます。")

# =========================
# ダウンロード
# =========================
st.markdown("---")
csv_result  = show_cat.to_csv(index=False).encode("utf-8-sig")
csv_summary = summary_df.to_csv(index=False).encode("utf-8-sig")
st.download_button("結果CSV（カテゴリ×年次売上・増分）", data=csv_result, file_name="sales_by_category_year.csv", mime="text/csv")
st.download_button("サマリーCSV（年次 売上/人件費/差引/人数/ベース込み）", data=csv_summary, file_name="summary_yearly.csv", mime="text/csv")
