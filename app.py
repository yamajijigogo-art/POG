import re
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from requests.exceptions import RequestException


# =========================================================
# 基本設定
# =========================================================

st.set_page_config(
    page_title="POG管理アプリ",
    page_icon="🐎",
    layout="wide",
)

BASE_DIR = Path(__file__).resolve().parent
HORSES_CSV = BASE_DIR / "horses.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}


# =========================================================
# horses.csv 読み込み
# CSVの列：owner,horse,father,url
# =========================================================

def load_horse_master():
    if not HORSES_CSV.exists():
        st.error("horses.csv が見つかりません。app.py と同じフォルダに置いてください。")
        st.stop()

    try:
        master = pd.read_csv(
            HORSES_CSV,
            dtype=str,
            keep_default_na=False,
            encoding="utf-8-sig",
        )
    except Exception as e:
        st.error(f"horses.csv の読み込みに失敗しました：{e}")
        st.stop()

    required_columns = ["owner", "horse", "url"]
    missing_columns = [
        column for column in required_columns
        if column not in master.columns
    ]

    if missing_columns:
        st.error(
            "horses.csv に必要な列がありません："
            + ", ".join(missing_columns)
        )
        st.info("CSVの1行目は owner,horse,father,url にしてください。")
        st.stop()

    # father列がない古いCSVでも動くようにする
    if "father" not in master.columns:
        master["father"] = ""

    for column in ["owner", "horse", "father", "url"]:
        master[column] = master[column].astype(str).str.strip()

    # 空行を除外
    master = master[
        (master["owner"] != "")
        & (master["horse"] != "")
        & (master["url"] != "")
    ].copy()

    return master


# =========================================================
# 賞金文字列を「万円」単位の数値に変換
# 例：1億2,300万円 → 12300
# =========================================================

def prize_to_number(prize_text):
    if not prize_text or prize_text == "取得失敗":
        return 0

    value = str(prize_text).replace(",", "").strip()

    oku_match = re.search(r"(\d+)億", value)
    man_match = re.search(r"(\d+)万", value)

    oku = int(oku_match.group(1)) if oku_match else 0
    man = int(man_match.group(1)) if man_match else 0

    if oku_match or man_match:
        return oku * 10000 + man

    # 数字だけで取得された場合
    number_match = re.search(r"\d+", value)
    if number_match:
        try:
            return int(number_match.group(0))
        except ValueError:
            return 0

    return 0


# =========================================================
# netkeibaから賞金・通算成績を取得
# =========================================================

@st.cache_data(ttl=1800, show_spinner=False)
def get_horse_page_data(url):
    result = {
        "賞金": "取得失敗",
        "賞金数値": 0,
        "通算成績": "取得失敗",
    }

    try:
        response = requests.get(
            url,
            headers=HEADERS,
            timeout=15,
        )
        response.raise_for_status()
        response.encoding = response.apparent_encoding

        soup = BeautifulSoup(response.text, "html.parser")
        page_text = soup.get_text(" ", strip=True)

        # 賞金を取得
        prize_match = re.search(
            r"獲得賞金\s*[（(]\s*中央\s*[）)]\s*[|｜]?\s*"
            r"([\d,]+億[\d,]+万円|[\d,]+万円)",
            page_text,
        )

        if prize_match:
            prize_text = prize_match.group(1)
            result["賞金"] = prize_text
            result["賞金数値"] = prize_to_number(prize_text)

        # 通算成績を取得
        record_match = re.search(
            r"通算成績\s*[|｜]?\s*([0-9,]+戦[0-9,]+勝)",
            page_text,
        )

        if record_match:
            result["通算成績"] = record_match.group(1)
        else:
            # ページ内の表記ゆれに備えた予備検索
            fallback_match = re.search(
                r"([0-9,]+戦[0-9,]+勝)",
                page_text,
            )
            if fallback_match:
                result["通算成績"] = fallback_match.group(1)

    except (RequestException, ValueError, AttributeError) as e:
        print(f"馬データ取得エラー：{url} / {e}")
    except Exception as e:
        print(f"馬データ取得時の予期しないエラー：{url} / {e}")

    return result


# =========================================================
# 次走情報を取得
# netkeiba social API を利用
# =========================================================

@st.cache_data(ttl=1800, show_spinner=False)
def get_next_race(horse_id):
    if not horse_id:
        return "未定"

    api_url = (
        "https://db.netkeiba.com/social/"
        "api_db_horse_info_simple.html"
    )

    params = {
        "input": "UTF-8",
        "output": "json",
        "id": horse_id,
    }

    try:
        response = requests.get(
            api_url,
            params=params,
            headers=HEADERS,
            timeout=15,
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        next_race_box = soup.select_one("div.next_race_data_box_01")

        if next_race_box is None:
            return "未定"

        date_element = next_race_box.find("dd")
        race_name_element = next_race_box.select_one("span.race_name")

        if date_element is None or race_name_element is None:
            return "未定"

        date_text = date_element.get_text(" ", strip=True)
        race_name = race_name_element.get_text(" ", strip=True)

        # 年が含まれていても、表示は月日だけにする
        date_match = re.search(r"(\d{1,2})月(\d{1,2})日", date_text)

        if date_match:
            date_display = (
                f"{int(date_match.group(1))}/"
                f"{int(date_match.group(2))}"
            )
        else:
            date_display = date_text

        if not race_name:
            return "未定"

        if date_display:
            return f"{date_display} ｜ {race_name}"

        return race_name

    except (RequestException, ValueError, AttributeError) as e:
        print(f"次走情報取得エラー：{horse_id} / {e}")
        return "未定"
    except Exception as e:
        print(f"次走情報取得時の予期しないエラー：{horse_id} / {e}")
        return "未定"


# =========================================================
# 1頭分のデータをまとめる
# =========================================================

def get_data(master):
    results = []

    progress = st.progress(0)
    status = st.empty()

    total = len(master)

    for index, (_, horse_row) in enumerate(master.iterrows(), start=1):
        owner = horse_row["owner"]
        horse_name = horse_row["horse"]
        father = horse_row["father"]
        horse_url = horse_row["url"]

        status.text(f"データ取得中：{horse_name}（{index}/{total}）")

        # URLはCSVから直接受け取る。
        # 馬名でURLを再検索しないため、iloc[0]のエラーが発生しない。
        page_data = get_horse_page_data(horse_url)

        # URLから馬IDを取り出す
        horse_id_match = re.search(r"/horse/(\d+)", horse_url)
        horse_id = horse_id_match.group(1) if horse_id_match else ""

        next_race = get_next_race(horse_id)

        results.append({
            "owner": owner,
            "馬名": horse_name,
            "父": father,
            "賞金": page_data["賞金"],
            "賞金数値": page_data["賞金数値"],
            "通算成績": page_data["通算成績"],
            "次走": next_race,
            "url": horse_url,
        })

        progress.progress(index / total if total else 1)

    status.empty()
    progress.empty()

    result_df = pd.DataFrame(results)

    if not result_df.empty:
        result_df = result_df.sort_values(
            by="賞金数値",
            ascending=False,
        ).reset_index(drop=True)

        result_df["順位"] = result_df.index + 1

    return result_df


# =========================================================
# 表示用関数
# =========================================================

def show_horse_card(row):
    horse_name = str(row["馬名"])
    father = str(row["父"]) if row["父"] else "未登録"
    prize = str(row["賞金"])
    record = str(row["通算成績"])
    next_race = str(row["次走"])
    horse_url = str(row["url"])
    rank = int(row["順位"])

    with st.container(border=True):
        st.markdown(f"### {rank}位　[{horse_name}]({horse_url})")
        st.caption(f"父：{father}")

        col1, col2 = st.columns(2)

        with col1:
            st.metric("獲得賞金", prize)

        with col2:
            st.metric("通算成績", record)

        st.write(f"**次走：** {next_race}")


def show_owner_section(result_df, owner):
    owner_df = result_df[
        result_df["owner"].astype(str).str.strip() == owner
    ].copy()

    st.subheader(f"{owner}オーナー")

    if owner_df.empty:
        st.info("このオーナーの登録馬はいません。")
        return

    owner_total = owner_df["賞金数値"].sum()
    st.metric("オーナー獲得賞金合計", f"{owner_total:,}万円")

    display_mode = st.session_state.get("display_mode", "カード")

    if display_mode == "カード":
        for _, row in owner_df.iterrows():
            show_horse_card(row)

    else:
        table_df = owner_df[
            ["順位", "馬名", "父", "賞金", "通算成績", "次走", "url"]
        ].copy()

        st.dataframe(
            table_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "順位": st.column_config.NumberColumn("順位", format="%d位"),
                "馬名": st.column_config.TextColumn("馬名"),
                "父": st.column_config.TextColumn("父"),
                "賞金": st.column_config.TextColumn("賞金"),
                "通算成績": st.column_config.TextColumn("通算成績"),
                "次走": st.column_config.TextColumn("次走"),
                "url": st.column_config.LinkColumn(
                    "netkeiba",
                    display_text="馬ページ",
                ),
            },
        )


# =========================================================
# アプリ本体
# =========================================================

st.title("🐎 POG 管理アプリ")
st.caption("登録馬の賞金・成績・次走をまとめて確認できます。")

master_df = load_horse_master()

# サイドバー
st.sidebar.header("表示設定")

st.sidebar.radio(
    "表示形式",
    ["カード", "表"],
    key="display_mode",
)

if st.sidebar.button("🔄 データを更新", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.sidebar.caption(
    "データはnetkeibaから取得します。"
    "取得結果は一定時間キャッシュされます。"
)

# データ取得
with st.spinner("登録馬のデータを確認しています..."):
    result_df = get_data(master_df)

if result_df.empty:
    st.warning("表示できる馬データがありません。horses.csvを確認してください。")
    st.stop()

# 全体サマリー
st.subheader("全体ランキング")

total_prize = int(result_df["賞金数値"].sum())
st.metric("全登録馬の獲得賞金合計", f"{total_prize:,}万円")

# 賞金TOP5
st.subheader("🏆 賞金 TOP 5")

top5 = result_df.head(5)

for _, row in top5.iterrows():
    st.write(
        f"**{int(row['順位'])}位　[{row['馬名']}]({row['url']})**"
        f"　—　{row['賞金']}"
        f"　（{row['owner']}オーナー）"
    )

st.divider()

# オーナー別表示
owner_tabs = st.tabs(["Aオーナー", "Bオーナー", "Cオーナー"])

for tab, owner in zip(owner_tabs, ["A", "B", "C"]):
    with tab:
        show_owner_section(result_df, owner)

# データ取得状況
with st.expander("データ取得状況"):
    failed_prize = result_df[result_df["賞金"] == "取得失敗"]

    st.write(f"登録頭数：{len(result_df)}頭")
    st.write(f"賞金取得失敗：{len(failed_prize)}頭")

    if not failed_prize.empty:
        st.warning(
            "以下の馬は賞金を取得できませんでした。"
            "netkeiba側の表示やアクセス状況によって取得できない場合があります。"
        )
        st.dataframe(
            failed_prize[["owner", "馬名", "url"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "url": st.column_config.LinkColumn(
                    "netkeiba",
                    display_text="馬ページ",
                )
            },
        )
