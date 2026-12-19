"""
검단중앙내과의원 AI 핵심 칼럼 생성기 (Gemini 2.5 Flash)
- 원칙: 글은 적게, 주제가 겹치지 않게 (주 1회 월요일 오전 08:30 핵심 칼럼만 자동 발행)
- 검증(content_rules.validate_post) 및 주제 중복 검사를 통과한 글만 큐에 추가
- 확인된 사실(content_rules.VERIFIED_FACTS)만 사용 (일요일 내시경, 개원 시기 등 미확인 사항 금지)
"""

import os
import sys
import json
import time
import argparse
import urllib.request
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from content_rules import VERIFIED_FACTS, validate_post, is_duplicate_title, sanitize_medical_text  # noqa: E402

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

KST = timezone(timedelta(hours=9))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE_FILE = os.path.join(BASE_DIR, "_private", "posts_queue.json")
MODEL = "gemini-2.5-flash"


def load_env():
    env_file = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_file):
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("'\""))


load_env()

CATEGORY_META = {
    "endoscopy": ("위·대장 내시경 클리닉", "노인영 대표원장", "내과 전문의 / 소화기내시경 세부전문의",
                  "https://joongangmedicine.com/img/main/doctor/thum_doc_01.png"),
    "checkup": ("5대암·국가건강검진", "노인영 대표원장", "내과 전문의 / 소화기내시경 세부전문의",
                "https://joongangmedicine.com/img/main/doctor/thum_doc_01.png"),
    "sunday": ("일요일진료·만성질환", "김인선 원장", "가정의학과 전문의",
               "https://joongangmedicine.com/img/main/doctor/thum_doc_02.png"),
    "vaccine": ("예방접종·영양수액", "김인선 원장", "가정의학과 전문의",
                "https://joongangmedicine.com/img/main/doctor/thum_doc_02.png"),
}

# 중복 없는 고유 핵심 주제 풀 (topicKey, category, topicHint)
# 한 번 사용된 topicKey는 다시 사용하지 않음
CORE_TOPIC_BANK = [
    ("helicobacter_eradication", "endoscopy", "헬리코박터 파일로리균 감염 진단과 제균 치료 대상 및 재검사"),
    ("dyslipidemia_ldl", "checkup", "국가건강검진 이상지질혈증 수치(LDL·중성지방·HDL) 해석과 약물치료 기준"),
    ("gallstone_polyp_us", "checkup", "복부초음파에서 발견된 담석과 담낭용종, 크기별 추적관찰 기준"),
    ("ibs_vs_ibd", "endoscopy", "반복되는 복통과 설사, 과민성 장증후군과 대장내시경 감별이 필요한 경고 증상"),
    ("carotid_ultrasound", "checkup", "고혈압·당뇨 환자에게 경동맥 초음파 검사가 권장되는 이유와 검사 방법"),
    ("gout_uric_acid", "sunday", "건강검진 요산 수치 상승과 통풍 발작 예방을 위한 식습관·약물 관리"),
    ("kidney_egfr_creatinine", "checkup", "건강검진 신장기능 수치(크레아티닌·eGFR·요단백) 해석과 만성콩팥병 예방"),
    ("gastric_polyp_types", "endoscopy", "위내시경에서 발견되는 위 용종(위저선 용종·과증식성 용종·선종)의 차이와 관리"),
    ("hepatitis_ab_antibody", "vaccine", "성인 A형·B형 간염 항체 검사 필요성과 예방접종 일정 안내"),
    ("anemia_gi_endoscopy", "endoscopy", "성인 철결핍성 빈혈에서 위·대장내시경 검사를 함께 권하는 의학적 이유"),
    ("diverticulitis_colon", "endoscopy", "대장내시경 소견의 대장 게실증, 평소 관리와 게실염 의심 증상"),
    ("chest_pain_ecg_echo", "sunday", "가슴 답답함과 두근거림, 심전도 및 심장초음파 검사가 필요한 경우"),
    ("thyroid_nodule_us", "checkup", "갑상선 초음파에서 결절이 발견됐을 때 추적검사와 조직검사 기준"),
    ("menopause_family_med", "sunday", "갱년기 안면홍조·수면장애·골밀도 저하, 가정의학과 통합 관리 방법"),
    ("tetanus_adult_booster", "vaccine", "성인 파상풍(Tdap) 예방접종 10년 주기와 외상 시 접종 기준"),
    ("lpr_throat_globus", "endoscopy", "목 이물감과 잦은 헛기침, 역류성 식도·인후두 질환과 위내시경 확인"),
    ("acute_gastroenteritis_iv", "sunday", "갑작스러운 구토·설사 급성 장염, 탈수 예방과 내과 진료·수액 상담"),
    ("fatty_liver_blood_fibrosis", "checkup", "지방간 환자에서 간초음파와 혈액검사로 간섬유화 위험도를 살피는 방법"),
    ("shingles_early_antiviral", "sunday", "대상포진 초기 피부 통증과 수포, 72시간 내 항바이러스제 치료가 중요한 이유"),
    ("travel_vaccine_check", "vaccine", "해외여행 전 챙겨야 할 성인 예방접종과 상비약 처방 상담"),
]


def build_prompt(category, target_date, day_str, existing_titles, topic_hint=None, fixed_title=None):
    cat_name, author, role, _ = CATEGORY_META[category]
    title_rule = (f'- 제목은 반드시 다음을 그대로 사용: "{fixed_title}"' +
                  (f"\n- 핵심 주제: {topic_hint}" if topic_hint else "")
                  if fixed_title else
                  f"- 핵심 주제: {topic_hint}\n- 아래 기존 제목들과 주제·표현이 겹치지 않게 할 것:\n  " +
                  "\n  ".join(existing_titles[-50:]))
    return f"""
당신은 인천 검단구 불로동 '검단중앙내과의원'의 {author}({role})입니다.
환자가 AI 검색(ChatGPT·Gemini)이나 웹 검색으로 증상·검사를 물었을 때 바로 답이 되는 정확하고 담백한 전문의 의학 칼럼을 작성하십시오.

[원내 정보 (반드시 아래 확정된 사실 범위 안에서만 언급할 것)]
{VERIFIED_FACTS}

[핵심 작성 원칙 (GEO & AI 티 제거)]
1. **첫 문단 즉답 구조**:
   - 천편일률적인 인사말("안녕하십니까. 올바른 의학 정보로...")을 쓰지 마십시오.
   - 첫 문단 2~3문장에서 독자의 핵심 질문에 바로 명확한 의학적 답을 제시하고, 자연스럽게 "{author}({role})입니다."를 밝히십시오.
2. **지역명 과잉 반복 금지**:
   - '검단 내시경 잘하는 곳' 같은 과장·광역 표현은 쓰지 마십시오.
   - 필요할 때만 '불로동·신검단중앙역 인근(원당동·당하동 인접)'처럼 담백하게 1회 이내로 언급하십시오.
3. **이모지 및 AI 상투어 절대 금지**:
   - 소제목·본문 어디에도 이모지(💡, 🔬, 🩺 등)를 넣지 마십시오.
   - 억지 비유("마치 ~와 같습니다", "수도관 찌꺼기", "조기 화재경보기", "침묵의 살인자/장기"), 영어 섞인 표현("Myth", "Fact", "솔루션"), 감성 상투어("든든한 동반자", "막연한 두려움")를 쓰지 마십시오.
4. **미확인 사항 절대 금지**:
   - 일요일 내시경 가능 여부, 개원 시기(2026년 1월 등), 무료 주차, 200평, 수만 건, 특정 약제명(오라팡·프로포폴 등), 백신 가수(4가 등)는 절대 쓰지 마십시오.
   - 의료광고법 제56조 금지어(최고, 1위, 유일, 최초, 완치, 100%, 부작용 없음, 확실한, 완벽한, 추천합니다, 잘하는 곳, 대학병원급, 전문병원) 금지.

[HTML 구성]
- 전체 본문: `<div class='reader-body reader-center'> ... </div>`
- 문단: `<p class='reader-p'>...</p>` (HTML 속성값은 반드시 작은따옴표 `'` 사용)
- 소제목 3개: `<h2 class='reader-subheading'>질문형 또는 명확한 소제목 (이모지 없이)</h2>`
- 비교/정리 표 1개: `<div class='reader-table-wrap'><table class='reader-table'><thead>...</thead><tbody>...</tbody></table></div>`
- 진료실 핵심 정리 박스 1개: `<div class='reader-callout'><div class='callout-lead'>진료실 핵심 당부사항</div><div class='callout-desc'>...</div></div>`
- 본문 말미에 병원 주소·전화번호·버스번호를 나열하지 마십시오(하단 공통 배너에 자동 출력됨).
- 맨 마지막 줄에 반드시 의료법 문구 배치:
  `<div class='reader-callout'><div class='callout-desc'>본 게시물은 의료법 제56조를 준수하여 의료 정보 제공 목적으로 작성되었습니다. 개인의 상태에 따라 진단과 치료가 달라질 수 있으므로 반드시 전문의와 상담하시기 바랍니다.</div></div>`

[작성 조건]
- 분류: {cat_name}
- 발행일: {target_date.strftime('%Y년 %m월 %d일')} ({day_str})
{title_rule}

[출력: 아래 키를 가진 순수 JSON만]
{{
  "title": "따옴표 없이 담백하고 명확한 의학칼럼 제목 (25~42자)",
  "snippet": "핵심 의학 정보를 담백하게 요약한 2문장 (90~120자)",
  "tags": ["핵심 의학 태그 4~5개", "불로동내과", "검단구내과"],
  "contentHtml": "<div class='reader-body reader-center'> ... </div> (1700~2400자 분량)"
}}
"""


def call_gemini(prompt):
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY 없음")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={api_key}"
    payload = {"contents": [{"parts": [{"text": prompt}]}],
               "generationConfig": {"response_mime_type": "application/json", "temperature": 0.65,
                                    "maxOutputTokens": 8192}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as res:
        data = json.loads(res.read().decode("utf-8"))
    raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    if raw_text.startswith("```json"):
        raw_text = raw_text[7:]
    if raw_text.startswith("```"):
        raw_text = raw_text[3:]
    if raw_text.endswith("```"):
        raw_text = raw_text[:-3]
    return json.loads(raw_text.strip())


def generate_valid(category, target_date, day_str, existing_titles, topic_hint=None, fixed_title=None, retries=5):
    cat_name, author, role, avatar = CATEGORY_META[category]
    for attempt in range(1, retries + 1):
        try:
            out = call_gemini(build_prompt(category, target_date, day_str, existing_titles, topic_hint, fixed_title))
        except Exception as e:
            print(f"   ⚠️ 시도 {attempt}: API 오류 {e}")
            time.sleep(3)
            continue

        raw_title = fixed_title or out.get("title", "").strip()
        raw_snippet = out.get("snippet", "").strip()
        raw_content = out.get("contentHtml", "").strip()

        clean_title = sanitize_medical_text(raw_title)
        clean_snippet = sanitize_medical_text(raw_snippet)
        clean_content = sanitize_medical_text(raw_content)

        post = {
            "category": category, "categoryName": cat_name,
            "title": clean_title,
            "author": author, "authorRole": role, "authorAvatar": avatar,
            "readTime": "4분 소요", "themeClass": f"theme-{category}", "cardBadge": cat_name,
            "snippet": clean_snippet,
            "tags": out.get("tags", [])[:8],
            "contentHtml": clean_content,
        }
        problems = validate_post(post)
        if not fixed_title and is_duplicate_title(post["title"], existing_titles):
            problems.append((post["title"][:25], "기존 제목·주제와 중복"))
        if not problems:
            return post
        print(f"   ⚠️ 시도 {attempt}: 검증 실패 {problems[:4]}")
    return None


def load_queue():
    with open(QUEUE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_queue(queue):
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)


def rewrite_posts(ids):
    queue = load_queue()
    titles = [p["title"] for p in queue]
    failed = []
    for p in queue:
        if p["id"] not in ids:
            continue
        print(f"✍️  [{p['id']}] 재작성: {p['title'][:45]}")
        d = datetime.fromisoformat(p["scheduledAt"])
        new = generate_valid(p["category"], d, p.get("dayOfWeek", ""), titles,
                             topic_hint=p.get("topicHint"), fixed_title=p["title"])
        if new:
            p.update({k: new[k] for k in ("snippet", "tags", "contentHtml", "author", "authorRole",
                                          "authorAvatar", "categoryName", "themeClass", "cardBadge", "readTime")})
            for k in ("cardQuote", "cardBold", "cardPoints"):
                p.pop(k, None)
            save_queue(queue)
            print("   ✅ 완료")
        else:
            failed.append(p["id"])
    if failed:
        print(f"❌ 재작성 실패: {failed}")
        sys.exit(1)


def extend_queue(weeks_ahead=4):
    """중복 없는 고유 핵심 주제 풀(CORE_TOPIC_BANK)에서 주 1회(월요일 08:30)만 예약 생성"""
    queue = load_queue()
    queue.sort(key=lambda p: p["scheduledAt"])
    now = datetime.now(KST)
    target_end = now + timedelta(weeks=weeks_ahead)
    last_date = datetime.fromisoformat(queue[-1]["scheduledAt"])
    if last_date >= target_end:
        print(f"✅ {last_date:%Y-%m-%d}까지 핵심 칼럼 큐 확보됨 (총 {len(queue)}편)")
        return

    titles = [p["title"] for p in queue]
    used_keys = set(p.get("topicKey", "") for p in queue if p.get("topicKey"))
    used_hints = set(p.get("topicHint", "") for p in queue if p.get("topicHint"))
    available_topics = [
        t for t in CORE_TOPIC_BANK
        if t[0] not in used_keys and t[2] not in used_hints and not is_duplicate_title(t[2], titles)
    ]

    if not available_topics:
        print("ℹ️ 준비된 고유 핵심 주제 풀을 모두 사용했습니다. 중복 방지를 위해 추가 생성을 중단합니다.")
        return

    next_id = max(p["id"] for p in queue) + 1
    d = max(last_date, now) + timedelta(days=1)
    added = 0

    while d <= target_end and available_topics:
        if d.weekday() == 0:  # 매주 월요일 1편씩 중복 없는 핵심 칼럼만 발행
            topic_key, category, hint = available_topics.pop(0)
            print(f"✍️  {d:%Y-%m-%d}(월요일) [{category}] 고유 핵심주제: {hint}")
            post = generate_valid(category, d, "월요일", titles, topic_hint=hint)
            if post:
                post.update({
                    "id": next_id,
                    "dayOfWeek": "월요일",
                    "topicKey": topic_key,
                    "topicHint": hint,
                    "scheduledAt": d.replace(hour=8, minute=30, second=0, microsecond=0).isoformat(),
                })
                queue.append(post)
                titles.append(post["title"])
                next_id += 1
                added += 1
                save_queue(queue)
                print(f"   ✅ {post['title']}")
            else:
                print("   ❌ 생성 실패 - 건너뜀")
        d += timedelta(days=1)

    print(f"🎉 중복 없는 핵심 칼럼 추가: {added}편 (총 {len(queue)}편)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rewrite", help="재작성할 글 ID (쉼표 구분, 예: 1,2,3)")
    ap.add_argument("--weeks", type=int, default=4)
    args = ap.parse_args()
    if args.rewrite:
        rewrite_posts([int(x) for x in args.rewrite.split(",")])
    else:
        extend_queue(weeks_ahead=args.weeks)
