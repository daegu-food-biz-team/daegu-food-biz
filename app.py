"""DAEGU FOOD BIZ · HTML/SVG interface hosted at the existing Streamlit Cloud URL.
The local SVG map handles clicks without rerunning Streamlit; CSV/GeoJSON
inputs refresh when files change. Gemini reports use Streamlit Secrets.
"""
from __future__ import annotations
import json
import os
import re
import time
import random
from urllib.parse import urlsplit, urlunsplit, urlencode
import requests
from html import escape
from pathlib import Path
import pandas as pd
import streamlit as st
from data_access import read_files, load_geometry, map_features, bound_extent
from report_pdf import make_report_pdf

ROOT=Path(__file__).resolve().parent
st.set_page_config(page_title='DAEGU FOOD BIZ · 대구 외식 상권',page_icon='◼',layout='wide',initial_sidebar_state='collapsed')
st.markdown('''<style>
html,body,[data-testid="stAppViewContainer"],[data-testid="stApp"]{background:#fafafa!important;color:#111214!important}
#MainMenu,footer[data-testid="stFooter"],header[data-testid="stHeader"],[data-testid="stDecoration"],[data-testid="stToolbar"],.stAppDeployButton{visibility:hidden!important;height:0!important;min-height:0!important}
[data-testid="stMainBlockContainer"],.block-container{max-width:100%!important;padding:0!important;margin:0!important}
[data-testid="stVerticalBlock"]{gap:0!important}
[data-testid="stIFrame"],iframe{border:0!important;border-radius:0!important}
[data-testid="stAppViewContainer"]{overflow-x:hidden!important}
</style>''',unsafe_allow_html=True)

def file_signature():
    paths=[ROOT/'data/officer_dongs.csv',ROOT/'data/founder_cafe.csv',ROOT/'data/unit_hjd_map.csv',ROOT/'geo/daegu_hjd_ver20261001.geojson',ROOT/'geo/daegu_boundary_web.geojson',ROOT/'llm/report_input_example.json',ROOT/'preview_quick_open.html']
    return tuple((str(p.relative_to(ROOT)),p.stat().st_size,p.stat().st_mtime_ns) for p in paths)

def _update_legend_in_streamlit_html(html: str) -> str:
    """Apply the compact officer map legend while leaving all other UI intact.

    This runs on the existing HTML template loaded by the Streamlit app, so only
    app.py needs to be uploaded to GitHub. Founder legend and map/LLM handlers
    are unchanged.
    """
    markers = (
        '  return `<section class="legend-compact" aria-label="동별 병목 지도 색상 범례">',
        '  return `<section class="legend-compact" aria-label="동별 병목 진단 지도 색상 범례">',
    )
    start = next((html.find(x) for x in markers if html.find(x) >= 0), -1)
    if start < 0:
        return html  # Keep the app operable if an unrelated template is deployed.
    end_marker = '  </section>`;'
    end_start = html.find(end_marker, start)
    if end_start < 0:
        return html
    end = end_start + len(end_marker)
    new_legend = r'''  return `<section class="legend-compact" aria-label="동별 병목 지도 색상 범례">
    <div class="legend-heading"><strong>색상 기준</strong></div>
    <div class="dfb-legend-top-row">
      <div class="dfb-legend-entry-line legend-palette"><span class="palette-label palette-entry">진입 병목</span>${['높음','보통','낮음'].map(c=>`<span><i class="swatch" style="background:${confColors['진입 병목'][c]}"></i>${c}</span>`).join('')}</div>
      <div class="dfb-legend-gray-line">
        <strong>회색 지역</strong>
        <span><i class="swatch" style="background:#C4CDD8"></i>정체 동 아님 / 자료 미제공</span>
        <span><i class="swatch" style="background:#A7B0BB"></i>읍·면 (병목 진단 범위 밖)</span>
      </div>
    </div>
    <div class="dfb-legend-survival-line legend-palette"><span class="palette-label palette-survival">생존 병목</span>${['높음','보통','낮음'].map(c=>`<span><i class="swatch" style="background:${confColors['생존 병목'][c]}"></i>${c}</span>`).join('')}</div>
    <div class="legend-description-group">
      <div class="legend-description-line"><strong>진입 병목</strong><span>기존 점포 생존에 비해 신규 진입이 상대적으로 적은 유형</span></div>
      <div class="legend-description-line"><strong>생존 병목</strong><span>신규 진입에 비해 점포 생존 안정성이 상대적으로 취약한 유형</span></div>
    </div>
    <div class="legend-confidence"><strong>색 진하기</strong> · 모델 확신도(과거 적중률 기준), 개별 동의 성공 확률은 아닙니다.</div>
  </section>`;'''
    html = html[:start] + new_legend + html[end:]
    css = r'''
<style id="dfb-officer-legend-singlefile">
  /* Readable medium-size map legend; other UI styles unchanged. */
  .legend-compact .legend-heading strong{font-size:15px!important;font-weight:850!important;line-height:1.4}
  .dfb-legend-top-row{display:flex;align-items:center;gap:8px 24px;flex-wrap:wrap;margin:0 0 10px}
  .dfb-legend-entry-line{display:flex!important;flex:0 1 auto!important;align-items:center!important;gap:8px 12px!important;flex-wrap:wrap!important}
  .dfb-legend-entry-line>span{white-space:nowrap!important}
  .legend-compact .legend-palette{font-size:13px!important;line-height:1.5!important}
  .legend-compact .legend-palette .palette-label{font-size:15px!important;font-weight:850!important;line-height:1.5!important}
  .legend-compact .legend-palette>span:not(.palette-label){font-size:13px!important;font-weight:650!important}
  .legend-compact .swatch{width:15px!important;height:15px!important;margin-right:6px!important;vertical-align:-2px!important}
  .dfb-legend-gray-line{display:flex;align-items:center;flex:0 1 auto;gap:6px 14px;flex-wrap:wrap;white-space:normal;font-size:13px!important;color:#4a515a;font-weight:650;line-height:1.5}
  .dfb-legend-gray-line strong{border-left:3px solid #929bab;padding-left:9px;white-space:nowrap;color:#222832;font-size:15px!important;font-weight:850!important}
  .dfb-legend-gray-line>span{display:inline-flex;align-items:center;gap:4px;white-space:nowrap;font-size:13px!important}
  .dfb-legend-gray-line .swatch{margin-right:0!important;flex:none}
  .dfb-legend-survival-line{display:flex!important;align-items:center!important;gap:8px 12px!important;flex-wrap:wrap!important}
  .dfb-legend-survival-line>span{white-space:nowrap!important}
  .legend-compact .dfb-legend-top-row + .dfb-legend-survival-line{margin-top:0!important}
  .legend-compact .legend-description-line{font-size:12px!important;line-height:1.6!important}
  .legend-compact .legend-confidence{font-size:11px!important}
  @media(max-width:1200px){
    .dfb-legend-top-row{flex-wrap:wrap;gap:9px 20px}
    .dfb-legend-gray-line{padding-left:0;max-width:100%;overflow-wrap:anywhere}
  }
  @media(max-width:640px){
    .dfb-legend-gray-line{gap:6px 10px;max-width:100%}
    .dfb-legend-entry-line,.dfb-legend-survival-line{flex-wrap:wrap!important}
  }
</style>'''
    return html.replace('</head>', css + '</head>', 1)


def _fix_missing_map_regions(html: str) -> str:
    # Render legal-dong polygons even when analysis data is absent.
    replacements = [
        (
            "let opts=units.filter(u=>stats.gu==='대구 전체'||off[u].gu===stats.gu);",
            "let opts=[...new Set(DATA.geo.features.map(ft=>ft.properties.UNIT).filter(Boolean))].filter(u=>stats.gu==='대구 전체'||u.startsWith(stats.gu+' ')).sort((a,b)=>a.localeCompare(b,'ko'));",
        ),
        (
            "function officerPanel(){const r=off[stats.unit],is=r.diagnosis_scope.startsWith('진단');",
            "function officerPanel(){const r=off[stats.unit];if(!r)return missingUnitPanel(stats.unit);const is=r.diagnosis_scope.startsWith('진단');",
        ),
        (
            "function cafePanel(){const r=founders[stats.unit];if(!r)return '<div class=\"note\">자료 미제공</div>';",
            "function cafePanel(){const r=founders[stats.unit];if(!r)return missingUnitPanel(stats.unit);",
        ),
        (
            "function chooseUnit(u){\n if(!off[u])return;",
            "function chooseUnit(u){\n if(!u)return;",
        ),
        (
            "if(p&&p.UNIT&&off[p.UNIT]){chooseUnit(p.UNIT);}",
            "if(p&&p.UNIT){chooseUnit(p.UNIT);}",
        ),
    ]
    for old, new in replacements:
        if html.count(old)!=1:
            raise ValueError('지도 연결 패치 대상이 예상과 다릅니다: '+old[:70])
        html=html.replace(old,new,1)
    extra = '''function missingUnitPanel(u){
 const pos=u.indexOf(' '),gu=pos>=0?u.slice(0,pos):'',dong=pos>=0?u.slice(pos+1):u;
 return `<div class="map-title">지역 분석</div><div class="detail-panel"><div class="detail-overline">${safe(gu)}</div><div class="detail-title">${safe(dong)}</div><div class="warning" style="margin-top:18px">분석 자료 없음</div><div class="body-note" style="margin-top:10px;line-height:1.7">지도 경계는 제공되지만 이 지역은 현재 외식 점포 분석 CSV에 포함되지 않았습니다. 병목 진단·점포 현황을 표시하지 않습니다.</div></div>`;
}
'''
    anchor='function officerPanel(){'
    if html.count(anchor)!=1:
        raise ValueError('지역 분석 패널을 찾지 못했습니다.')
    return html.replace(anchor,extra+anchor,1)

def _add_status_missing_data_legend(html: str) -> str:
    """Show the actual missing-analysis polygon color in the status-map legend.

    This is a presentation-only modification to the HTML rendered inside the
    existing Streamlit app. The other maps, data, and reporting are unchanged.
    """
    # The template's status branch renders five growth-rate bins. Add only the
    # missing-analysis key (used when there is a polygon but no officer CSV row).
    key = "if(stats.layer==='status')return `<section"
    begin = html.find(key)
    if begin < 0:
        raise ValueError('점포 증감률 지도 범례를 찾을 수 없습니다.')
    end = html.find('  </section>`;', begin)
    if end < 0:
        raise ValueError('점포 증감률 지도 범례 끝을 찾을 수 없습니다.')
    legend = html[begin:end]
    tag = '</div>'
    # Last closing div before section end closes the existing legend-palette.
    place = legend.rfind(tag)
    if place < 0 or 'legend-palette' not in legend:
        raise ValueError('점포 증감률 색인 구조가 예상과 다릅니다.')
    add = ('\n    <div class="legend-meta-row" style="margin-top:9px">'
           '<span><i class="swatch" style="background:#C4CDD8"></i>'
           '<strong>분석 미제공</strong></span></div>')
    if '분석 미제공</strong>' in legend:
        return html  # idempotent
    return html[:begin + place + len(tag)] + add + html[begin + place + len(tag):]


@st.cache_data(show_spinner=False)
def html_from_sources(signature):
    html=(ROOT/'preview_quick_open.html').read_text(encoding='utf-8')
    # Refresh the data-information toggle wording without editing the HTML file.
    # Preserve the underlying dataset, model, map and report functions.
    original_source_text = (
        ' 데이터: 조원 제공 인허가·인구 분석 결과 및 2025년 기준 모델 v2 결과<br>\n'
        ' 모델의 병목 유형 과거 적중률 약 70%. 개별 상권 성공률·매출 예측·정책 우선순위가 아닙니다.'
    )
    revised_source_text = (
        ' 활용 데이터: 인허가·인구 분석 자료 및 2025년 기준 병목 진단 모델(v2) 결과<br>\n'
        ' 모델 정보: 과거 자료 기준 병목 유형 분류 적중률은 약 70%입니다. '
        '이 수치는 개별 상권의 성공 확률이나 정책 지원 우선순위를 의미하지 않습니다.'
    )
    if html.count(original_source_text) != 1:
        raise ValueError('데이터 정보 문구 위치가 예상과 다릅니다. HTML 템플릿을 확인해 주세요.')
    html = html.replace(original_source_text, revised_source_text, 1)
    # The model limitation remains in the expandable data information section,
    # so remove the duplicate disclaimer displayed below the officer map.
    bottom_disclaimer = (
        '<div class="body-note">과거 병목 유형 적중률 70%. '
        '단순 폐업률 규칙보다 우월하다는 근거는 없으며 '
        '지원 우선순위는 별도 현황을 보고 판단합니다.</div>'
    )
    if html.count(bottom_disclaimer) != 1:
        raise ValueError('지도 하단 중복 안내문 위치가 예상과 다릅니다. HTML 템플릿을 확인해 주세요.')
    html = html.replace(bottom_disclaimer, '', 1)
    html=_fix_missing_map_regions(_update_legend_in_streamlit_html(html))
    html=_add_status_missing_data_legend(html)
    # Founder-only: separate 'no data' grey from the 63–69% survival band.
    # Update both the actual polygon fill and its legend swatch.
    html=html.replace(
        "if(role==='founder'){if(!f)return '#E4E8EC';",
        "if(role==='founder'){if(!f)return '#A7B0BC';", 1)
    html=html.replace(
        'style="background:#E4E8EC"></i><strong>회색</strong> · 자료 없음',
        'style="background:#A7B0BC"></i><strong>회색</strong> · 자료 없음', 1)
    officer,founder,mapping=read_files()
    geometry,mode=load_geometry()
    geo,stats=map_features(officer,founder,mapping,geometry,mode)
    # Preserve the real legal-dong unit even for 68 locations without analysis
    # results. This is display metadata only; no predictions are fabricated.
    if mode=='legal':
        for mapped_ft, raw_ft in zip(geo['features'],geometry['features']):
            raw_unit=str((raw_ft.get('properties') or {}).get('unit') or '').strip()
            if raw_unit and not mapped_ft['properties'].get('UNIT'):
                mapped_ft['properties']['UNIT']=raw_unit
                mapped_ft['properties']['PHYSICAL_NAME']=raw_unit
                mapped_ft['properties']['NO_OFFICER_DATA']=True
    def rows(df):
        return [{k:(None if pd.isna(v) else v.item() if hasattr(v,'item') else v) for k,v in d.items()} for d in df.to_dict('records')]
    payload={'officer':rows(officer),'founder':rows(founder),'geo':geo,'bounds':bound_extent(geo),'stats':stats,'examples':json.loads((ROOT/'llm/report_input_example.json').read_text('utf-8')),'geomMode':mode}
    encoded=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e')
    start=html.index('const DATA=')
    stop=html.index(';\nconst REPORT_BASE=',start)
    return html[:start]+'const DATA='+encoded+html[stop:]

# Defer loading the heavy SVG map/HTML until a map route is requested.
# New-tab reports should not rebuild the map before showing their own content.

# v1.1: Secure report route. Existing HTML/SVG UI remains unchanged.
GEMINI_MODEL = 'gemini-3.5-flash-lite'   # verified free-tier text generation model

def _value(x):
    return None if pd.isna(x) else x.item() if hasattr(x, 'item') else x

def _pct(x, signed=False):
    if x is None or pd.isna(x):
        return '자료 없음'
    n = float(x) * 100
    return f'{n:+.1f}%' if signed else f'{n:.1f}%'

def _key():
    try:
        return str(st.secrets.get('GEMINI_API_KEY', '')).strip()
    except Exception:
        return os.environ.get('GEMINI_API_KEY', '').strip()

def _free_confirmed():
    try:
        value = st.secrets.get('GEMINI_FREE_TIER_CONFIRMED', False)
    except Exception:
        value = os.environ.get('GEMINI_FREE_TIER_CONFIRMED', '')
    return str(value).lower() in ('true', '1', 'yes')

# Policies transcribed from the team's 2026-11-28 policy-recommendation document.
# This is a reference catalog, NOT an independently verified active-grant database.
# All source links are taken from clickable references embedded in that document.
_POLICY_CATALOG = json.loads('[{"id": "E01", "area": "전국", "status": "서비스 안내", "name": "소상공인 지식배움터", "eligible": "예비창업자·소상공인", "rules": "R1 담당자 / R2 예비창업자 / R5 담당자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "원가·마케팅 등 해당 과정을 안내한다. 개별 과정의 수강 일정은 별도이다.", "agency": "소상공인시장진흥공단", "url": "https://edu.sbiz.or.kr/edu/main/main.do"}, {"id": "E02", "area": "대구", "status": "회차 확인", "name": "유망 예비창업자 창업교육", "eligible": "예비·창업 6개월 미만", "rules": "R1 담당자 / R2 예비창업자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "재단 교육 일정을 안내한다. 수료가 보증 승인을 뜻하지 않는다.", "agency": "대구신용보증재단 기업성장지원센터", "url": "https://www.dgsinbo.or.kr/page/10138/10124.tc"}, {"id": "E03", "area": "전국", "status": "종료 09.17", "name": "모두의 창업 프로젝트 로컬트랙 2차", "eligible": "예비·업력 7년 이내 창업자", "rules": "R1 담당자 / R5 담당자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "사업화·교육 사례이다. 1차와 2차 자격이 다르다.", "agency": "중소벤처기업부", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000125611"}, {"id": "E04", "area": "대구 서구", "status": "종료 06.11", "name": "성장 창업사업화 지원", "eligible": "예비·3년 이내 초기기업", "rules": "R1 담당자 / R5 담당자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "사업화·멘토링 사례이다. 별도 성장플러스 사업과 구분한다.", "agency": "달구벌여성인력개발센터 살맛나는 서구팀", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000122213"}, {"id": "E05", "area": "달서구 운영", "status": "종료 06.05", "name": "공유 플랫폼 맞춤형 창업 인큐베이팅", "eligible": "외식업 창업 희망자", "rules": "R1 담당자 / R2 예비창업자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "달서구 거주 39세 이하는 우선 대상이다. 거주지를 필수로 처리하지 않는다.", "agency": "달서구·계명문화대학교 산학협력단", "url": "https://food.kmcu.ac.kr/kr/index.php?idx=302688&mode=view&pCode=notice"}, {"id": "E06", "area": "중구 서문·북구 칠성 야시장", "status": "종료 06.17", "name": "서문·칠성 야시장 매대운영자 추가 모집", "eligible": "지정 매대 신청자", "rules": "P1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "선택 지역의 창업공간 운영 사례이다. 호실과 공간 용도를 공고에서 확인한다.", "note": "매대 판매 사례이다. 시장 운영기간과 모집기간을 구분한다.", "agency": "대구전통시장진흥재단", "url": "https://dtmsa.or.kr/announcement/929"}, {"id": "E07", "area": "전국", "status": "상담 안내", "name": "미소금융 창업자금 중 임차보증금", "eligible": "저소득·저신용 등 요건 충족 예비창업자", "rules": "L1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "선택 지역·업종의 창업 준비 과정에서 검토할 수 있는 지원정보이다.", "note": "소득·신용·자기자금·잔금 지급 시점은 이용자 확인이 필요하다.", "agency": "서민금융진흥원·미소금융 지점", "url": "https://mmc.kinfa.or.kr/view/pdt/KFA_PDT_04010000"}, {"id": "E08", "area": "대구 남구", "status": "종료 11.12", "name": "남구다운 청년 창업 지원사업", "eligible": "남구 본사 예정 청년 개인·팀", "rules": "R1 담당자 / R5 담당자 중 해당 화면의 조건 충족", "reason": "신규 진입 활력이 상대적으로 약해 창업 준비를 돕는 지원을 검토한다.", "note": "시제품·임차료 등 사업화 사례이다. 모든 외식업을 적격 처리하지 않는다.", "agency": "대구경북고용복지연구원", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000127126"}, {"id": "E09", "area": "중구 서문시장 동산상가 4층", "status": "종료 06.30", "name": "서문시장 동산상가 옥상 간편식 셀러", "eligible": "예비창업자·소상공인", "rules": "P1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "선택 지역의 창업공간 운영 사례이다. 호실과 공간 용도를 공고에서 확인한다.", "note": "사용료 없는 지정 매대의 운영 사례이다. 상설 빈 점포나 현재 공실로 표시하지 않는다.", "agency": "동산상가 번영회", "url": "https://www.dtmsa.or.kr/announcement/928?page=1"}, {"id": "E10", "area": "전국", "status": "공고 대기", "name": "여성가장창업자금", "eligible": "소득·부양가족 요건 충족 여성가장", "rules": "L1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "선택 지역·업종의 창업 준비 과정에서 검토할 수 있는 지원정보이다.", "note": "여성가장·부양가족·소득·업종 제한을 확인한다. 금액은 최신 공고 확인 전 표시를 보류한다.", "agency": "한국여성경제인협회 사업장 예정지 관할 지회", "url": "https://busan.wbiz.or.kr/biz/funds.do"}, {"id": "E11", "area": "대구 북성로 연계", "status": "공고 기간 내 ~11.30 16:00", "name": "로컬창업타운 대구 입주기업 1차 모집", "eligible": "로컬분야 예비창업자·창업기업·지역 소상공인", "rules": "L1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "지역 기반 브랜드를 기획할 사무공간·멘토링 정보를 제시한다.", "note": "로컬 아이템·업력 등은 공고 요건이다. 사무공간 수요에 한정하며 조리 공간 추천에서는 제외한다.", "agency": "대구창조경제혁신센터 로컬창업팀", "url": "https://startup.daegu.go.kr/index.do?menu_id=00002552&menu_link=%2Ffront%2Fproject%2FprojectFrontDetail.do%3Fproject_id%3DPROJECT_00005101"}, {"id": "E12", "area": "달성군 지정 시장·호실", "status": "종료 10.23", "name": "화원시장·현풍백년도깨비시장 청년몰 점포 모집", "eligible": "시장 입점 희망자", "rules": "P1 담당자·예비창업자 중 해당 화면의 조건 충족", "reason": "달성군의 지정 시장 점포 모집 사례이다. 군 지역에서는 병목 분석과 연결하지 않는다.", "note": "지역 정책 사례로만 제공한다. 군 지역의 병목 진단과 연결하지 않는다. 달성군 공식 블로그의 재게시본을 확인한 항목이다.", "agency": "달성군 민생경제과 지역민생팀", "url": "https://www.welfarehello.com/community/hometownNews/%ED%99%94%EC%9B%90%EC%8B%9C%EC%9E%A5%ED%98%84%ED%92%8D%EB%B0%B1%EB%85%84%EB%8F%84%EA%B9%A8%EB%B9%84%EC%8B%9C%EC%9E%A5-%EC%B2%AD%EB%85%84%EB%AA%B0-%EC%A0%90%ED%8F%AC-%EB%AA%A8%EC%A7%91--b081b720-31d5-4426-aa9a-0748e44b6a08"}, {"id": "E13", "area": "전국", "status": "개별 공고 확인", "name": "혁신 소상공인 창업지원(통합계획)", "eligible": "혁신 아이디어 기반 창업 희망자", "rules": "H1 담당자 중 해당 화면의 조건 충족", "reason": "세부 모집공고 또는 적용 조건을 확인할 참고 사업이다.", "note": "통합계획을 개별 모집으로 표시하지 않는다. 로컬트랙과 공고번호·회차를 대조한다.", "agency": "중소벤처기업부·소상공인시장진흥공단", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000117016"}, {"id": "S01", "area": "전국", "status": "종료 02.27", "name": "희망리턴패키지 재기사업화(경영개선)", "eligible": "경영위기 요건 충족 소상공인", "rules": "R3 담당자 중 해당 화면의 조건 충족", "reason": "영업 지속의 상대적 취약성을 고려해 지역 점포의 경영개선 지원을 검토한다.", "note": "개별 점포의 매출 감소 등 위기 요건을 확인한다.", "agency": "중소벤처기업부·소상공인시장진흥공단", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000117907"}, {"id": "S02", "area": "전국", "status": "잔여 예산 확인", "name": "소상공인 고용보험료 지원", "eligible": "자영업자 고용보험 가입 소상공인", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "대표자의 자영업자 고용보험 가입·납부 여부를 확인한다.", "agency": "중소벤처기업부·소상공인시장진흥공단", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000117022"}, {"id": "S03", "area": "대구", "status": "잔여 예산 확인", "name": "대구 중소기업경영안정자금(3차 변경)", "eligible": "세부 자금 요건 충족 사업자", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "세부 자금·대출·보증·상환·중복지원 요건을 확인한다.", "agency": "대구시 경제정책과·대구신용보증재단", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000127748"}, {"id": "S04", "area": "대구·동구 제외", "status": "잔여 정원 확인", "name": "QR 다국어 메뉴판 제작", "eligible": "공고 지정 식음료 사업체", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "동구를 제외한다. 외국인 방문·언어 불편은 시안에서 확인되지 않는다.", "agency": "대구문화예술진흥원 관광진흥팀", "url": "https://dgfca.or.kr/article/NOTICE/detail/19532"}, {"id": "S05", "area": "대구 적격 골목상권", "status": "검토 회차 종료 02.25", "name": "골목경제권 조성사업(공동체 사업)", "eligible": "상권 공동체·구군 등 세부사업별 주체", "rules": "R4 담당자 중 해당 화면의 조건 충족", "reason": "지역 차원의 점포 감소를 고려해 상인 공동 대응 사업을 검토한다.", "note": "상인 조직과 구역·신청 주체 요건은 별도 확인한다.", "agency": "대구시·대구전통시장진흥재단 특성화사업팀", "url": "https://www.dtmsa.or.kr/bid/871?page=1"}, {"id": "S06", "area": "대구 서구", "status": "종료 02.20", "name": "서구 외식업소 시설개선", "eligible": "영업신고·변경·승계 후 6개월 경과 적격 음식점·제과점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "영업 중 점포의 시설개선 사례이다. 달서구의 3년 기준을 적용하지 않는다.", "agency": "대구 서구청", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000118071"}, {"id": "S07", "area": "중구 동성로2가 187-1 일원 지정구역", "status": "구역 사업 안내", "name": "동성로 상권활성화", "eligible": "상권 담당자·운영기관", "rules": "H1 담당자 중 해당 화면의 조건 충족", "reason": "세부 모집공고 또는 적용 조건을 확인할 참고 사업이다.", "note": "구역 단위 사업 안내이다. 개별 신청용 카드는 세부 모집공고를 확보한 경우에만 만든다.", "agency": "대구전통시장진흥재단 동성로상권팀", "url": "https://daegumarket.fsweb.co.kr/0o146"}, {"id": "S08", "area": "대구", "status": "잔여 한도 확인", "name": "대구형 창업·성장 플러스 특별보증 중 창업·첫걸음", "eligible": "첫걸음 기업 또는 업력 3년 미만 기업 등", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "개업한 기업의 운전자금 보증이다. 예비창업자 기본 후보에서 제외한다.", "agency": "대구신용보증재단", "url": "https://www.kbiz.or.kr/download.do?fleDwnDs=bbsAttachFile&orgalFle=eb8c80eab5aceab2bdebb681eca491ec868cebb2a4ecb298eab8b0ec9785ecb2ad5feca491ec868ceab8b0ec97855feca285ed95a9eca095ebb3b4eca7805febb984ebb994ebb0a55f32303236eb85842033ec9b94ed98b82e706466&saveFle=177258770803456891.pdf&seq=90206"}, {"id": "S09", "area": "전국", "status": "잔여 예산 확인", "name": "소상공인 경영안정 바우처", "eligible": "2025년 매출 0원 초과 1억 400만 원 미만 등 요건 충족 영업 점포", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "2025년 매출·영업 여부·지정 사용처를 확인한다.", "agency": "소상공인시장진흥공단", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000117908"}, {"id": "S10", "area": "대구", "status": "입점 상담", "name": "대구로 가맹점 입점", "eligible": "배달 가능한 음식점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "배달 수요·최신 수수료·점포 수익성은 별도 확인한다.", "agency": "대구로 가맹점 창구", "url": "https://daeguro.co.kr/enter/info/"}, {"id": "S11", "area": "대구 북구", "status": "잔여 정원 확인", "name": "먹거리골목 외식업소 디지털 주문시스템 설치(재공고)", "eligible": "테이블 4개 이상 일반·휴게음식점·제과점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "테이블 4개 이상·포스 연동·잔여 정원을 확인한다. 좌석 수로 대체하지 않는다.", "agency": "북구보건소 위생과 식품위생팀", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000123513"}, {"id": "S12", "area": "대구 남구 안내 기준", "status": "현행 접수 확인", "name": "식품진흥기금 시설개선 융자(남구 안내)", "eligible": "조리장 등 개선을 계획하는 적격 식품접객업소", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "2025년 안내이다. 현행 조건과 상환 여력을 확인한다.", "agency": "남구청 위생과", "url": "https://nam.daegu.kr/index.do?menu_id=00000774"}, {"id": "S13", "area": "대구 전통시장 내", "status": "종료 05.26", "name": "전통시장 비대면 판로 지원(연장)", "eligible": "온라인 스토어로 이미 상품을 판매하는 시장 상인", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "시장 구역 안에서 온라인 스토어 판매 중인지 확인한다.", "agency": "대구전통시장진흥재단 상권육성팀", "url": "https://www.dtmsa.or.kr/bid/908"}, {"id": "S14", "area": "전국", "status": "종료 09.30", "name": "식품안심업소 기술지원", "eligible": "지정평가 준비 점포 중 공고의 대상 유형 충족자", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "현장 교육·관리일지 지원 사례이다. 생존 병목을 위생 문제로 해석하지 않는다.", "agency": "식품의약품안전처·한국식품안전관리인증원", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000120010"}, {"id": "S15", "area": "대구", "status": "종료 04.17", "name": "대구 외식업소 밀키트 개발 컨설팅", "eligible": "1년 이상 영업한 적격 일반·휴게음식점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "공식 원문 확보 전 담당자 참고에 한정한다.", "agency": "대구광역시(세부 부서 미확인)", "url": "https://www.yna.co.kr/view/AKR20260331160100053"}, {"id": "S16", "area": "대구 수성구", "status": "잔여 예산 확인", "name": "수성구 소상공인 정책자금 이차보전", "eligible": "소진공 대리대출 중 대구신보 보증서 대출 이용자", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "소진공 대리대출 중 대구신보 보증서 대출 여부를 확인한다.", "agency": "수성구·소상공인시장진흥공단 대구남부센터", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000126186"}, {"id": "S17", "area": "대구 달서구", "status": "종료 03.06", "name": "달서구 외식업소 시설환경개선", "eligible": "신고·변경·승계 후 3년 이상 적격 음식점·제과점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "신고·변경·승계 후 3년 이상과 선정 전 착공 여부를 확인한다.", "agency": "달서구청 위생과", "url": "https://food.dalseo.daegu.kr/sub/board.asp?board_id=1&idx=155&mode=cont&snm=33"}, {"id": "S18", "area": "대구 달서구", "status": "종료 03.31", "name": "달서맛나 음식점 신규 지정", "eligible": "3년 이상 영업 등 요건을 충족하는 음식점", "rules": "L2 담당자 중 해당 화면의 조건 충족", "reason": "선택 지역의 기존 영업점이 검토할 수 있는 지원정보이다.", "note": "지정·홍보·컨설팅 사례이다. 프랜차이즈는 달서구 본점 예외 등이 있다.", "agency": "달서구청 위생과 음식문화팀", "url": "https://food.dalseo.daegu.kr/sub/board.asp?board_id=1&idx=156&mode=cont&snm=33"}, {"id": "S19", "area": "대구 동구", "status": "종료 09.21", "name": "동구 청년 창업기업 사무실 임차료 지원(추가모집 연장)", "eligible": "거주·사업장·연령·업력 등 충족 청년 기업", "rules": "H1 담당자 중 해당 화면의 조건 충족", "reason": "세부 모집공고 또는 적용 조건을 확인할 참고 사업이다.", "note": "음식점 영업장 임차료에 적용되는지 확인 전 일반 추천에서 제외한다.", "agency": "동구청 일자리경제과·동구청년센터", "url": "https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000126400"}]')
_POLICY_BY_ID = {p['id']: p for p in _POLICY_CATALOG}
_POLICY_REVIEW_DATE = '2026.11.28'


def _matched_policy_rules(d):
    """R1/R3/R4/R5 only when the model's actual screen evidence supports them."""
    factors=list(d.get('top_factors') or [])
    bottleneck=d['diagnosis'].get('bottleneck')
    status=d.get('status') or {}
    change=status.get('store_change_3y')
    try:
        decrease=change is not None and float(change)<0
    except (TypeError,ValueError):
        decrease=False
    matched=set()
    if bottleneck=='진입 병목' and any('개업' in x and '낮음' in x for x in factors):
        matched.add('R1')
    if bottleneck=='생존 병목' and (decrease or any('폐업' in x and '높음' in x for x in factors)):
        matched.add('R3')
    if bottleneck=='생존 병목' and decrease:
        matched.add('R4')
    if any('다양성' in x and '낮음' in x for x in factors):
        matched.add('R5')
    return matched


def _policy_candidates(d):
    """Match the team's policy-reference rules to actual officer-screen evidence.

    R1/R3/R4/R5 require the corresponding on-screen factor; L1/L2 are general
    regional reference information, not claimed remedies for a model diagnosis.
    P1 requires a specific market/stall location (not available as a confirmed
    selected-venue input); H1 is separate non-application reference material.
    No user's eligibility or current availability is inferred.
    """
    unit=str(d.get('unit') or '')
    gu=str(d.get('gu') or unit.split(' ')[0])
    matched=_matched_policy_rules(d)
    result=[]
    seen=set()

    def add(pid, rule, group):
        if pid in seen:
            return
        p=_POLICY_BY_ID[pid]
        seen.add(pid)
        result.append({**p, 'rule':rule, 'group':group,
                       'archived':('종료' in p['status']),
                       'eligibility_confirmed':False})

    # Analysis-linked policies: ONLY when the matching rule was established.
    if 'R1' in matched:
        for pid in ('E01','E02','E03'):
            add(pid,'R1','분석 결과 관련 지원')
        if gu=='서구':
            add('E04','R1','분석 결과 관련 지원 · 지역 제한 확인')
        if gu=='달서구':
            add('E05','R1','분석 결과 관련 지원 · 지역 운영 확인')
        if gu=='남구':
            add('E08','R1','분석 결과 관련 지원 · 지역 제한 확인')
    if 'R5' in matched:
        for pid in ('E01','E03'):
            add(pid,'R5','분석 결과 관련 지원')
        if gu=='서구':
            add('E04','R5','분석 결과 관련 지원 · 지역 제한 확인')
        if gu=='남구':
            add('E08','R5','분석 결과 관련 지원 · 지역 제한 확인')
    if 'R3' in matched:
        add('S01','R3','분석 결과 관련 지원 · 종료 공고 사례')
    if 'R4' in matched:
        # The actual eligibility of the selected 골목상권 and applicant remains unknown.
        add('S05','R4','분석 결과 관련 지원 · 구역·조직 자격 확인')

    # L1/L2: standard information, *not* causal solutions inferred from the model.
    if d['diagnosis'].get('bottleneck')=='진입 병목':
        add('E07','L1','지역·업종 일반 지원정보')
        # E10 requires undisclosed applicant conditions; E11 is an office-space
        # 모집 and not evidence of kitchen or food-service premises.
    else:
        # District-linked programs are shown only for matching districts;
        # applicant-specific conditions must still be checked in the public notice.
        district_info={'서구':'S06','북구':'S11','남구':'S12','수성구':'S16','달서구':'S17'}
        if gu in district_info:
            add(district_info[gu],'L2','지역·업종 일반 지원정보 · 해당 구')
        add('S02','L2','지역·업종 일반 지원정보')
        add('S03','L2','지역·업종 일반 지원정보')
        if gu!='동구':
            add('S04','L2','지역·업종 일반 지원정보 · 동구 제외')
        add('S09','L2','지역·업종 일반 지원정보')
        add('S10','L2','지역·업종 일반 지원정보')

    # H1 is for an officially indicated planning area only, never a proven
    # eligible address. We cannot tell whether a particular venue is in 187-1 일원.
    if unit=='중구 동성로2가':
        add('S07','H1','담당자 참고 · 해당 지정구역 별도 확인')

    # Keep the report legible, retaining analysis-linked and locally relevant
    # items ahead of generic reference information. This is NOT a ranking of
    # application success, funding priority, or project effectiveness.
    return result[:9]


_POLICY_RULE_REASONS = {
    'R1': '진입 병목과 최근 개업률 낮음이 함께 확인되어, 신규 진입 준비를 돕는 지원을 검토합니다.',
    'R3': '생존 병목과 폐업률 높음 또는 점포 감소가 함께 확인되어, 영업 유지·경영개선 지원을 검토합니다.',
    'R4': '생존 병목과 점포 감소가 함께 확인되어, 상인 조직을 통한 공동 대응 사업을 검토합니다.',
    'R5': '업종 다양성 낮음이 실제 진단 요인으로 나타나 아이템 구체화·차별화 지원을 검토합니다.',
    'L1': '지역·업종과 관련된 일반 창업 지원정보입니다. 진입 병목의 원인이나 개인의 적격성이 입증된 것은 아닙니다.',
    'L2': '해당 지역의 기존 영업 점포가 참고할 수 있는 일반 지원정보입니다. 생존 병목의 원인이나 개인의 적격성이 입증된 것은 아닙니다.',
    'H1': '담당자 참고용 지정구역 사업입니다. 해당 동 전체를 지원 대상 구역으로 보거나 독립된 신청 공고로 취급할 수 없습니다.',
}


def _policy_rule_reason(p):
    return _POLICY_RULE_REASONS.get(p['rule'], p['reason'])


def _policy_prompt_data(d):
    return [{'id':p['id'],'name':p['name'],'rule':p['rule'],
             'group':p['group'],'status_at_review':p['status'],
             'eligible':p['eligible'],'reason':_policy_rule_reason(p),
             'conditions':p['note']}
            for p in _policy_candidates(d)]


def _policy_cards_html(d):
    choices=_policy_candidates(d)
    if not choices:
        return ('<section class="dfb-ai-section dfb-ai-policy"><div class="dfb-ai-sec-head">'
                '<span>연계</span><h3>정책·지원사업 참고 정보</h3></div>'
                '<div class="dfb-ai-sec-body"><p>현재 확인된 화면 지표에 연결되는 정책 후보가 없습니다. '
                '병목 유형만으로 개별 지원사업 자격을 판단하지 않습니다.</p></div></section>')
    def e(v): return escape(str(v or ''),quote=True)
    cards=[]
    for p in choices:
        status_label=('운영 사례 · 지난 공고' if p['archived'] else
                      ('서비스·상담 안내' if p['status'] in ('서비스 안내','상담 안내','입점 상담') else
                       '접수 여부 확인'))
        tags=f'<span class="dfb-policy-chip">{e(p["group"])}</span><span class="dfb-policy-chip">{e(p["rule"])}</span>'
        title=f'<a href="{e(p["url"])}" target="_blank" rel="noopener noreferrer">{e(p["name"])}</a>'
        reason=_policy_rule_reason(p)
        cards.append('<div class="dfb-policy-item">'
                     f'<div class="dfb-policy-item-top"><strong>{title}</strong><span class="dfb-policy-status">{e(status_label)}</span></div>'
                     f'<div class="dfb-policy-tags">{tags}</div>'
                     f'<p class="dfb-policy-detail">{e(reason)}</p>'
                     f'<div class="dfb-policy-meta">대상(공고 기준): {e(p["eligible"])} · 확인 상태: {e(p["status"])}</div>'
                     f'<div class="dfb-policy-meta">확인 사항: {e(p["note"])}</div>'
                     f'<div class="dfb-policy-source">{e(p["agency"])} · <a href="{e(p["url"])}" target="_blank" rel="noopener noreferrer">공식 안내·근거 열기</a></div>'
                     '</div>')
    style="""<style>
    .dfb-ai-policy .dfb-policy-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .dfb-ai-policy .dfb-policy-item{border:1px solid #e4e6e9;border-radius:11px;padding:15px;background:#fff;min-width:0}
    .dfb-policy-item-top{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap}
    .dfb-policy-item-top strong{font-size:15px;line-height:1.5;color:#202630}
    .dfb-policy-item-top a,.dfb-policy-source a{color:#a64b26!important;text-decoration:underline}
    .dfb-policy-status{font-size:11px;font-weight:800;color:#805727;background:#f9f2e6;padding:4px 8px;border-radius:4px}
    .dfb-policy-tags{display:flex;flex-wrap:wrap;gap:5px;margin:10px 0}
    .dfb-policy-chip{font-size:11px;font-weight:750;color:#606979;background:#f3f4f6;border-radius:4px;padding:4px 6px}
    .dfb-ai-policy .dfb-policy-detail{font-size:13px!important;line-height:1.65!important;margin:7px 0!important;color:#384251}
    .dfb-policy-meta,.dfb-policy-source{font-size:12px!important;line-height:1.65!important;color:#667181;overflow-wrap:anywhere}
    .dfb-ai-policy .dfb-policy-disclaimer{font-size:12px!important;line-height:1.65!important;color:#6b7280;margin:0 0 13px!important}
    @media(max-width:730px){.dfb-ai-policy .dfb-policy-grid{grid-template-columns:1fr}}
    </style>"""
    notice='종료된 사업은 지난 공고 사례입니다. 신청 전 최신 공고를 확인해 주세요.'
    return (style+'<section class="dfb-ai-section dfb-ai-policy">'
            '<div class="dfb-ai-sec-head"><span>연계</span><h3>분석 결과와 연결한 정책·지원사업 참고 정보</h3></div>'
            f'<div class="dfb-ai-sec-body"><p class="dfb-policy-disclaimer">{e(notice)}</p>'
            '<div class="dfb-policy-grid">'+''.join(cards)+'</div></div></section>')


def _policy_pdf_text(d):
    choices=_policy_candidates(d)
    if not choices:
        return '현재 화면의 추천 규칙에 일치하는 정책 정보가 없습니다.'
    lines=['종료된 사업은 지난 공고 사례입니다. 신청 전 최신 공고를 확인해 주세요.']
    for p in choices:
        status='종료 공고 사례' if p['archived'] else '접수·자격 확인 필요'
        lines.extend(['',f'- [{p["id"]}/{p["rule"]}] {p["name"]} ({status})',
                      f'  추천 근거: {_policy_rule_reason(p)}',
                      f'  대상: {p["eligible"]}',
                      f'  조건: {p["note"]}',
                      f'  출처: {p["agency"]} · {p["url"]}'])
    return '\n'.join(lines)



def _support_directions_for_report(obj, d):
    """Use complete Gemini directions; otherwise add verified, region-specific detail.

    The model occasionally returns only two brief sentences. The fallback uses
    CSV measurements and matched policy rules only, without fabricating new
    programs, observed causes, applicant eligibility, or policy effects. This
    function is shared by HTML and PDF, including already-cached AI responses.
    """
    generated=[str(x).strip() for x in obj.get('support_directions', [])
               if isinstance(x,str) and str(x).strip()]
    if len(generated)>=3 and all(len(x)>=85 for x in generated[:3]):
        return generated[:3]

    m={name:value for name,value,_ in _report_metric_cells(d)}
    g=d.get('diagnosis') or {}
    factors=' · '.join(str(x) for x in d.get('top_factors') or [])
    unit=str(d.get('unit') or '해당 지역')
    change=m.get('최근 3년 점포 증감','자료 없음')
    opened=m.get('최근 3년 개업','자료 없음')
    closed=m.get('최근 3년 폐업','자료 없음')
    pop=m.get('최근 3년 인구 변화','자료 없음')
    matched=_matched_policy_rules(d)
    results=[]

    if g.get('bottleneck')=='생존 병목':
        if 'R3' in matched:
            results.append(
                f'{unit} 지역은 생존 병목으로 진단됐고 최근 3년 점포 증감 {change}, 폐업 {closed}가 관찰된다. '
                '이 지표를 영업 유지·경영개선 관련 지원의 검토 근거로 삼되, 실제 폐업 사유와 개별 점포의 매출 감소 등 '
                '위기 요건은 확인되지 않았으므로 현장 조사 후 적합성을 판단해야 한다.'
            )
        if 'R4' in matched:
            results.append(
                f'최근 3년 점포 수 변화가 {change}로 나타난 점을 근거로 상인 조직의 공동 대응을 검토할 수 있다. '
                '다만 골목경제권 등 지역 단위 사업의 적용을 위해서는 실제 상인 조직의 존재, 해당 구역의 지정 여부, '
                '신청 주체 및 구체적인 사업 조건을 별도로 확인해야 한다.'
            )
        results.append(
            f'최근 3년 개업 {opened}와 폐업 {closed}, 인구 변화 {pop}의 관계를 함께 살펴 '
            '신규 점포의 초기 이탈인지 장기 영업 점포의 이탈인지 먼저 구분할 필요가 있다. '
            '임대료·업종 경쟁·현장 이용 흐름을 조사한 뒤 경영 상담이나 창업 전 정보 제공 중 어떤 방향이 적절한지 검토한다.'
        )
    else:
        if 'R1' in matched:
            results.append(
                f'{unit} 지역은 진입 병목이며 최근 3년 개업 {opened}, 점포 증감 {change}가 확인된다. '
                '신규 진입 준비를 돕는 교육·상담 등의 지원을 검토할 수 있지만, '
                '기존 점포의 안정적 유지로 진입이 적은 경우와 실제 공실·임대 조건 등 진입 장애로 적은 경우를 현장에서 먼저 구분해야 한다.'
            )
        if 'R5' in matched:
            results.append(
                '진단 요인에 업종 다양성 낮음이 포함되어 업종 구성과 차별화 가능성을 추가 점검할 필요가 있다. '
                '현장 업종 분포와 신규 진입 업종을 확인한 후 아이템 구체화·사업 준비 지원 등을 검토하되, '
                '업종 집중을 실제 과밀이나 매출 감소의 원인으로 단정하지 않는다.'
            )
        results.append(
            f'최근 3년 점포 증감 {change}와 인구 변화 {pop}의 방향을 비교해 '
            '주민등록 인구 흐름이 실제 외식 이용 수요와 일치하는지 확인해야 한다. '
            '현장의 방문·이용 흐름과 업종별 개폐업 상황을 추가 조사한 후, '
            '창업 준비 정보 제공이 적절한지 또는 별도의 수요·입지 검토가 우선인지 판단한다.'
        )
        results.append(
            f'최근 3년 개업 {opened}, 폐업 {closed} 및 점포 현황을 참고해 '
            '점포 유지의 안정성과 신규 진입의 관계를 함께 조사한다. '
            '실제 공실과 임대 조건, 업종 구성에서 진입 장애가 확인되는 경우에만 '
            '그 원인에 맞는 지원 유형을 검토하며, 개인의 신청 적격성은 별도로 확인한다.'
        )

    # Common third option for cases with only one linked rule. Not a new
    # policy recommendation; this is an evidence-gathering and eligibility step.
    if len(results)<3:
        results.append(
            f'실제 진단에 작용한 요인({factors or "추가 현장 확인 필요"})을 현장 자료와 대조한다. '
            '지역 내 점포의 영업 조건과 관련 지원사업의 대상·지역·신청 주체 요건을 확인한 뒤 '
            '실무적으로 검토할 지원 범위를 좁혀야 하며, 병목 유형만으로 개별 사업자의 자격이나 지원 우선순위를 정하지 않는다.'
        )
    # Ensure every rendered report has three nonduplicate, sufficiently
    # explanatory directions, even if the model response was very short.
    return results[:3]

def _input_for_report(unit: str):
    frame=pd.read_csv(ROOT/'data/officer_dongs.csv',encoding='utf-8-sig')
    matches=frame.loc[frame['unit'].eq(unit)]
    if matches.empty:
        return None
    r={k:_value(v) for k,v in matches.iloc[0].items()}
    if not str(r.get('diagnosis_scope', '')).startswith('진단'):
        return {'unit':unit, 'out_of_scope':True}
    examples=json.loads((ROOT/'llm/report_input_example.json').read_text(encoding='utf-8'))
    ex=next((x for x in examples if x.get('unit')==unit), {})
    diagnosis={
        'bottleneck':r['bottleneck'], 'confidence':r['confidence'],
        'past_accuracy':r['val_accuracy'], 'rule_agree':r['rule_agree'],
        'entry_rank_pct':r['entry_pct'], 'survival_rank_pct':r['surv_pct'],
        'compared_with':'대구 정체 동 65곳'
    }
    return {
        'unit':unit,'gu':r['gu'],'dong':r['dong'],'as_of':'2025년 말',
        'model_version':r.get('model_version'),'diagnosis':diagnosis,
        'top_factors':[x.strip() for x in str(r['reasons'] or '').split(',') if x.strip()],
        'status':{
            'active_food_stores':r['n_active'],
            'store_change_3y':r['growth_past3'],
            'openings_3y_per_store':r['open_rate'],
            'closures_3y_per_store':r['close_rate'],
            'population_change_3y':r['pop3'],
        },
        # Only the sample rows supplied by teammates have team-provided policy types.
        'policy_types':ex.get('policy_types', []),
        'check_on_site':ex.get('check_on_site', []),
        'support_programs':[],   # Actual support-program DB has not been received.
    }

def _field_survey(bottleneck: str):
    if bottleneck=='진입 병목':
        return ('[필수] 실무 담당자의 현장 조사를 반드시 선행해야 합니다. 기존 점포가 안정적으로 유지되어 '
                '신규 진입이 적은 경우인지, 상권이 침체되어 신규 진입이 적은 경우인지 모델만으로 구별할 수 없습니다. '
                '공실·임대료·업종 구성·지역 수요를 확인한 뒤 정책 방향을 검토해야 합니다. '
                '실제 지원 방향은 현장 상황을 확인한 뒤 신중하게 검토해야 합니다.')
    return ('실무 담당자는 임대료, 업종 과밀 여부, 폐업 사유와 현장 수요를 확인하고 '
            '정책의 적합성을 검토해야 합니다. 모델 진단만으로 정책 효과를 단정할 수 없습니다.')

def _grounded_draft(d):
    g=d['diagnosis'];s=d['status'];v=d['top_factors']
    agree='일치' if g['rule_agree'] else '불일치(현장 확인 우선)'
    return '\n'.join([
      '01 / 병목 유형과 확신도',
      f"{d['unit']}은(는) {g['bottleneck']}으로 진단됐습니다. 확신도 {g['confidence']}, 과거 동일 구간 적중률 {_pct(g['past_accuracy'])}. 단순 규칙과의 방향: {agree}.",
      '대구 정체 동 65곳과 비교한 상대 평가이며, 개별 동의 성공 확률이나 정책 지원 우선순위가 아닙니다.',
      '', '02 / 지역 현황',
      f"영업 중 외식 점포 {s['active_food_stores']:,}곳, 최근 3년 점포 증감 {_pct(s['store_change_3y'],True)}, 개업 건수/현재 점포 수 {_pct(s['openings_3y_per_store'])}, 폐업 건수/현재 점포 수 {_pct(s['closures_3y_per_store'])}, 인구 3년 증감 {_pct(s['population_change_3y'],True)}.",
      '', '03 / 진단에 작용한 주요 변수',
      ', '.join(v) if v else '제공된 변수 설명 없음',
      '', '04 / 정책 검토',
      ('검토 가능한 지원 유형: '+', '.join(d['policy_types'])) if d['policy_types'] else '지원 방향은 현장 상황 확인 후 검토',
      '현장 조사 결과를 바탕으로 지원 방향의 적합성을 검토합니다.',
      '', '05 / 현장 조사', _field_survey(g['bottleneck']),
      '', '06 / 해석상 한계',
      '외식 점포 인허가 기록과 인구 변수를 이용한 분석입니다. 매출 예측이나 개별 점포 성공 예측, 지원 우선순위 결정에 사용할 수 없습니다. 과거 병목 유형 적중률은 약 70%이며 단순 폐업률 규칙 대비 우월성이 입증된 것은 아닙니다.'
    ])

def _prompt(d):
    """Ask for an evidence-linked *specific* report, without unverified policies."""
    rules=(ROOT/'llm/report_rules.md').read_text(encoding='utf-8')
    rules='\n'.join(line for line in rules.splitlines() if not re.search(r'DB|데이터베이스|지원사업 데이터|연결 사업', line, re.I))
    # Send explicit display units so the LLM does not mistake ratios for store counts.
    metrics=[{'지표':name,'검증값':value,'설명':note}
             for name,value,note in _report_metric_cells(d)]
    return (
        "너는 대구광역시 외식 상권 담당자의 의사결정을 돕는 데이터 분석가다. "
        "기존 보고서처럼 형식만 갖춘 짧은 요약은 불합격이다. 지역의 검증된 숫자와 요인을 반드시 연결하여, "
        "현장 조사 설계까지 가능한 구체적인 실무 분석을 작성하라. "
        "하지만 입력에 없는 지역 특성이나 인과관계를 추측해 사실처럼 쓰는 것도 불합격이다.\n\n"
        "[반환 형식] 한국어 자연어로 된 JSON 객체 1개만 반환. 마크다운·HTML·코드블록·글머리표·외부 설명 금지. "
        "키 이름은 그대로 유지하고, 아래 문자열/배열을 모두 포함한다.\n"
        '{"summary":"핵심 진단 3~4문장",'
        '"interpretation":"숫자와 원인을 연결한 해석 4~6문장",'
        '"factors":["요인별 근거와 의미를 담은 구체적 문장 1","문장 2","문장 3"],'
        '"support_directions":["확인 조건·근거·검토 목적이 있는 조건부 방향"],'
        '"onsite_checks":[{"ga":"현장 확인할 사실","na":"확인 방법·수집 자료","da":"조사 결과로 구분할 판단 기준"}],'
        '"decision_paths":["현장에서 A가 확인되면 → 다음에 검토할 사항", "B가 확인되면 → 다른 검토 사항"],'
        '"limitations":"해석상 한계 2~3문장"}\n\n'
        "[지역별 구체성: 필수 품질 기준]\n"
        "1) summary(약 140~230자): 대상 동, 병목 유형, 비교 기준(대구 정체 동 65곳), "
        "검증된 현황 수치 2개 이상을 포함해 *이 지역에서 무엇이 동시에 나타났는지* 설명한다. "
        "확신도가 과거 동일 구간 적중률임을 구분하고 미래 확률처럼 해석하지 않는다.\n"
        "2) interpretation(약 250~430자): 최근 3년 점포 증감률, 개업/폐업 건수 대비 비율, 인구 변화 가운데 "
        "입력에 있는 2~4개를 연결한다. 예를 들어 점포 감소와 개·폐업 비율의 관계 또는 인구와 점포 흐름의 방향이 "
        "같은지 다른지를 숫자로 비교한다. 이것은 과거 관측 결과이며 매출·원인을 직접 측정한 값이 아니다. "
        "'따라서 ~일 가능성을 점검해야 한다'처럼 근거→해석→남은 불확실성 순서로 쓴다. "
        "top_factors와 상반되는 징후가 있으면 감추지 말고 밝힌다.\n"
        "3) factors: 실제 top_factors의 각 항목을 가능한 한 하나씩 짚어 3개 문장(각 약 80~140자)을 쓴다. "
        "각 문장은 '관측된 요인 → 진단과 연결되는 이유 → 아직 확인 안 된 변수' 순서로 작성한다. "
        "같은 뜻의 표현 반복, 공허한 '지원이 필요하다' 문장 금지.\n"
        "4) support_directions: 반드시 서로 다른 실무 검토 방향 3개를 작성한다(각 100~170자, 총 3개). "
        "정책 시행을 지시하지 말고 검토할 지원 *유형*만 제안한다. "
        "지역의 검증된 수치를 최소 하나씩 활용하되 같은 숫자·정책명만 반복하지 않는다. "
        "policy_types가 있다면 그 목록의 표현만 사용하여 각 1~2문장으로 "
        "'이 지역의 근거 → 왜 검토 후보인지 → 무엇이 확인되어야 검토할 수 있는지'를 설명한다. "
        "policy_types가 없다면 구체적인 시행 사업명이나 지원 대상 자격을 만들어내지 말고, "
        "병목 진단과 실제 확인된 지표에 근거해 현장 조사를 먼저 수행한 후 검토할 실무 방향을 3개 제시한다. "
        "각 방향은 '관찰된 근거 → 현장 확인 조건 → 조건이 맞을 때 검토할 조치' 순서로 쓴다. "
        "데이터베이스 구축 계획, 연결 예정, 미표시 안내는 본문에 쓰지 않는다. "
        "실제 지원사업명을 언급할 때는 반드시 아래 [검증된 정책 후보]에 있는 이름에만 한정하라. "
        "정책 후보는 2026.11.28 검토자료이며 신청 자격이나 현재 접수 중임을 확정하지 않는다. "
        "종료 공고는 '지난 공고 사례'라고 명시하고 신청할 수 있다고 설명하지 않는다. "
        "L1/L2 일반 지원정보를 실제 병목의 인과적 해결책인 것처럼 연결하지 않는다. "
        "최종 지원 우선순위는 정하지 않는다.\n"
        "5) onsite_checks: 반드시 서로 다른 현장 확인 3개를 JSON 객체 배열로 작성한다. "
        "객체마다 ga, na, da 키를 모두 채우고 문자열 값은 각 1개의 독립된 한국어 문장으로 쓴다. "
        "ga=(가) 실제로 확인할 사실, na=(나) 확인 방법·현장에서 수집할 자료, "
        "da=(다) 그 결과로 구분할 원인이나 정책 검토 판단 기준이다. "
        "한 필드에 다른 필드 내용을 합쳐 쓰거나 (가)(나)(다)를 이어서 쓰지 않는다. "
        "각 조사 01·02·03은 서로 다른 주제이고 각 객체마다 반드시 ga, na, da 3개 필드가 모두 있어야 한다. "
        "한 번의 조사 절차에 해당하는 확인 내용·방법·판단 기준은 반드시 1개 객체의 ga/na/da로 묶고, "
        "ga만 있는 객체 3개나 문자열 3개로 나누지 마라. "
        "웹 화면과 PDF가 세 필드를 각각 (가) / (나) / (다) 줄로 표시한다. "
        " 진입 병목이라면 *안정적 기존 점포 때문에 신규 진입이 낮은 경우*와 *수요 저하/진입 장애로 신규 진입이 낮은 경우*를 "
        "현장 조사로 구분하는 과정을 반드시 포함한다. 생존 병목은 개업 후 초기 이탈 여부, "
        "폐업 사유, 업종 구성 및 비용 조건의 확인을 우선 제안하되 관측하지 않은 사실을 단언하지 않는다.\n"
        "6) decision_paths: 현장 확인 결과에 따라 다음 검토가 달라지는 조건부 문장 2개(각 80~145자). "
        "예: '실제 공실과 신규 진입 장애가 확인된다면 → 원인별 현장 지원 검토', "
        "'공실이 적고 기존 점포가 안정적이면 → 무리한 신규 유치 대신 추가 수요 조사'. "
        "이 예는 가상 조건이지 해당 지역의 확인된 사실이 아니다. 병목 유형에 맞게 새로 쓰되 "
        "지원 효과를 단정하거나 존재하지 않는 지원사업명을 쓰지 않는다.\n"
        "7) limitations(2~3문장): 인허가·인구 기반 상대 진단이며 매출·개별 점포 성공·정책 효과를 예측하지 않는다고 명시. "
        "과거 병목 유형 적중률은 단순 폐업률 규칙 대비 우월성을 보장하지 않는다.\n"
        "8) 본문 합계는 약 1,500~2,300자. 분량만 늘리지 말고 문장마다 지역의 근거, 검증 단계, 혹은 판단상의 의미를 넣는다. "
        "'상권 활성화 필요', '지원이 시급하다', '매출 증가 기대', '정책 시행을 권고한다' 등 단정적 표현 금지. "
        "rule_agree=false면 단순 지표와 모델 결과가 엇갈린다는 점과 현장 확인 우선 원칙을 분명히 쓴다.\n\n"
        "[수치 표기 규칙] 아래 '검증값'을 *그대로* 인용하라. 원시 JSON의 개업/폐업 비율(예: 1.718)은 "
        "1.72건/점포 같은 비율이지 1.72개 점포나 172% 폐업률이 아니다. "
        "원본에 없는 외부 평균·지역 순위·공실률·관광객·임대료 수준·고객 수·매출 등은 숫자든 사실이든 추가 금지. "
        "top_factors의 '높음/낮음'은 입력에 제공된 상대적 분류이며 해당 값의 수치를 임의로 계산하지 마라.\n"
        f"검증된 화면 지표: {json.dumps(metrics,ensure_ascii=False)}\n\n"
        f"[검증된 정책 후보: 참고자료 2026.11.28] {json.dumps(_policy_prompt_data(d),ensure_ascii=False)}\n"
        "후보에 없는 사업을 생성하거나 공고 상태를 최신이라고 가정하지 말 것. 정책 결정은 현장·공고 재확인을 전제로 한다.\n\n"

        f"팀 보고서 운영 규칙(상충 시 사실과 안전 관련 규칙을 우선):\n{rules}\n\n"
        f"지역별 입력 데이터(JSON):\n{json.dumps(d,ensure_ascii=False,default=str)}"
    )



def _clean_report_language(value):
    """Avoid stale statements about databases that the project does not use."""
    s=str(value or '')
    replacements={
        '현장 조사 후 실제 지원사업 DB와 대조하여 검토합니다. 사업명·지원 자격은 아직 표시하지 않습니다.':
            '현장 조사 결과를 바탕으로 지원 방향을 검토합니다.',
        '사업명과 지원 대상은 검증된 지원사업 DB 연계 후 확인해야 합니다.':
            '지원 방향은 지역 현황과 현장 조사 결과를 함께 검토해 판단합니다.',
        '[연결 예정] 지원사업 데이터베이스 수신 후 검증된 사업명·자격 요건을 연계합니다.':
            '현장 조사 결과를 바탕으로 적용 가능한 지원 방향을 검토합니다.',
        '검증된 지원 유형 자료가 없어 현장 확인 후 지원사업 DB 대조가 필요합니다':
            '지역의 실제 여건을 먼저 확인한 뒤 적절한 지원 방향을 검토합니다',
        '[연결 예정] 지원사업 DB 연결 후 표시':
            '현장 여건을 확인한 후 지원 방향 검토',
    }
    for before,after in replacements.items():
        s=s.replace(before,after)
    return s

def _ai_report_payload(raw: str):
    """Parse Gemini JSON, including recoverable partial/truncated responses."""
    value=str(raw or '').strip()
    value=re.sub(r'^```(?:json)?\s*|\s*```$', '', value, flags=re.I).strip()
    try:
        obj=json.loads(value)
    except (ValueError,TypeError):
        first=value.find('{')
        last=value.rfind('}')
        try:
            obj=json.loads(value[first:last+1]) if first>=0 and last>first else None
        except (ValueError,TypeError):
            obj=None
    keys=('summary','interpretation','limitations','factors','support_directions','onsite_checks','decision_paths')
    if not isinstance(obj,dict):
        # Recover complete property values even when the outer JSON was
        # interrupted by a response token limit. Never output the raw blob.
        obj={}
        decoder=json.JSONDecoder()
        for key in keys:
            match=re.search(r'"'+re.escape(key)+r'"\s*:', value)
            if not match:
                continue
            fragment=value[match.end():].lstrip()
            try:
                parsed,_=decoder.raw_decode(fragment)
            except ValueError:
                parsed=None
            if parsed is not None:
                obj[key]=parsed
                continue
            if fragment.startswith('"'):
                # Recover a completed quoted string if possible.
                for stop in range(2,len(fragment)+1):
                    if fragment[stop-1]!='"':
                        continue
                    try:
                        recovered=json.loads(fragment[:stop])
                        obj[key]=recovered
                        break
                    except ValueError:
                        pass
            elif fragment.startswith('['):
                # Recover complete string elements from a truncated list.
                next_field=re.search(r',\s*"(?:'+ '|'.join(keys) + r')"\s*:', fragment)
                sliced=fragment[:next_field.start()] if next_field else fragment
                entries=[]
                for quoted in re.finditer(r'"(?:\\.|[^"\\])*"',sliced):
                    try:
                        entries.append(json.loads(quoted.group()))
                    except ValueError:
                        pass
                if entries:
                    obj[key]=entries
    if not isinstance(obj,dict) or not isinstance(obj.get('summary'),str) or not obj['summary'].strip():
        return None
    for key in ('summary','interpretation','limitations'):
        item=obj.get(key,'')
        obj[key]=_clean_report_language(item.strip()[:1400]) if isinstance(item,str) else ''
    for key in ('factors','support_directions','decision_paths'):
        item=obj.get(key,[])
        if isinstance(item,str):
            item=[item]
        if not isinstance(item,list):
            item=[]
        obj[key]=[_clean_report_language(x.strip()[:650]) for x in item if isinstance(x,str) and x.strip()][:5]
    # New Gemini responses provide three explicit fields. Keep old string
    # reports readable without losing their original (가)/(나)/(다) text.
    checks=obj.get('onsite_checks',[])
    if isinstance(checks,(str,dict)):
        checks=[checks]
    if not isinstance(checks,list):
        checks=[]
    normalized=[]
    for item in checks[:5]:
        if isinstance(item,dict):
            fields={}
            for key, aliases in {
                'ga': ('ga','가','(가)'),
                'na': ('na','나','(나)'),
                'da': ('da','다','(다)'),
            }.items():
                value=next((item[k] for k in aliases if isinstance(item.get(k),str) and item[k].strip()),'')
                if value:
                    fields[key]=_clean_report_language(value.strip()[:650])
            if fields:
                normalized.append(fields)
        elif isinstance(item,str) and item.strip():
            normalized.append(_clean_report_language(item.strip()[:650]))
    obj['onsite_checks']=normalized
    return obj

def _ai_report_is_usable(raw: str) -> bool:
    """Only show a genuine, usable Gemini report; never relabel a draft as AI."""
    parsed=_ai_report_payload(raw)
    return bool(parsed and parsed.get('summary') and
                parsed.get('factors') and parsed.get('support_directions') and
                parsed.get('onsite_checks'))


def _report_metric_cells(d):
    """Measured numbers come only from CSV, never generated LLM text."""
    stt=d['status']
    active=stt.get('active_food_stores')
    active_label=f'{int(active):,}곳' if active is not None else '자료 없음'
    def ratio(x):
        return '자료 없음' if x is None else f'{float(x):.2f}건/점포'
    return [
        ('영업 중 외식 점포',active_label,'2025년 말'),
        ('최근 3년 점포 증감',_pct(stt.get('store_change_3y'),True),'과거 현황'),
        ('최근 3년 개업',ratio(stt.get('openings_3y_per_store')),'현재 점포 수 대비'),
        ('최근 3년 폐업',ratio(stt.get('closures_3y_per_store')),'현재 점포 수 대비'),
        ('최근 3년 인구 변화',_pct(stt.get('population_change_3y'),True),'주민등록 기준'),
    ]


def _next_refresh_indicators(d):
    """Specific indicators to recheck at the next data update.

    Reuse only the current CSV measurements. Values are historical baselines,
    NOT projected outcomes or policy targets. Same definitions and comparable
    observation windows are required for a meaningful before/after comparison.
    This is rendered separately from the Gemini text so the model cannot
    hallucinate a future figure, and older cached reports receive it too.
    """
    status=d['status']
    kind=d['diagnosis']['bottleneck']
    result=[]

    def valid(field):
        value=status.get(field)
        if value is None:
            return False
        try:
            return not pd.isna(value)
        except (TypeError, ValueError):
            return False

    def add(field,title,label,question):
        if valid(field):
            result.append((title,label(status[field]) if callable(label) else label,question))

    if kind=='생존 병목':
        add('closures_3y_per_store','폐업 흐름',
            lambda v: f"최근 3년 폐업 건수/현재 영업 점포 수: {float(v):.2f}건/점포",
            '다음 갱신 시 동일한 3년 구간·분모 기준으로 비교해 폐업 부담 지표가 어떻게 바뀌었는지 확인합니다. 이 수치는 개별 점포 생존율이 아닙니다.')
        add('store_change_3y','점포 수 변화',
            lambda v: f"최근 3년 점포 증감: {_pct(v,True)}",
            '다음 갱신 시 같은 지역과 기간 기준으로 점포 수 감소 폭이 완화됐는지 또는 확대됐는지 살펴봅니다.')
        add('openings_3y_per_store','신규 진입과 이탈의 관계',
            lambda v: f"최근 3년 개업 건수/현재 영업 점포 수: {float(v):.2f}건/점포",
            '같은 방식으로 계산한 개업 지표와 폐업 지표를 함께 비교해 신규 유입과 이탈의 상대적 흐름을 확인합니다.')
    else:
        add('openings_3y_per_store','신규 진입 흐름',
            lambda v: f"최근 3년 개업 건수/현재 영업 점포 수: {float(v):.2f}건/점포",
            '다음 갱신 시 동일한 3년 구간·분모 기준으로 비교해 신규 개업 활동의 변화 여부를 확인합니다.')
        add('store_change_3y','점포 수 변화',
            lambda v: f"최근 3년 점포 증감: {_pct(v,True)}",
            '신규 진입 흐름과 함께 영업 점포 수의 변화 방향을 확인해 기존 점포의 유지와 신규 진입을 구분해서 해석합니다.')
        add('active_food_stores','영업 중 점포 규모',
            lambda v: f"2025년 말 영업 중 외식 점포: {int(v):,}곳",
            '다음 기준 시점의 영업 점포 수를 같은 업종·지역 기준으로 비교합니다. 점포 수만으로 상권 활성화 여부를 단정하지 않습니다.')

    # If population and storefront trends move in opposite directions, surface
    # that data-specific contradiction explicitly; do not infer commercial demand.
    if valid('population_change_3y') and valid('store_change_3y'):
        pop=float(status['population_change_3y'])
        stores=float(status['store_change_3y'])
        if (pop>0 and stores<0) or (pop<0 and stores>0):
            result.append((
                '인구와 점포 흐름의 차이',
                f'최근 3년 인구 변화 {_pct(pop,True)} · 점포 증감 {_pct(stores,True)}',
                '다음 갱신 시 두 지표의 변화 방향이 계속 엇갈리는지 비교합니다. 주민등록 인구 변화가 외식 수요를 직접 의미하는 것은 아닙니다.'
            ))
    return result


def _next_refresh_html(d):
    rows=[]
    for title,baseline,check in _next_refresh_indicators(d):
        rows.append(
            '<div class="dfb-ai-refresh-item">'
            f'<div class="dfb-ai-refresh-name">{escape(title,quote=True)}</div>'
            f'<div class="dfb-ai-refresh-baseline">현재 기준 · {escape(baseline,quote=True)}</div>'
            f'<p>{escape(check,quote=True)}</p>'
            '</div>'
        )
    return (
        '<p class="dfb-ai-refresh-intro">기준 시점은 2025년 말입니다. 다음 자료가 확보되면 '
        '같은 지역·업종 범위와 지표 산식으로 비교합니다. 아래 항목은 예측치나 정책 성과 목표가 아닙니다.</p>'
        '<div class="dfb-ai-refresh-list">'+''.join(rows)+'</div>'
    )


def _onsite_check_segments(value):
    """Preserve each on-site check as distinct (가), (나), (다) rows.

    Supports structured Gemini objects and previously generated string reports.
    Never invents field observations or missing survey evidence.
    """
    if isinstance(value,dict):
        parts=[]
        for marker,key in (('가','ga'),('나','na'),('다','da')):
            item=value.get(key,'')
            if isinstance(item,str) and item.strip():
                body=re.sub(r'^\s*(?:\('+marker+r'\)|'+marker+r'[).:])\s*','',item.strip()).strip()
                if body:
                    parts.append((marker,body))
        return '',parts
    value=str(value or '').strip()
    marker_re=re.compile(r'(?<![가-힣A-Za-z0-9])(?:\(([가나다])\)|([가나다])[).:])\s*')
    marks=list(marker_re.finditer(value))
    if not marks:
        # Older model variants sometimes emitted three sentences without labels.
        # Split only the unambiguous three-sentence case, without changing words.
        sentences=[x.strip() for x in re.split(r'(?<=[.!?])\s+(?=[가-힣])',value) if x.strip()]
        if len(sentences)==3:
            return '',list(zip(('가','나','다'),sentences))
        return '',[]
    intro=value[:marks[0].start()].strip()
    segments=[]
    for i,m in enumerate(marks):
        body=value[m.end():(marks[i+1].start() if i+1<len(marks) else len(value))].strip(' \t\r\n;·')
        if body:
            segments.append((m.group(1) or m.group(2),body))
    return intro,segments


def _onsite_checks_for_display(items):
    """Recover one 가/나/다 survey accidentally emitted as three entries.

    Only combine an unmistakable fact -> method -> decision sequence. Never
    invent a missing survey step or relabel three unrelated checks.
    The *same* grouped rows are used by HTML and PDF for consistency.
    """
    if not isinstance(items, (list, tuple)):
        return items or []
    if len(items) != 3:
        return items
    sentences=[]
    for item in items:
        _intro, segments = _onsite_check_segments(item)
        if isinstance(item, dict):
            if len(segments) != 1 or segments[0][0] != '가':
                return items
            value=segments[0][1]
        elif isinstance(item, str):
            if len(segments) == 1 and segments[0][0] == '가':
                value=segments[0][1]
            elif not segments:
                value=item.strip()
            else:
                return items
        else:
            return items
        # Do not infer a three-part structure from headings or empty entries.
        value=re.sub(r'^\s*현장\s*(?:확인|조사)\s*\d+\s*[:.\-]?\s*', '', value).strip()
        if not value or len(value) < 8:
            return items
        sentences.append(value)
    # Require clear evidence of the method and decision functions; otherwise
    # preserve each independent check rather than changing its meaning.
    method_pattern=r'현장\s*방문|면담|인터뷰|조사|관찰|자료\s*(?:수집|확보|대조)|시세\s*확인|실사|상인\s*면접|설문'
    decision_pattern=r'구분|판단|판별|검토하는\s*데|평가|결정|판정|진단하는\s*데|검증|분석하는\s*데'
    if re.search(method_pattern, sentences[1]) and re.search(decision_pattern, sentences[2]):
        return [{'ga':sentences[0], 'na':sentences[1], 'da':sentences[2]}]
    return items


def _onsite_fallback_checks(d):
    """Survey *plans*, not invented field findings; tailored to diagnostic evidence.

    Used only if a generated/older report has fewer than 3 complete (가/나/다)
    survey procedures. The plan asks what to check; it never asserts that
    rents, footfall or closure reasons have been observed.
    """
    kind=str(d.get('diagnosis',{}).get('bottleneck',''))
    factors=' '.join(str(x) for x in (d.get('top_factors') or []))
    if kind=='진입 병목':
        templates={
            'entry':{'ga':'신규 진입이 적은 이유가 기존 점포의 안정적인 영업 유지 때문인지, 실제 진입 장애 때문인지 확인한다.',
                     'na':'현장 영업 점포의 지속 여부와 신규 개업 위치, 빈 점포의 상태를 함께 조사한다.',
                     'da':'안정적으로 유지되는 상권과 신규 창업 여건이 약화된 상권을 구별하는 데 활용한다.'},
            'vacancy':{'ga':'상가 공실과 임대 조건이 신규 점포 진입을 어렵게 하는지 확인한다.',
                       'na':'상가 매물의 보증금·임대료·점유 상태와 진입 가능 조건을 현장 중개사 면담으로 대조한다.',
                       'da':'비용·공간 제약을 확인한 경우에만 관련 창업 준비 지원의 적합성을 검토한다.'},
            'demand':{'ga':'주변 생활인구·방문 흐름과 외식 업종 구성이 신규 개업에 미치는 영향을 확인한다.',
                      'na':'시간대별 현장 이용 흐름, 주변 업종 구성, 신규 개업 현황을 비교해 조사한다.',
                      'da':'수요와 업종 구성의 특성을 살펴 추가 상권 조사나 창업 정보 제공이 필요한지 판단한다.'},
            'population':{'ga':'인구 변화와 실제 외식 점포 이용 흐름이 같은 방향인지 확인한다.',
                         'na':'인구 통계의 기준 범위를 확인하고 현장 방문객 흐름과 주요 점포 이용 현황을 조사한다.',
                         'da':'주민등록 인구 변화만으로 외식 수요를 판단하지 않도록 수요의 차이를 구분한다.'},
        }
        keys=['entry','vacancy','demand']
        if '인구' in factors:
            keys=['entry','population','vacancy']
    else:
        templates={
            'closures':{'ga':'폐업 점포들의 영업 지속 기간과 구체적인 이탈 사유를 확인한다.',
                        'na':'폐업 관련 기록을 확인하고 인근 상인·관리 관계자 면담으로 영업 기간과 폐업 사유를 조사한다.',
                        'da':'개업 초기 이탈이 두드러지는지, 장기 영업 이후 이탈이 두드러지는지 구분한다.'},
            'rent':{'ga':'상권 내 임대료 변화와 공실 상황이 영업 지속에 영향을 주는지 확인한다.',
                    'na':'현장 공인중개사 면담과 상가 매물 조사를 통해 임대료 수준·변화 추이·공실 상태를 파악한다.',
                    'da':'비용 부담으로 인한 이탈 가능성과 다른 요인을 구분하여 지원 방향을 검토한다.'},
            'competition':{'ga':'개업과 폐업이 특정 외식 업종에 집중되는지 확인한다.',
                           'na':'업종별 점포 분포와 개·폐업 흐름을 비교하고 관련 상인의 의견을 조사한다.',
                           'da':'업종 간 경쟁과 그 밖의 영업 유지 문제를 구별하고 필요한 대응을 검토한다.'},
            'population':{'ga':'인구 증감과 점포 수 변화가 서로 다른 방향으로 나타나는 이유를 확인한다.',
                         'na':'인구 통계 범위와 현장 점포 이용 흐름을 비교하고 주요 방문·거주 수요를 조사한다.',
                         'da':'인구 변화만으로 외식 수요를 단정하지 않고 점포 감소의 원인을 추가로 판단한다.'},
        }
        keys=['closures','rent','competition']
        if '인구' in factors:
            keys=['closures','population','rent']
        elif '업종' in factors or '다양성' in factors:
            keys=['closures','competition','rent']
        elif '점포 규모' in factors:
            keys=['closures','rent','competition']
    return [templates[key] for key in keys]


def _onsite_checks_for_report(items, d):
    """Show three independent surveys with all (가)/(나)/(다) in HTML and PDF.

    Keep Gemini's complete survey procedures. If the response is malformed,
    recover legacy (가)/(나)/(다) groups, then add grounded *questions* only.
    Never re-label a method as a confirmed fact or invent an observed outcome.
    """
    recovered=_onsite_checks_for_display(items)
    complete=[]
    for item in recovered or []:
        _intro, segments=_onsite_check_segments(item)
        mapping={k:v for k,v in segments if k in ('가','나','다') and v.strip()}
        if all(k in mapping for k in ('가','나','다')):
            complete.append({'ga':mapping['가'],'na':mapping['나'],'da':mapping['다']})
    if len(complete)>=3:
        return complete[:3]
    default=_onsite_fallback_checks(d)
    # Keep distinct, complete model-supplied plans ahead of any fallback.
    for item in default:
        if len(complete)>=3:
            break
        # Avoid repeating the same theme if a valid Gemini plan already covers it.
        key_terms=('임대료','공실','폐업','업종','인구','신규 진입')
        topic=next((k for k in key_terms if k in item['ga']),None)
        if topic and any(topic in present['ga'] for present in complete):
            continue
        complete.append(item)
    for item in default:
        if len(complete)>=3:
            break
        if item not in complete:
            complete.append(item)
    return complete[:3]


def _onsite_check_html(items, d) -> str:
    """One distinct, aligned row for each 가/나/다 field, including older AI reports."""
    if not items:
        return '<p class="dfb-ai-muted">제공된 자료로 확인할 내용이 없습니다.</p>'
    chunks=[]
    for idx,item in enumerate(_onsite_checks_for_report(items,d),1):
        intro,parts=_onsite_check_segments(item)
        if parts:
            inner=(f'<div class="dfb-onsite-intro">{escape(intro,quote=True)}</div>' if intro else '')
            for mark,body in parts:
                inner+=(f'<div class="dfb-onsite-line">'
                        f'<span class="dfb-onsite-mark">({mark})</span>'
                        f'<span class="dfb-onsite-text">{escape(body,quote=True)}</span>'
                        '</div>')
        else:
            # Unstructured legacy text is a note, not a verified (가) field.
            inner=(f'<div class="dfb-onsite-intro">{escape(str(item),quote=True)}</div>')
        chunks.append(f'<div class="dfb-onsite-item">'
                      f'<div class="dfb-onsite-index">현장 확인 {idx:02d}</div>{inner}</div>')
    return '<div class="dfb-onsite-list">'+''.join(chunks)+'</div>'


def _ai_report_html(raw: str, d) -> str:
    """Consistent accessible report design, even if the model omits formatting."""
    obj=_ai_report_payload(raw)
    def e(v):
        return escape(str(v or ''),quote=True)
    def bullets(values):
        if not values:
            return '<p class="dfb-ai-muted">제공된 자료로 확인할 내용이 없습니다.</p>'
        return '<ul class="dfb-ai-list">'+''.join(f'<li>{e(x)}</li>' for x in values)+'</ul>'
    def section(number,title,body,extra=''):
        return (f'<section class="dfb-ai-section {extra}">'
                f'<div class="dfb-ai-sec-head"><span>{number}</span><h3>{e(title)}</h3></div>'
                f'<div class="dfb-ai-sec-body">{body}</div></section>')
    metrics=''.join('<div class="dfb-ai-metric"><div class="dfb-ai-metric-label">'+e(label)+'</div>'
                    '<div class="dfb-ai-metric-value">'+e(value)+'</div>'
                    '<div class="dfb-ai-metric-note">'+e(note)+'</div></div>'
                    for label,value,note in _report_metric_cells(d))
    if obj is not None:
        intro=(f'<div class="dfb-ai-summary-tag">핵심 요약</div>'
               f'<p class="dfb-ai-summary-text">{e(obj["summary"])}</p>'
               + (f'<p class="dfb-ai-summary-sub">{e(obj["interpretation"])}</p>' if obj['interpretation'] else ''))
        content=(section('01','근거 숫자','<div class="dfb-ai-metrics">'+metrics+'</div>')
                 + section('02','진단에 작용한 요인',bullets(obj['factors']))
                 +section('03','먼저 검토할 지원 방향',bullets(_support_directions_for_report(obj,d)))
                 +_policy_cards_html(d)
                 +section('04','현장에서 확인할 사항',_onsite_check_html(obj['onsite_checks'],d))
                 +(section('05','현장 결과에 따른 다음 판단',
                    '<div class="dfb-ai-decisions">'+''.join(
                        f'<div class="dfb-ai-decision"><span class="dfb-ai-decision-index">조건 {i}</span><p>{e(x)}</p></div>'
                        for i,x in enumerate(obj['decision_paths'],1))+'</div>') if obj['decision_paths'] else '')
                 +section('07' if obj['decision_paths'] else '06','다음 데이터 갱신 시 확인할 지표',_next_refresh_html(d),'dfb-ai-refresh')
                 +section('08' if obj['decision_paths'] else '07','분석의 한계',f'<p>{e(obj["limitations"])}</p>','dfb-ai-limits'))
    else:
        # Failed structured output should become a readable, verified draft,
        # not a wall of raw JSON; genuine older plain text remains supported.
        looks_like_json=bool(re.search(r'^\s*(?:```json\s*)?[\{\[]',str(raw or ''),re.I))
        if looks_like_json:
            return ('<div class="dfb-ai-muted" style="margin-bottom:12px">'
                    'Gemini 응답이 불완전합니다. 페이지를 새로고침해 다시 시도해 주세요.</div>')
        lines=_clean_report_language(str(raw or '')).splitlines()
        parts=[]; buf=[]
        def flush():
            if buf:
                parts.append('<p>'+e(' '.join(buf))+'</p>')
                buf.clear()
        for line in lines:
            clean=line.strip()
            if not clean:
                flush();continue
            if re.match(r'^#{1,5}\s+|^\d+[.)]\s+[^:]+$',clean):
                flush()
                title=re.sub(r'^#{1,5}\s+|^\d+[.)]\s*','',clean)
                parts.append('<h4>'+e(title)+'</h4>')
            elif re.match(r'^[-*•]\s+',clean):
                flush();parts.append('<div class="dfb-ai-legacy-bullet">'+e(re.sub(r'^[-*•]\s+','',clean))+'</div>')
            else:
                buf.append(clean)
        flush()
        intro=('<div class="dfb-ai-summary-tag">AI 분석</div>'
               '<p class="dfb-ai-summary-text">기존 생성 보고서를 표시하고 있습니다. '
               '새 구성으로 다시 생성하면 요약·요인·지원 방향이 구분되어 나타납니다.</p>')
        content=(section('01','근거 숫자','<div class="dfb-ai-metrics">'+metrics+'</div>')
                 +section('02','AI 분석 내용',''.join(parts),'dfb-ai-legacy')
                 +_policy_cards_html(d)
                 +section('03','다음 데이터 갱신 시 확인할 지표',_next_refresh_html(d),'dfb-ai-refresh'))
    return '<article class="dfb-ai-report"><div class="dfb-ai-summary">'+intro+'</div>'+content+'</article>'


def _ai_report_pdf_text(raw: str, d) -> str:
    """Make structured results human-readable for the existing Korean PDF writer."""
    obj=_ai_report_payload(raw)
    if obj is None:
        if re.search(r'^\s*(?:```json\s*)?[\{\[]',str(raw or ''),re.I):
            return _grounded_draft(d)
        return _clean_report_language(str(raw))
    parts=['01 / 핵심 요약',obj['summary'],obj['interpretation'],'',
           '02 / 검증된 근거 숫자']
    parts.extend(f'- {name}: {value} ({note})' for name,value,note in _report_metric_cells(d))
    parts.extend(['','03 / 진단에 작용한 요인'])
    parts.extend('- '+x for x in obj['factors'])
    parts.extend(['','04 / 먼저 검토할 지원 방향'])
    parts.extend('- '+x for x in _support_directions_for_report(obj,d))
    parts.extend(['','05 / 지원 방향과 연계된 정책·지원사업 참고 후보',_policy_pdf_text(d)])
    parts.extend(['','06 / 현장 확인 사항'])
    for i, item in enumerate(_onsite_checks_for_report(obj['onsite_checks'],d), 1):
        intro, check_parts=_onsite_check_segments(item)
        # PDF writer joins adjacent plain-text lines into one paragraph.
        # A blank line separates each survey heading from its details; list
        # markers force 가/나/다 into distinct, indented, aligned PDF rows.
        parts.append(f'**현장 확인 {i:02d}**')
        parts.append('')
        if intro:
            parts.append(intro)
            parts.append('')
        if check_parts:
            parts.extend(f'- **({mark})** {body}' for mark,body in check_parts)
        else:
            # Avoid asserting a (가) label when the AI gave no such structure.
            parts.append(str(item))
        parts.append('')
    if obj['decision_paths']:
        parts.extend(['','07 / 현장 결과에 따른 다음 판단'])
        parts.extend(f'- 조건 {i}: {x}' for i,x in enumerate(obj['decision_paths'],1))
    parts.extend(['','08 / 다음 데이터 갱신 시 확인할 지표' if obj['decision_paths'] else '07 / 다음 데이터 갱신 시 확인할 지표'])
    parts.append('2025년 말 기준의 과거 지표이며, 동일한 자료 기준으로 갱신 시 비교할 항목입니다. 예측이나 정책 성과 목표가 아닙니다.')
    parts.extend(f'- {title} | 현재 기준: {baseline} | 다음 확인: {check}'
                 for title,baseline,check in _next_refresh_indicators(d))
    parts.extend(['','09 / 해석상의 한계' if obj['decision_paths'] else '08 / 해석상의 한계',obj['limitations']])
    return '\n'.join(parts)

@st.cache_data(ttl=6*60*60, max_entries=300, show_spinner=False)
def _gemini_generate_cached(unit: str, data_json: str, _api_key: str):
    """Generate AI report with bounded retries for transient Gemini server failures.

    Never retry 429 quota errors or authentication errors; never expose the API key.
    A failed request is not cached, so the existing draft remains available.
    """
    data = json.loads(data_json)
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent'
    headers = {'x-goog-api-key': _api_key, 'Content-Type': 'application/json'}
    payload = {
        'contents': [{'role': 'user', 'parts': [{'text': _prompt(data)}]}],
        'generationConfig': {
            'temperature': 0.15,
            'maxOutputTokens': 6200,
            'responseMimeType': 'application/json',
        },
    }
    transient_codes = {500, 502, 503, 504}
    max_attempts = 3  # first request + at most 2 retries

    for attempt in range(max_attempts):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=45)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            if attempt == max_attempts - 1:
                raise RuntimeError(
                    'Gemini 서버 연결이 불안정해 자동 재시도 후에도 응답을 받지 못했습니다. '
                    '보고서 페이지를 새로고침해 다시 시도해 주세요.'
                ) from exc
        else:
            if response.ok:
                try:
                    body = response.json()
                except ValueError as exc:
                    raise RuntimeError('Gemini 응답 형식을 읽을 수 없습니다. 보고서 페이지를 새로고침해 다시 시도해 주세요.') from exc
                result = '\n'.join(
                    part.get('text', '')
                    for candidate in body.get('candidates', [])
                    for part in candidate.get('content', {}).get('parts', [])
                    if isinstance(part, dict)
                )
                if not result.strip():
                    raise RuntimeError('Gemini가 보고서 내용을 반환하지 않았습니다. 페이지를 새로고침해 다시 시도해 주세요.')
                if not _ai_report_is_usable(result):
                    raise RuntimeError('Gemini 응답이 불완전하여 AI 보고서로 표시하지 않았습니다. 페이지를 새로고침해 다시 시도해 주세요.')
                return result.strip()
            if response.status_code == 429:
                raise RuntimeError('Gemini API 사용량 한도(HTTP 429)를 확인해 주세요. 자동 재시도하지 않습니다.')
            if response.status_code in (401, 403):
                raise RuntimeError('Gemini API 키 또는 프로젝트 권한을 확인해 주세요.')
            if response.status_code == 404:
                raise RuntimeError('선택한 Gemini 모델을 사용할 수 없습니다. Google AI Studio에서 모델 사용 가능 여부를 확인해 주세요.')
            if response.status_code not in transient_codes:
                raise RuntimeError(f'Gemini API 응답 오류 (HTTP {response.status_code}).')
            if attempt == max_attempts - 1:
                raise RuntimeError(
                    f'Gemini 서버가 일시적으로 응답하지 않습니다 (HTTP {response.status_code}). '
                    '자동 재시도 2회 후에도 실패했습니다. 보고서 페이지를 새로고침해 다시 시도해 주세요.'
                )
        # Exponential backoff with jitter to avoid retry storms (no extra quota requests on 429).
        time.sleep((2 ** attempt) + random.uniform(0.0, 0.4))

    raise RuntimeError('Gemini 보고서를 생성하지 못했습니다. 보고서 페이지를 새로고침해 다시 시도해 주세요.')

def _report_back_url(unit: str) -> str:
    """Return to the officer map and restore the previously viewed region/layer."""
    base_url=urlsplit(st.context.url)
    available_gus=set(pd.read_csv(ROOT/'data/officer_dongs.csv',usecols=['gu'])['gu'].dropna())
    gu=st.query_params.get('return_gu','대구 전체')
    if gu!='대구 전체' and gu not in available_gus:
        gu='대구 전체'
    layer=st.query_params.get('return_layer','diagnosis')
    if layer not in ('diagnosis','status'):
        layer='diagnosis'
    query=urlencode({'map_unit':unit,'map_gu':gu,'map_layer':layer})
    return urlunsplit((base_url.scheme,base_url.netloc,base_url.path,query,''))


def _draft_html(base: str) -> str:
    """Render source-only text as a legible report, never as pale code text."""
    chunks=[]
    for line in base.splitlines():
        line=line.strip()
        if not line:
            continue
        safe_line=escape(line)
        if len(line)>4 and line[:2].isdigit() and line[2:5]==' / ':
            chunks.append(f'<h3>{safe_line}</h3>')
        else:
            chunks.append(f'<p>{safe_line}</p>')
    return '<section class="dfb-report-paper">'+''.join(chunks)+'</section>'



def _draft_report_html(d) -> str:
    """Render the source-only first draft in the same visual system as AI reports.

    All observations and factors come from officer CSV / supplied report examples;
    no missing policy names or model outcomes are invented for the draft.
    """
    def e(value):
        return escape(str(value if value is not None else '자료 없음'), quote=True)

    g=d['diagnosis']
    s=d['status']
    kind=str(g['bottleneck'])
    if kind=='진입 병목':
        meaning='기존 점포의 생존에 비해 신규 진입이 상대적으로 적은 유형입니다.'
    else:
        meaning='신규 진입에 비해 점포 생존 안정성이 상대적으로 취약한 유형입니다.'
    accuracy=_pct(g.get('past_accuracy'))
    consistency='일치' if g.get('rule_agree') else '불일치 · 현장 확인 우선'

    def section(index, title, contents, extra=''):
        return (f'<section class="dfb-ai-section {extra}">'
                f'<div class="dfb-ai-sec-head"><span>{index}</span><h3>{e(title)}</h3></div>'
                f'<div class="dfb-ai-sec-body">{contents}</div></section>')

    def lines(items):
        if not items:
            return '<p class="dfb-ai-muted">제공된 분석 자료가 없습니다.</p>'
        return '<ul class="dfb-ai-list">'+''.join(f'<li>{e(x)}</li>' for x in items)+'</ul>'

    overview=(f'<div class="dfb-ai-summary-tag">진단 요약 · 2025년 말</div>'
              f'<p class="dfb-ai-summary-text">{e(d["unit"])}은(는) '
              f'<strong>{e(kind)}</strong>으로 진단됐습니다. {e(meaning)}</p>'
              f'<p class="dfb-ai-summary-sub">대구 정체 동 65곳과 비교한 상대 평가입니다. '
              f'병목 분류 확신도는 {e(g.get("confidence"))} '
              f'(과거 같은 확신도 구간 적중률 {e(accuracy)})이며, '
              f'단순 지표와 모델 판정은 <strong>{e(consistency)}</strong>입니다. '
              '이 수치는 해당 지역의 미래 발생 확률이 아닙니다.</p>')

    metric_cards=''.join(
        '<div class="dfb-ai-metric">'
        f'<div class="dfb-ai-metric-label">{e(label)}</div>'
        f'<div class="dfb-ai-metric-value">{e(value)}</div>'
        f'<div class="dfb-ai-metric-note">{e(note)}</div></div>'
        for label,value,note in _report_metric_cells(d)
    )

    factors=list(d.get('top_factors') or [])
    factor_html=(lines(factors) +
                 '<p class="dfb-draft-caption">주요 요인은 모델 입력자료의 상대적 특성입니다. '
                 '요인만으로 원인이나 정책 효과를 단정할 수 없습니다.</p>')

    supplied_types=list(d.get('policy_types') or [])
    if supplied_types:
        support=(lines(supplied_types)
                 +'<p class="dfb-draft-caption">검토 가능한 지원 유형이며, 적용 여부는 해당 지역의 현장 여건 확인 후 판단합니다.</p>')
    elif kind=='진입 병목':
        support=('<p>신규 입점이 적은 이유를 먼저 구분해야 합니다. 실제 공실·임대료와 지역 수요를 확인하고, '
                 '진입 장애가 확인되면 입점 여건 개선을 검토합니다. 기존 점포가 안정적이라면 무리한 신규 유치보다 '
                 '수요와 업종 구성을 추가로 살펴봅니다.</p>')
    else:
        support=('<p>폐업이 집중되는 업력과 실제 폐업 사유를 먼저 확인합니다. 초기 영업 단계의 어려움이 확인되면 '
                 '운영 안정·경영 상담의 필요성을 검토하고, 업종 경쟁이나 비용 부담이 주요 요인인지 현장에서 구분합니다.</p>')

    checks=list(d.get('check_on_site') or [])
    if not checks:
        checks=(['실제 공실 및 신규 입점 가능 공간 확인',
                 '임대료·업종 구성과 지역 수요 조사',
                 '낮은 신규 진입이 안정적인 상권 때문인지 진입 장애 때문인지 구분']
                if kind=='진입 병목'
                else ['초기 영업 점포의 폐업 사유 확인',
                      '업종 집중·경쟁 및 임대료 등 비용 조건 확인',
                      '주민·방문객 수요와 현장 이용 흐름 확인'])
    check_html=lines(checks)

    limitation=('인허가 기록 및 인구 관련 변수에 기반한 과거 자료의 상대적 진단입니다. '
                '매출, 개별 점포 성공, 정책 효과 또는 지원 우선순위를 예측하지 않습니다. '
                '과거 병목 분류 적중률은 단순 폐업률 규칙보다 우수함을 보장하지 않습니다.')
    return (
        '<article class="dfb-ai-report dfb-draft-report">'
        f'<div class="dfb-ai-summary">{overview}</div>'
        + section('01','지역 현황', '<div class="dfb-ai-metrics">'+metric_cards+'</div>')
        + section('02','진단에 작용한 주요 요인',factor_html)
        + '<div class="dfb-ai-side-grid">'
        + section('03','정책 검토',support,'dfb-ai-side')
        + section('04','현장 조사',check_html,'dfb-ai-side')
        + '</div>'
        + section('05','해석상 한계',f'<p>{e(limitation)}</p>','dfb-ai-limits')
        + '</article>'
    )


def _visual_report_pdf(*, unit: str, generated: str, d) -> bytes:
    """Build a print-ready, Korean-font PDF with the same content hierarchy and
    card/column design as the native Gemini report page.

    Uses only ReportLab, already required by the deployed project. Unlike the
    previous text-only PDF, each section is rendered from the same normalized
    report data as _ai_report_html; no additional Gemini call is made.
    """
    from io import BytesIO
    from xml.sax.saxutils import escape as xml_escape
    from reportlab.lib import colors as C
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_LEFT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, KeepTogether
    from report_pdf import _fonts

    normal, bold = _fonts()  # the same installed Korean fonts as the original PDF
    raw = _ai_report_payload(generated)
    if raw is None:
        raise ValueError('정상적인 Gemini 보고서 내용이 없어 PDF를 생성하지 못했습니다.')

    # A4 margins and card spacing are scaled to retain the web report's design.
    width, height = A4
    left = right = 38
    usable = width - left - right
    gutter = 10
    primary = C.HexColor('#B95B1D')
    ink = C.HexColor('#202630')
    body_color = C.HexColor('#384251')
    muted = C.HexColor('#697480')
    border = C.HexColor('#E1E4E8')
    warm = C.HexColor('#FBF8F5')
    pale = C.HexColor('#FAFAFA')
    pale_orange = C.HexColor('#FFF6EC')

    def esc(value):
        s=str(value if value is not None else '')
        return xml_escape(s.replace('−','-').replace('–','-').replace('—','-'))

    def st(name,size=9,leading=None,heavy=False,color=None,after=0,before=0):
        return ParagraphStyle(
            'V-'+name,fontName=bold if heavy else normal,fontSize=size,
            leading=leading or size*1.57,textColor=color or body_color,
            wordWrap='CJK',alignment=TA_LEFT,spaceAfter=after,spaceBefore=before,
            allowWidows=0,allowOrphans=0,
        )

    ss={
        'kicker':st('kicker',9.0,12,True,muted,after=8),
        'title':st('title',22,30,True,ink,after=5),
        'meta':st('meta',8.3,13,False,muted),
        'status':st('status',8.5,13,True,primary),
        'heading':st('heading',11.2,17,True,ink),
        'number':st('number',9.2,16,True,primary),
        'body':st('body',9.15,15.2,False,body_color),
        'list':st('list',9.0,15.3,False,body_color),
        'small':st('small',8.0,12.4,False,muted),
        'smBold':st('smBold',8.2,13,True,ink),
        'metric':st('metric',16,21,True,ink),
        'metriclabel':st('metriclabel',8.0,12,True,muted),
        'metricnote':st('metricnote',7.2,10.3,False,muted),
        'summarytag':st('summarytag',9.2,13,True,primary),
        'summary':st('summary',11.7,19.4,True,ink),
        'summarysub':st('summarysub',9,15,False,muted),
        'policytitle':st('policytitle',9.8,14,True,primary),
        'policybody':st('policybody',8.2,12.8,False,body_color),
        'policymeta':st('policymeta',7.5,11.5,False,muted),
        'policystatus':st('policystatus',7.3,11.2,True,C.HexColor('#8F5928')),
        'onindex':st('onindex',8.7,13,True,primary),
        'onbody':st('onbody',8.4,13,False,body_color),
        'onmark':st('onmark',8.4,13,True,primary),
        'refreshname':st('refreshname',9.0,13.5,True,ink),
        'refreshbase':st('refreshbase',8.1,12,True,primary),
    }

    def P(value,style='body'):
        return Paragraph(esc(value).replace('\n','<br/>'),ss[style])

    def card(contents,*,col_width,bg=C.white,border_color=border,accent=False,pad=12,space=0):
        # One-cell tables are PDF-native equivalents of web cards.
        if not isinstance(contents,list):
            contents=[contents]
        t=Table([[contents]],colWidths=[col_width],hAlign='LEFT')
        commands=[('BACKGROUND',(0,0),(-1,-1),bg),('BOX',(0,0),(-1,-1),.65,border_color),
                  ('LEFTPADDING',(0,0),(-1,-1),pad),('RIGHTPADDING',(0,0),(-1,-1),pad),
                  ('TOPPADDING',(0,0),(-1,-1),pad),('BOTTOMPADDING',(0,0),(-1,-1),pad),
                  ('VALIGN',(0,0),(-1,-1),'TOP')]
        if accent: commands.append(('LINEBEFORE',(0,0),(0,-1),3.1,primary))
        t.setStyle(TableStyle(commands))
        if space: t.spaceAfter=space
        return t

    def card_grid(entries,ncols,renderer, *, gap=10):
        """Rows can split between pages; each card keeps its contents together."""
        if not entries: return []
        size=(usable - gap*(ncols-1))/ncols
        rows=[]
        for start in range(0,len(entries),ncols):
            pack=entries[start:start+ncols]
            row=[]
            for i in range(ncols):
                if i<len(pack): row.append(renderer(pack[i],size))
                else: row.append('')
            rows.append(row)
        # First cell has no left gap; all subsequent cells reserve a gap.
        colw=[size]+[size+gap]*(ncols-1)
        table=Table(rows,colWidths=colw,hAlign='LEFT',splitByRow=1)
        table.setStyle(TableStyle([
            ('VALIGN',(0,0),(-1,-1),'TOP'),
            ('LEFTPADDING',(0,0),(-1,-1),0),
            ('RIGHTPADDING',(0,0),(-1,-1),0),
            ('TOPPADDING',(0,0),(-1,-1),0),
            ('BOTTOMPADDING',(0,0),(-1,-1),gap),
            ('LEFTPADDING',(1,0),(-1,-1),gap),
        ]))
        # The first column has size+gap/2, so its inner table width is safe.
        return [table]

    story=[]
    def sep(above=13,below=13):
        story.append(Spacer(1,above))
        story.append(HRFlowable(width='100%',thickness=.7,color=border))
        story.append(Spacer(1,below))

    def section(number,title):
        sep(15,15)
        head=Table([[P(number,'number'),P(title,'heading')]],colWidths=[30,usable-30],hAlign='LEFT')
        head.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),
                                  ('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),
                                  ('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
        head.spaceAfter=14
        # Don't strand a section heading alone at the foot of a PDF page.
        head.keepWithNext=1
        story.append(head)

    def add_bullets(items):
        for item in items:
            if not str(item).strip(): continue
            t=Table([[P('•','onmark'),P(item,'list')]],colWidths=[17,usable-17],hAlign='LEFT')
            t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),
                ('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),
                ('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
            story.append(t)

    diag=d.get('diagnosis') or {}
    typ=str(diag.get('bottleneck') or '')
    conf=str(diag.get('confidence') or '')
    is_survival=(typ=='생존 병목')
    status_note=('들어오는 힘보다 버티는 힘이 약함' if is_survival else
                 '기존 점포 생존에 비해 신규 진입이 적음')
    accuracy=diag.get('past_accuracy')
    try: accuracy_text=f'과거 같은 확신도 구간 적중률 {float(accuracy):.0%}'
    except (TypeError,ValueError): accuracy_text='과거 같은 확신도 구간의 모델 결과'
    agrees=bool(diag.get('rule_agree'))
    compare='일치' if agrees else '추가 확인 필요'
    compare_note=('단순 지표 판정과 같은 방향' if agrees else '단순 지표와 달라 현장 확인 필요')

    story.extend([P('DAEGU FOOD BIZ  ·  동별 진단 리포트','kicker'),
                  P(unit,'title'),
                  P('분석 기준 2025년 말  |  대구 정체 동 65곳과 비교한 상대적 병목 진단','meta'),
                  Spacer(1,12)])
    def overview_card(entry,w):
        label,value,note,highlight=entry
        contents=[P(label,'metriclabel'),Spacer(1,7),P(value,'smBold'),Spacer(1,5),P(note,'metricnote')]
        return card(contents,col_width=w,bg=(pale_orange if highlight else pale),pad=11)
    overview=[('진단',typ,status_note,True),('모델 확신도',conf,accuracy_text,False),
              ('단순 지표와 비교',compare,compare_note,False)]
    story.extend(card_grid(overview,3,overview_card,gap=gutter))
    story.append(Spacer(1,12))
    story.append(P('Gemini AI 진단 보고서','heading'))
    story.append(Spacer(1,9))

    summary=[P('핵심 요약','summarytag'),Spacer(1,8),P(raw.get('summary'),'summary')]
    if raw.get('interpretation'):
        summary.extend([Spacer(1,9),P(raw['interpretation'],'summarysub')])
    story.append(card(summary,col_width=usable,bg=warm,accent=True,pad=16))

    section('01','근거 숫자')
    def metric_card(entry,w):
        title,value,note=entry
        return card([P(title,'metriclabel'),Spacer(1,8),P(value,'metric'),Spacer(1,8),P(note,'metricnote')],
                    col_width=w,bg=pale,pad=12)
    story.extend(card_grid(_report_metric_cells(d),3,metric_card,gap=gutter))

    section('02','진단에 작용한 요인')
    add_bullets(raw.get('factors') or [])

    section('03','먼저 검토할 지원 방향')
    add_bullets(_support_directions_for_report(raw,d))

    section('연계','분석 결과와 연결한 정책·지원사업 참고 정보')
    story.append(P('종료된 사업은 지난 공고 사례입니다. 신청 전 최신 공고를 확인해 주세요.','small'))
    story.append(Spacer(1,9))
    policies=_policy_candidates(d)
    if policies:
        def policy_card(p,w):
            status=('운영 사례 · 지난 공고' if p.get('archived') else
                    ('서비스·상담 안내' if p.get('status') in ('서비스 안내','상담 안내','입점 상담') else '접수 여부 확인'))
            url=str(p.get('url') or '')
            title=esc(p.get('name') or '')
            if url.startswith(('https://','http://')):
                title=f'<link href="{xml_escape(url, {chr(34): "&quot;"})}" color="#A64B26">{title}</link>'
            contents=[Paragraph(title,ss['policytitle']),Spacer(1,4),P(status,'policystatus'),
                      Spacer(1,7),P(f'{p.get("group","")}  ·  {p.get("rule","")}','policymeta'),
                      Spacer(1,8),P(_policy_rule_reason(p),'policybody'),Spacer(1,7),
                      P('대상(공고 기준): '+str(p.get('eligible','')),'policymeta'),
                      P('확인 상태: '+str(p.get('status','')),'policymeta'),
                      P('확인 사항: '+str(p.get('note','')),'policymeta'),
                      Spacer(1,5),P(str(p.get('agency') or ''),'policymeta')]
            if url.startswith(('https://','http://')):
                contents.append(Paragraph(f'<link href="{xml_escape(url, {chr(34): "&quot;"})}" color="#A64B26"><u>공식 안내·근거 열기</u></link>', ss['policymeta']))
            return card(contents,col_width=w,pad=11)
        story.extend(card_grid(policies,2,policy_card,gap=gutter))
    else:
        story.append(P('현재 분석 자료와 규칙에 연결되는 정책 후보가 없습니다.'))

    section('04','현장에서 확인할 사항')
    onsite=_onsite_checks_for_report(raw.get('onsite_checks') or [],d)
    def onsite_card(item,w):
        idx,record=item
        intro, parts=_onsite_check_segments(record)
        contents=[P(f'현장 확인 {idx:02d}','onindex'),Spacer(1,10)]
        if intro: contents.extend([P(intro,'onbody'),Spacer(1,6)])
        for mark,line in parts:
            contents.extend([P('('+mark+')','onmark'),P(line,'onbody'),Spacer(1,6)])
        return card(contents,col_width=w,bg=C.HexColor('#FCFCFC'),pad=11)
    story.extend(card_grid(list(enumerate(onsite,1)),3,onsite_card,gap=gutter))

    if raw.get('decision_paths'):
        section('05','현장 결과에 따른 다음 판단')
        for n,path in enumerate(raw['decision_paths'],1):
            story.append(card([P(f'조건 {n}','onindex'),Spacer(1,4),P(path,'body')],
                              col_width=usable,bg=C.HexColor('#FBFBFA'),pad=11,space=9))

    section('07' if raw.get('decision_paths') else '06','다음 데이터 갱신 시 확인할 지표')
    story.append(P('2025년 말 기준 과거 지표이며, 동일한 데이터 기준으로 비교합니다. 예측이나 성과 목표가 아닙니다.','small'))
    story.append(Spacer(1,10))
    def refresh_card(row,w):
        name,baseline,check=row
        return card([P(name,'refreshname'),Spacer(1,5),P('현재 기준 · '+str(baseline),'refreshbase'),
                     Spacer(1,6),P(check,'onbody')],col_width=w,bg=C.HexColor('#FFFEFC'),pad=12)
    story.extend(card_grid(_next_refresh_indicators(d),2,refresh_card,gap=gutter))

    section('08' if raw.get('decision_paths') else '07','분석의 한계')
    story.append(card([P(raw.get('limitations'),'body')],col_width=usable,bg=C.HexColor('#F8F9FA'),pad=13))

    if typ=='진입 병목':
        story.append(Spacer(1,12))
        story.append(card([P('필수 현장 조사','onindex'),Spacer(1,5),P(_field_survey('진입 병목'),'body')],
                          col_width=usable,bg=pale_orange,pad=11))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(border)
        canvas.line(left,35,width-right,35)
        canvas.setFont(normal,8)
        canvas.setFillColor(muted)
        canvas.drawString(left,23,'DAEGU FOOD BIZ  ·  동별 AI 진단 보고서')
        canvas.drawRightString(width-right,23,str(doc.page))
        canvas.restoreState()

    mem=BytesIO()
    pdf=SimpleDocTemplate(mem,pagesize=A4,leftMargin=left,rightMargin=right,
        topMargin=42,bottomMargin=49,title=f'{unit} Gemini AI 진단 보고서',author='DAEGU FOOD BIZ')
    pdf.build(story,onFirstPage=footer,onLaterPages=footer)
    return mem.getvalue()


def show_report_page(unit: str):
    d=_input_for_report(unit)
    if d is None:
        st.error('선택한 지역의 데이터가 없습니다.')
        return
    if d.get('out_of_scope'):
        st.warning('이 지역은 병목 예측 대상이 아닙니다. 담당자용 지도에서 과거 현황만 확인할 수 있습니다.')
        return

    # Report route: clicking '이 동의 진단 리포트 보기' directly opens a Gemini
    # report, never a draft. Cache successful results per selected dong.
    # A failed API request shows an honest error, NOT a relabeled draft.
    generated=st.session_state.setdefault('dfb_generated',{}).get(unit)
    if generated and not _ai_report_is_usable(generated):
        st.session_state['dfb_generated'].pop(unit,None)
        generated=None
    if not generated:
        api_key=_key()
        if not api_key:
            st.error('Gemini API 키가 등록되지 않아 AI 보고서를 열 수 없습니다. Streamlit Secrets의 GEMINI_API_KEY를 확인해 주세요.')
            st.stop()
        if not _free_confirmed():
            st.error('Gemini 무료 사용 설정을 확인할 수 없습니다. Streamlit Secrets의 GEMINI_FREE_TIER_CONFIRMED = true를 확인해 주세요.')
            st.stop()
        with st.spinner('Gemini AI가 지역 진단과 정책·지원사업 참고 정보를 작성하고 있습니다...'):
            try:
                generated=_gemini_generate_cached(
                    unit,json.dumps(d,ensure_ascii=False,sort_keys=True,default=str),api_key)
                if not _ai_report_is_usable(generated):
                    raise RuntimeError('Gemini 보고서가 불완전합니다. 페이지를 새로고침해 다시 시도해 주세요.')
            except (RuntimeError, requests.RequestException) as exc:
                st.error('AI 보고서를 생성하지 못했습니다. ' + str(exc))
                st.info('오류가 계속되면 Gemini API 설정을 확인한 뒤 이 페이지를 새로고침해 주세요.')
                st.stop()
            st.session_state['dfb_generated'][unit]=generated

    # These styles apply only to the native report route; the HTML map/landing
    # page, animations and filters are not altered.
    st.markdown("""<style>
    [data-testid="stMainBlockContainer"],.block-container{
      max-width:980px!important;margin:0 auto!important;padding:22px 26px 26px!important;
    }
    .dfb-report-rule{border-top:2px solid #202125;margin:0 0 16px}
    .dfb-report-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
    .dfb-report-kicker{font-size:11px;font-weight:800;letter-spacing:.13em;color:#5f6670!important}
    .dfb-report-date{font-size:12px;color:#636a75!important;font-weight:600}
    .dfb-report-title{font-size:clamp(30px,3vw,38px)!important;line-height:1.2!important;font-weight:850!important;
      letter-spacing:-.055em!important;margin:10px 0 8px!important;color:#111214!important}
    .dfb-report-status-badge{display:inline-flex;align-items:center;justify-content:center;padding:10px 14px;border-radius:12px;
      background:#f3f0ee;color:#454b55!important;font-size:13px!important;font-weight:800!important;white-space:nowrap}
    .dfb-summary-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:14px 0 18px}
    .dfb-summary-card{border:1px solid #e1e4e8;background:#f7f5f3;padding:18px 18px 16px;border-radius:18px}
    .dfb-summary-card.entry{background:#eef4ff;border-color:#d7e2f6}
    .dfb-summary-card.survival{background:#fff1e6;border-color:#efd4bf}
    .dfb-summary-label{font-size:13px!important;font-weight:800!important;color:#5f6670!important;margin-bottom:8px}
    .dfb-summary-value{font-size:20px!important;line-height:1.3!important;font-weight:850!important;color:#111214!important;letter-spacing:-.03em}
    .dfb-summary-note{font-size:13px!important;color:#555d67!important;line-height:1.55!important;margin-top:6px}
    .dfb-report-brief{border-top:1px solid #e1e4e8;border-bottom:1px solid #e1e4e8;
      padding:10px 0;margin:0 0 14px;font-size:12px!important;line-height:1.65!important;color:#626b76!important}
    .dfb-report-brief strong{color:#242830!important;font-weight:800!important}
    .dfb-report-brief .sep{margin:0 10px;color:#c4c8cf!important}
    @media(max-width:760px){.dfb-summary-grid{grid-template-columns:1fr}.dfb-report-title{font-size:30px!important}.dfb-report-brief .sep{display:none}
      .dfb-report-brief strong{display:inline-block;margin-right:6px}}

    .dfb-report-paper{
      background:#fff;border:1px solid #d9dce0;padding:22px 24px 23px;
      color:#17191c!important;font-size:14px;line-height:1.8;
    }
    .dfb-report-paper h3{font-size:17px!important;font-weight:800!important;color:#111214!important;
       margin:23px 0 8px!important;letter-spacing:-.03em}
    .dfb-report-paper h3:first-child{margin-top:0!important}
    .dfb-report-paper p{font-size:14px!important;line-height:1.8!important;
       color:#17191c!important;margin:0 0 9px!important;opacity:1!important}
    .dfb-report-section-title{display:block;
       font-size:19px!important;line-height:1.5!important;
       font-weight:850!important;letter-spacing:-.025em;margin:20px 0 10px!important;
       padding:0!important;color:#17191c!important}
    .dfb-report-mode{font-size:13px!important;color:#666f79!important;
       font-weight:650!important;letter-spacing:-.01em}
    /* Prevent native Streamlit blocks from inserting oversized gaps between
       the report title, its body, and the action row. */
    [data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"]{
       gap:.5rem!important}
    .dfb-report-paper{margin-top:0!important}
    /* Structured Gemini report: neutral municipal tone, distinct sections, responsive. */
    .dfb-ai-report{font-family:inherit;color:#17202b!important;background:#fff;border:1px solid #e0e3e6;
      border-radius:13px;overflow:hidden;margin:0 0 8px}
    .dfb-draft-report .dfb-ai-summary{background:linear-gradient(105deg,#f5f7fa,#fff 85%);
      border-left-color:#6d819e}
    .dfb-draft-report .dfb-ai-summary-tag{color:#4e647e!important}
    .dfb-draft-report .dfb-ai-summary-text strong{color:#213c63!important}
    .dfb-draft-caption{color:#6a7480!important;font-size:12px!important;
      line-height:1.65!important;margin:12px 0 0!important}
    .dfb-draft-empty{color:#404b5b!important;font-size:14px!important;font-weight:800!important;
      margin:0 0 8px!important}
    .dfb-ai-summary{padding:24px 27px 22px;background:linear-gradient(105deg,#fbf8f5,#fff 80%);
      border-bottom:1px solid #e6e1da;border-left:4px solid #b95b1d}
    .dfb-ai-summary-tag{font-size:12px!important;font-weight:850;color:#9a4f1e!important;letter-spacing:.02em;margin-bottom:10px}
    .dfb-ai-summary-text{font-size:18px!important;line-height:1.75!important;font-weight:760!important;
      letter-spacing:-.02em;color:#1b2635!important;margin:0!important;word-break:keep-all;overflow-wrap:break-word}
    .dfb-ai-summary-sub{font-size:14px!important;line-height:1.8!important;color:#5e6570!important;
      margin:11px 0 0!important;word-break:keep-all;overflow-wrap:break-word}
    .dfb-ai-section{padding:20px 27px 21px;border-bottom:1px solid #e8ebef}
    .dfb-ai-section:last-child{border-bottom:0}
    .dfb-ai-sec-head{display:flex;align-items:baseline;gap:10px;margin:0 0 13px}
    .dfb-ai-sec-head>span{color:#af602a!important;font-size:12px!important;font-weight:850!important;letter-spacing:.05em}
    .dfb-ai-sec-head h3{font-size:16px!important;line-height:1.5!important;font-weight:850!important;
      letter-spacing:-.025em;color:#202630!important;margin:0!important}
    .dfb-ai-sec-body p{font-size:14px!important;line-height:1.75!important;margin:0 0 10px!important;color:#384251!important}
    .dfb-ai-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
    .dfb-ai-metric{border:1px solid #e5e7ea;background:#fafafa;border-radius:9px;padding:14px 15px;min-width:0}
    .dfb-ai-metric-label{font-size:12px!important;color:#66707b!important;font-weight:700!important;margin-bottom:7px}
    .dfb-ai-metric-value{font-size:21px!important;line-height:1.2!important;color:#17202b!important;font-weight:900!important;
      letter-spacing:-.04em;white-space:nowrap}
    .dfb-ai-metric-note{font-size:11px!important;color:#727a85!important;margin-top:8px;line-height:1.4!important}
    .dfb-ai-list{list-style:none!important;padding:0!important;margin:0!important;display:flex;flex-direction:column;gap:12px}
    .dfb-ai-list li{position:relative;padding-left:16px;font-size:14px!important;line-height:1.75!important;
      color:#384251!important;word-break:keep-all;overflow-wrap:break-word}
    .dfb-ai-list li::before{content:' ';position:absolute;top:.7em;left:0;width:6px;height:6px;
      background:#b96129;border-radius:50%}
    .dfb-ai-side-grid{display:block;border-bottom:1px solid #e8ebef}
    .dfb-ai-side-grid>.dfb-ai-section{border-bottom:0}
    .dfb-ai-side-grid>.dfb-ai-section+.dfb-ai-section{border-top:1px solid #e8ebef}
    /* Structured three-part onsite checks: keep (가)(나)(다) readable and aligned. */
    .dfb-onsite-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
    .dfb-onsite-item{min-width:0;border:1px solid #e4e7eb;border-radius:9px;background:#fcfcfb;padding:12px 13px 10px}
    .dfb-onsite-index{font-size:11px!important;line-height:1.5!important;color:#9b5728!important;
       font-weight:850!important;letter-spacing:.02em;margin-bottom:7px}
    .dfb-onsite-intro{font-size:13px!important;line-height:1.65!important;color:#4b5663!important;margin:0 0 8px}
    .dfb-onsite-line{display:grid;grid-template-columns:38px minmax(0,1fr);align-items:start;
       column-gap:8px;padding:7px 0;border-top:1px solid #f0f1f2}
    .dfb-onsite-line:first-of-type{border-top:0}
    .dfb-onsite-mark{display:inline-flex;align-items:center;justify-content:center;margin-top:2px;
       width:36px;height:24px;border-radius:5px;background:#f4ece5;color:#a2511e!important;
       font-size:12px!important;font-weight:850!important;line-height:1!important}
    .dfb-onsite-text,.dfb-onsite-plain{display:block;color:#384251!important;
       font-size:13px!important;line-height:1.7!important;word-break:keep-all;overflow-wrap:anywhere}
    .dfb-ai-decisions{display:grid;grid-template-columns:1fr;gap:9px}
    .dfb-ai-decision{display:flex;align-items:flex-start;gap:13px;border:1px solid #e7e8e9;
      background:#fbfbfa;border-radius:10px;padding:12px 15px}
    .dfb-ai-decision-index{flex:none;display:inline-block;padding:5px 7px;border-radius:5px;
      background:#f1ebe4;color:#92501d!important;font-size:11px!important;font-weight:800!important;white-space:nowrap}
    .dfb-ai-decision p{margin:0!important;font-size:14px!important;line-height:1.7!important;color:#384251!important;
      word-break:keep-all;overflow-wrap:break-word}
    .dfb-ai-refresh{background:#fffdfa}
    .dfb-ai-refresh-intro{font-size:12px!important;line-height:1.7!important;color:#67717c!important;margin-bottom:13px!important}
    .dfb-ai-refresh-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
    .dfb-ai-refresh-item{border:1px solid #e8e4df;border-radius:9px;background:#fff;padding:14px 16px;min-width:0}
    .dfb-ai-refresh-name{font-size:14px!important;font-weight:850!important;color:#202630!important;margin-bottom:7px}
    .dfb-ai-refresh-baseline{font-size:12px!important;font-weight:750!important;line-height:1.55!important;color:#a45626!important;margin-bottom:7px;word-break:keep-all}
    .dfb-ai-refresh-item p{margin:0!important;font-size:13px!important;line-height:1.7!important;color:#475261!important;word-break:keep-all}
    .dfb-ai-limits{background:#f8f9fa}
    .dfb-ai-limits .dfb-ai-sec-head>span{color:#7a8795!important}
    .dfb-ai-muted{color:#858c94!important}
    .dfb-ai-legacy h4{font-size:15px!important;margin:13px 0 9px!important;color:#212a37!important}
    .dfb-ai-legacy-bullet{position:relative;padding:3px 0 5px 17px;font-size:14px!important;line-height:1.8!important;color:#384251!important}
    .dfb-ai-legacy-bullet::before{content:'•';position:absolute;left:0;color:#af602a}
    @media(max-width:1050px){.dfb-onsite-list{grid-template-columns:repeat(2,minmax(0,1fr))}}
    @media(max-width:720px){
      .dfb-ai-summary{padding:19px}.dfb-ai-section{padding:18px}
      .dfb-ai-summary-text{font-size:16px!important}
      .dfb-ai-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
      .dfb-ai-metric-value{font-size:18px!important}
      .dfb-ai-side-grid{grid-template-columns:1fr}
      .dfb-ai-refresh-list{grid-template-columns:1fr}
      .dfb-onsite-list{grid-template-columns:1fr}
      .dfb-onsite-item{padding:12px}
      .dfb-ai-side-grid>.dfb-ai-section+.dfb-ai-section{border-left:0;border-top:1px solid #e8ebef}
    }

    .dfb-close-tab{box-sizing:border-box;display:flex;justify-content:center;align-items:center;
       width:100%;min-height:45px;white-space:nowrap;background:#17181b!important;
       color:#fff!important;-webkit-text-fill-color:#fff!important;
       border:1px solid #17181b;border-radius:0;font-size:12px;font-weight:750;
       cursor:pointer;padding:8px 10px;font-family:inherit}
    .dfb-close-tab:hover{background:#34373b!important;border-color:#34373b!important}
    .dfb-close-fallback{color:#575e66!important;font-size:12px;line-height:1.5;margin-top:7px}
    [data-testid="stButton"] button,
    [data-testid="stDownloadButton"] button {
       background:#17181b!important;border:1px solid #17181b!important;
       color:#fff!important;-webkit-text-fill-color:#fff!important;
       border-radius:0!important;min-height:45px!important;
       font-size:12px!important;font-weight:750!important;
       width:100%!important;padding:8px 10px!important;
    }
    [data-testid="stButton"] button p,
    [data-testid="stDownloadButton"] button p,
    [data-testid="stButton"] button span,
    [data-testid="stDownloadButton"] button span{
       color:#fff!important;-webkit-text-fill-color:#fff!important;
       white-space:nowrap!important;
    }
    [data-testid="stButton"] button[kind="primary"],
    [data-testid="stButton"] button[data-testid="stBaseButton-primary"]{
       background:#B52E43!important;border-color:#B52E43!important;
    }
    [data-testid="stButton"] button:hover,
    [data-testid="stDownloadButton"] button:hover{
       background:#34373b!important;border-color:#34373b!important;
    }
    [data-testid="stButton"] button[kind="primary"]:hover,
    [data-testid="stButton"] button[data-testid="stBaseButton-primary"]:hover{background:#96283A!important;border-color:#96283A!important}
    .dfb-back-link{box-sizing:border-box;display:flex;justify-content:center;
       align-items:center;text-align:center;text-decoration:none!important;
       background:#17181b!important;color:#fff!important;-webkit-text-fill-color:#fff!important;
       border:1px solid #17181b;min-height:45px;width:100%;font-size:12px;
       font-weight:750;padding:8px 10px;white-space:nowrap}
    .dfb-back-link:hover{background:#34373b!important;color:#fff!important}
    @media print{
      [data-testid="stButton"],[data-testid="stDownloadButton"],.dfb-back-link{display:none!important}
      .dfb-report-paper{border:0!important;padding:0!important}
    }
    </style>""",unsafe_allow_html=True)
    # Compact information hierarchy: location > diagnosis > methodology > report body.
    safe_unit=escape(unit)
    safe_type=escape(str(d['diagnosis']['bottleneck']))
    safe_conf=escape(str(d['diagnosis']['confidence']))
    style='survival' if d['diagnosis']['bottleneck']=='생존 병목' else 'entry'
    simple_compare = '일치' if d['diagnosis'].get('rule_agree') else '추가 확인 필요'
    simple_note = '단순 폐업률 기준 판정과 같은 방향' if d['diagnosis'].get('rule_agree') else '단순 폐업률 기준과 달라 현장 확인 필요'
    accuracy_note = f"과거 같은 구간 적중률 {int(round(float(d['diagnosis']['past_accuracy'])*100))}%"
    status_note = '들어오는 힘보다 버티는 힘이 약함' if d['diagnosis']['bottleneck']=='생존 병목' else '기존 점포 생존에 비해 신규 진입이 적음'
    # There is no mode switch: this route always represents a real AI result.
    generated=st.session_state['dfb_generated'][unit]
    report_kind='AI 생성'
    st.markdown(
        '<div class="dfb-report-rule"></div>'
        '<div class="dfb-report-top"><div><span class="dfb-report-kicker">DAEGU FOOD BIZ · 동별 진단 리포트</span>'
        f'<div class="dfb-report-title">{safe_unit}</div></div>'
        f'<span class="dfb-report-status-badge">{report_kind} · 검토 필요</span></div>'
        '<div class="dfb-report-brief"><strong>분석 기준</strong> 2025년 말'
        '<span class="sep">|</span><strong>비교 대상</strong> 대구 정체 동 65곳'
        '<span class="sep">|</span><strong>해석 기준</strong> 상대적 병목 진단 · 개별 점포 성공 확률 아님</div>'
        '<div class="dfb-summary-grid">'
        f'<div class="dfb-summary-card {style}"><div class="dfb-summary-label">진단</div><div class="dfb-summary-value">{safe_type}</div><div class="dfb-summary-note">{status_note}</div></div>'
        f'<div class="dfb-summary-card"><div class="dfb-summary-label">모델 확신도</div><div class="dfb-summary-value">{safe_conf}</div><div class="dfb-summary-note">{accuracy_note}</div></div>'
        f'<div class="dfb-summary-card"><div class="dfb-summary-label">단순 지표와 비교</div><div class="dfb-summary-value">{simple_compare}</div><div class="dfb-summary-note">{simple_note}</div></div>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="dfb-report-section-title">Gemini AI 진단 보고서</div>',unsafe_allow_html=True)
    st.markdown(_ai_report_html(generated,d),unsafe_allow_html=True)

    # Keep the independent, non-LLM safety notice for entry bottlenecks.
    if d['diagnosis']['bottleneck']=='진입 병목':
        st.warning('**필수 현장 조사** — '+_field_survey('진입 병목'))

    st.markdown('---')
    # PDF 다운로드 is the report page's sole action button.
    try:
        # Use the very same structured AI report data as the web cards.
        # The older plain-text PDF exporter is kept for backward compatibility
        # but is no longer used by this AI report download button.
        pdf_data=_visual_report_pdf(unit=unit,generated=generated,d=d)
        st.download_button('PDF 다운로드', data=pdf_data,
            file_name=f'daegu_food_biz_{unit.replace(" ", "_")}_report.pdf',
            mime='application/pdf', use_container_width=True,
            key=f'pdf_{unit}_ai')
    except Exception:
        st.error('PDF 생성에 실패했습니다. 설치된 PDF 라이브러리와 한글 글꼴을 확인해 주세요.')

# Handle native report page in a new tab. This keeps the existing map mounted.
requested_unit=st.query_params.get('report_unit')
if requested_unit:
    show_report_page(str(requested_unit))
    st.stop()

try:
    html=html_from_sources(file_signature())
except Exception as exc:
    st.error('전달 데이터 또는 화면을 불러오지 못했습니다.')
    st.code(f'{type(exc).__name__}: {exc}')
    st.stop()

# Streamlit>=1.67 auto-sizes the iframe to its HTML content.
# Browser-side map clicks update panels without rerunning/remounting the map.
# Use the actual Cloud URL; the link opens a native server-side report page.
parts=urlsplit(st.context.url)
report_base=urlunsplit((parts.scheme,parts.netloc,parts.path,'',''))
html=html.replace('const REPORT_BASE="";', 'const REPORT_BASE='+json.dumps(report_base,ensure_ascii=False).replace('<','\u003c')+';',1)
# Initial map state is restored only for the native report back-link.
requested_map_unit=st.query_params.get('map_unit')
if requested_map_unit:
    officer_df=pd.read_csv(ROOT/'data/officer_dongs.csv',usecols=['unit','gu'])
    match=officer_df.loc[officer_df['unit'].eq(requested_map_unit)]
    if not match.empty:
        requested_gu=st.query_params.get('map_gu','대구 전체')
        valid_gus=set(officer_df['gu'].dropna())
        if requested_gu!='대구 전체' and requested_gu not in valid_gus:
            requested_gu='대구 전체'
        if requested_gu!='대구 전체' and requested_gu!=match.iloc[0]['gu']:
            requested_gu='대구 전체'
        requested_layer=st.query_params.get('map_layer','diagnosis')
        if requested_layer not in ('diagnosis','status'):
            requested_layer='diagnosis'
        values=[json.dumps(x,ensure_ascii=False).replace('<','\\u003c') for x in (requested_map_unit,requested_gu,requested_layer)]
        init=('stats.page="officer";stats.unit='+values[0]+';stats.gu='+values[1]
              +';stats.layer='+values[2]+';stats.firstHome=false;')
        html=html.replace('function pageGo(p){',init+'\nfunction pageGo(p){',1)

st.iframe(html,width='stretch',height='content',alt='대구 외식 상권 내비게이터: 동별 병목 진단 및 창업자 분석')
