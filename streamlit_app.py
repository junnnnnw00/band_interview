#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import io
import hashlib
import uuid
import pandas as pd
import streamlit as st

from schedule_core import schedule_from_csv, pivot_timetable

st.set_page_config(page_title="밴드 면접 자동 배정기", layout="wide")

st.title("🎸 밴드 면접 자동 배정기")
st.caption("CSV(구글폼 응답) 업로드 → 자동 배정 → 시간표(그리드/리스트) 확인 → 직접 수정 → 엑셀/CSV로 다운로드")

with st.expander("사용 흐름", expanded=False):
    st.markdown(
        """
1) **응답 CSV 업로드**  
2) (선택) **기존 시간표 업로드(잠금/고정)** → 이미 배정한 사람/시간은 유지한 채 **새 지원자만** 남는 슬롯에 자동 배정  
3) 자동 생성된 **시간표 확인(연락처 한눈에)**  
4) (선택) **직접 수정**(세션/이름/연락처/시간 등)  
5) **엑셀/CSV 다운로드**
        """
    )

# Sidebar inputs
st.sidebar.header("입력")
csv_file = st.sidebar.file_uploader("응답 CSV 업로드", type=["csv"])

lock_file = st.sidebar.file_uploader("기존 시간표(선택, 잠금/고정)", type=["xlsx", "csv"])
year = st.sidebar.number_input(
    "연도(선택: 0이면 자동 추정)",
    min_value=0, max_value=2100, value=0, step=1,
    help="0으로 두면 CSV 타임스탬프에서 연도를 자동 추정합니다."
)
year = None if int(year) == 0 else int(year)
rerun = st.sidebar.button("🔄 다시 배정하기", use_container_width=True)


def file_bytes_and_hash(uploaded):
    if uploaded is None:
        return None, None
    b = uploaded.getvalue()
    h = hashlib.sha256(b).hexdigest()
    return b, h

csv_bytes, csv_hash = file_bytes_and_hash(csv_file)
lock_bytes, lock_hash = file_bytes_and_hash(lock_file)

# Auto-rebuild when uploaded files change (prevents "old people still showing" bug)
if "last_csv_hash" not in st.session_state:
    st.session_state["last_csv_hash"] = None
if "last_lock_hash" not in st.session_state:
    st.session_state["last_lock_hash"] = None
if "editor_key" not in st.session_state:
    st.session_state["editor_key"] = "editor"

files_changed = (csv_hash != st.session_state["last_csv_hash"]) or (lock_hash != st.session_state["last_lock_hash"])
if files_changed and csv_file is not None:
    # Reset before rebuilding so UI doesn't keep old state
    st.session_state["schedule_df"] = pd.DataFrame()
    st.session_state["raw_schedule_df"] = pd.DataFrame()
    st.session_state["editor_key"] = f"editor_{uuid.uuid4().hex}"
    st.session_state["last_csv_hash"] = csv_hash
    st.session_state["last_lock_hash"] = lock_hash
    # Trigger rebuild
    # (We call build_schedule later, after it's defined.)


if "schedule_df" not in st.session_state:
    st.session_state["schedule_df"] = pd.DataFrame()
if "raw_schedule_df" not in st.session_state:
    st.session_state["raw_schedule_df"] = pd.DataFrame()

def load_lock_df(uploaded):
    if uploaded is None:
        return None
    if uploaded.name.lower().endswith(".csv"):
        return pd.read_csv(uploaded)
    else:
        return pd.read_excel(uploaded)

def build_schedule():
    if csv_file is None:
        return
    lock_df = load_lock_df(lock_file)
    try:
        out = schedule_from_csv(csv_bytes, year=year, lock_schedule_df=lock_df)
        st.session_state["raw_schedule_df"] = out.copy()
        st.session_state["schedule_df"] = out.copy()
    except Exception as e:
        st.error(f"배정 중 오류가 발생했습니다: {e}")

if files_changed:
    build_schedule()

if rerun:
    build_schedule()

if csv_file is not None and st.session_state["schedule_df"].empty:
    build_schedule()

schedule_df = st.session_state["schedule_df"]

if csv_file is None:
    st.info("왼쪽 사이드바에서 **응답 CSV**를 업로드해줘.")
    st.stop()

if schedule_df.empty:
    st.warning("시간표가 비어 있어. (배정 실패 또는 CSV 파싱 실패)")
    st.stop()

# Validation helpers
def validate(df: pd.DataFrame):
    issues = []
    if df.empty:
        return issues
    # Duplicate timeslot conflict
    key_cols = ["date", "start_time", "end_time"]
    if all(c in df.columns for c in key_cols):
        dup = df.groupby(key_cols).size().reset_index(name="n")
        bad = dup[dup["n"] > 1]
        if not bad.empty:
            issues.append(("겹치는 슬롯이 있어요(동시간 중복).", bad))
    # Missing critical fields
    for col in ["session", "name", "phone"]:
        if col in df.columns:
            miss = df[df[col].astype(str).str.strip().eq("")]
            if not miss.empty:
                issues.append((f"'{col}'이 비어있는 행이 있어요.", miss[["date","start_time","end_time","session","name","phone"]]))
    return issues

tab1, tab2, tab3 = st.tabs(["🗓️ 시간표(그리드)", "📋 리스트(표)", "✏️ 수정 & 다운로드"])

with tab1:
    grid = pivot_timetable(schedule_df)
    st.subheader("시간표(그리드)")
    st.caption("셀: '세션 | 이름 | 전화번호'")
    st.dataframe(grid, use_container_width=True, height=650)

with tab2:
    st.subheader("리스트(표)")
    # Filters
    c1, c2, c3 = st.columns([2,2,3])
    with c1:
        day_filter = st.multiselect("날짜/요일 필터", sorted(schedule_df["day"].unique().tolist()))
    with c2:
        session_filter = st.multiselect("세션 필터", sorted(schedule_df["session"].unique().tolist()))
    with c3:
        q = st.text_input("검색(이름/연락처/세션)", "")
    view = schedule_df.copy()
    if day_filter:
        view = view[view["day"].isin(day_filter)]
    if session_filter:
        view = view[view["session"].isin(session_filter)]
    if q.strip():
        qq = q.strip()
        mask = (
            view["name"].astype(str).str.contains(qq, na=False)
            | view["phone"].astype(str).str.contains(qq, na=False)
            | view["session"].astype(str).str.contains(qq, na=False)
        )
        view = view[mask]
    st.dataframe(view, use_container_width=True, height=650)

with tab3:
    st.subheader("직접 수정")
    st.caption("필요하면 시간/세션/이름/연락처를 바로 수정해도 돼. 수정 후 아래에서 겹침(중복) 검사를 해줘!")

    edited = st.data_editor(
        schedule_df,
        use_container_width=True,
        num_rows="dynamic",
        key=st.session_state["editor_key"],
        hide_index=True,
        column_config={
            "locked": st.column_config.CheckboxColumn("locked(고정)", help="체크는 참고용(자동배정과 별개)."),
        }
    )
    st.session_state["schedule_df"] = edited

    st.markdown("---")
    st.subheader("검사(겹침/누락)")
    issues = validate(edited)
    if not issues:
        st.success("문제 없음 ✅")
    else:
        for msg, detail in issues:
            st.error(msg)
            st.dataframe(detail, use_container_width=True)

    st.markdown("---")
    st.subheader("다운로드")

    # CSV download
    csv_buf = io.StringIO()
    edited.to_csv(csv_buf, index=False, encoding="utf-8-sig")
    st.download_button(
        "⬇️ CSV 다운로드",
        data=csv_buf.getvalue().encode("utf-8-sig"),
        file_name="interview_schedule.csv",
        mime="text/csv",
        use_container_width=True
    )

    # Excel download
    xlsx_buf = io.BytesIO()
    with pd.ExcelWriter(xlsx_buf, engine="openpyxl") as writer:
        edited.to_excel(writer, index=False, sheet_name="Schedule")
        # Also add grid
        grid = pivot_timetable(edited)
        grid.to_excel(writer, sheet_name="Timetable")
    st.download_button(
        "⬇️ Excel(.xlsx) 다운로드",
        data=xlsx_buf.getvalue(),
        file_name="interview_schedule.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True
    )

st.sidebar.markdown("---")
st.sidebar.caption("Tip: 기존 시간표를 업로드하면(잠금) 새 지원자만 남는 슬롯에 추가 배정 가능")
