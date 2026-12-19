"""
검단중앙내과의원 자동 포스팅 & GEO 릴리즈 엔진 (Publish Engine)
- 주 3회(월, 수, 금 오전 08:30) 자동 발행 큐 처리
- 웹사이트용 데이터(data/published_posts.json) 동기화
- AI 검색엔진(ChatGPT·Perplexity·Gemini·Claude)용 정적 HTML 페이지(/posts/{id}.html) 자동 생성
- 메인 index.html 정적 링크 아카이브 자동 프리렌더링
- AI 크롤러용 llms.txt, llms-full.txt 및 sitemap.xml 자동 갱신
"""

import html
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

# Fix Windows cp949 console encoding
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

KST = timezone(timedelta(hours=9))
SITE_URL = "https://joongangmed.co.kr"
NAVER_MAP_URL = (
    "https://map.naver.com/p/search/%20%EA%B2%80%EB%8B%A8%EC%A4%91%EC%95%99%EB%82%B4%EA%B3%BC"
    "?c=15.00,0,0,0,dh&placePath=%2Finformation%3Ffrom%3Dmap%26fromPanelNum%3D1"
    "%26additionalHeight%3D76%26timestamp%3D202609260654%26locale%3Dko%26svcName%3Dmap_pcv5"
    "%26searchText%3D%20%EA%B2%80%EB%8B%A8%EC%A4%91%EC%95%99%EB%82%B4%EA%B3%BC"
)


def run_publish_engine(force_now=None):
    now = force_now if force_now else datetime.now(KST)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    queue_file = os.path.join(base_dir, "_private", "posts_queue.json")
    legacy_queue_file = os.path.join(base_dir, "data", "posts_queue.json")
    published_file = os.path.join(base_dir, "data", "published_posts.json")

    # Remove legacy queue file from data/ if exists to prevent public exposure
    if os.path.exists(legacy_queue_file):
        try:
            os.remove(legacy_queue_file)
            print("[Security] 공개 data/posts_queue.json 파일 삭제 완료 (비공개 _private 로 격리)")
        except Exception as e:
            print(f"[Warn] 레거시 큐 파일 삭제 실패: {e}")

    if not os.path.exists(queue_file):
        print(f"[Error] 비공개 큐 파일이 존재하지 않습니다: {queue_file}")
        return

    with open(queue_file, "r", encoding="utf-8") as f:
        queue = json.load(f)

    sys.path.insert(0, os.path.join(base_dir, "scripts"))
    try:
        from content_rules import validate_post
    except ImportError:
        validate_post = None

    published = []
    scheduled = []

    for item in queue:
        sched_time = datetime.fromisoformat(item["scheduledAt"])
        if sched_time <= now:
            if validate_post:
                problems = validate_post(item, require_body=False)
                if problems:
                    print(f"⚠️ [발행 경고] 게시글 ID {item.get('id')} 에 검증 문제 발견: {problems}")
            item_copy = dict(item)
            item_copy["status"] = "published"
            item_copy["publishedDateStr"] = sched_time.strftime("%Y. %m. %d.")
            published.append(item_copy)
        else:
            scheduled.append(item)

    # Sort published by scheduledAt descending (newest first)
    published.sort(key=lambda x: x["scheduledAt"], reverse=True)

    with open(published_file, "w", encoding="utf-8") as f:
        json.dump(published, f, ensure_ascii=False, indent=2)

    print("=" * 60)
    print(f"🏥 검단중앙내과 주 3회 자동 포스팅 엔진 실행 ({now.strftime('%Y-%m-%d %H:%M:%S KST')})")
    print("=" * 60)
    print(f"✅ 현재 발행 완료된 칼럼: {len(published)}편")
    print(f"⏳ 예약 큐 대기 중인 칼럼: {len(scheduled)}편")

    if scheduled:
        next_post = scheduled[0]
        print("\n📢 다음 자동 발행 예정 칼럼:")
        print(f"   - 일시: {next_post['scheduledAt']} ({next_post.get('dayOfWeek', '')})")
        print(f"   - 분류: [{next_post['categoryName']}]")
        print(f"   - 제목: {next_post['title']}")
        print(f"   - 담당: {next_post['author']} ({next_post['authorRole']})")

    # Generate GEO static HTML pages, pre-render index.html, and sync llms.txt / llms-full.txt / sitemap.xml
    generate_static_post_pages(base_dir, published)
    update_index_static_archive(base_dir, published)
    update_geo_files(base_dir, published)
    update_sitemap(base_dir, published, now)
    print("=" * 60)


def esc(val):
    return html.escape(str(val or ""), quote=True)


def render_static_post_html(post, related_posts):
    post_id = post["id"]
    title = post["title"]
    snippet = post["snippet"]
    category_name = post["categoryName"]
    author = post["author"]
    author_role = post["authorRole"]
    author_avatar = post["authorAvatar"]
    date_str = post["publishedDateStr"]
    day_of_week = post.get("dayOfWeek", "")
    iso_date = post["scheduledAt"]
    tags = post.get("tags", [])
    content_html = post["contentHtml"]
    canonical_url = f"{SITE_URL}/posts/{post_id}"

    doctor_id = "https://joongangmedicine.com/#doctor-no" if "노인영" in author else "https://joongangmedicine.com/#doctor-kim"
    doctor_specialty = (
        ["Gastroenterology", "InternalMedicine"]
        if "노인영" in author
        else ["FamilyMedicine"]
    )
    doctor_desc = (
        "내과 전문의, 소화기내시경 세부전문의, 한림대학교 성심병원 소화기내과 외래교수·전임의"
        if "노인영" in author
        else "가정의학과 전문의, 삼성서울병원 전공의, 가톨릭중앙의료원 서울성모병원 수련의"
    )

    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["MedicalWebPage", "BlogPosting"],
                "@id": f"{canonical_url}#article",
                "mainEntityOfPage": {"@type": "WebPage", "@id": canonical_url},
                "headline": title,
                "description": snippet,
                "datePublished": iso_date,
                "dateModified": iso_date,
                "inLanguage": "ko-KR",
                "articleSection": category_name,
                "keywords": ", ".join(tags),
                "image": "https://joongangmedicine.com/img/main/clinic/clinic_slide06.jpg",
                "author": {
                    "@type": "Physician",
                    "@id": doctor_id,
                    "name": author,
                    "jobTitle": author_role,
                    "medicalSpecialty": doctor_specialty,
                    "description": doctor_desc,
                    "worksFor": {"@id": "https://joongangmedicine.com/#clinic"},
                },
                "publisher": {
                    "@type": "MedicalClinic",
                    "@id": "https://joongangmedicine.com/#clinic",
                    "name": "검단중앙내과의원",
                    "url": "https://joongangmedicine.com",
                    "telephone": "+82-32-564-7788",
                    "address": {
                        "@type": "PostalAddress",
                        "streetAddress": "고산후로 285 현해타워2 2층, 3층",
                        "addressLocality": "인천광역시 검단구",
                        "addressRegion": "불로동",
                        "postalCode": "23438",
                        "addressCountry": "KR",
                    },
                },
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "검단중앙내과의원 건강블로그", "item": f"{SITE_URL}/"},
                    {"@type": "ListItem", "position": 2, "name": category_name, "item": f"{SITE_URL}/#featured"},
                    {"@type": "ListItem", "position": 3, "name": title, "item": canonical_url},
                ],
            },
        ],
    }

    json_ld_str = json.dumps(json_ld, ensure_ascii=False, indent=2)
    tags_html = " ".join(f'<span class="reader-tag">#{esc(t)}</span>' for t in tags)
    og_tags_meta = "\n".join(
        f'  <meta property="article:tag" content="{esc(t)}">' for t in tags[:6]
    )

    related_html_items = []
    for rp in related_posts:
        related_html_items.append(
            f'          <a class="related-post-item" href="/posts/{rp["id"]}">\n'
            f'            <span class="related-post-cat">{esc(rp["categoryName"])}</span>\n'
            f'            <span class="related-post-title">{esc(rp["title"])}</span>\n'
            f'            <span class="related-post-meta">{esc(rp["author"])} · {esc(rp["publishedDateStr"])}</span>\n'
            f'          </a>'
        )
    related_section = ""
    if related_html_items:
        related_section = (
            '      <section class="related-posts-box">\n'
            '        <h2 class="related-posts-heading">함께 읽어보시면 좋은 전문의 칼럼</h2>\n'
            '        <div class="related-posts-list">\n'
            + "\n".join(related_html_items)
            + '\n        </div>\n'
            '      </section>'
        )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)} | 검단중앙내과의원 건강블로그</title>
  <meta name="description" content="{esc(snippet)}">
  <link rel="canonical" href="{canonical_url}">
  <link rel="icon" href="https://joongangmedicine.com/img/favicon.png" type="image/png">

  <!-- Open Graph / Social Share Metadata -->
  <meta property="og:type" content="article">
  <meta property="og:locale" content="ko_KR">
  <meta property="og:site_name" content="검단중앙내과의원 건강블로그">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(snippet)}">
  <meta property="og:url" content="{canonical_url}">
  <meta property="og:image" content="https://joongangmedicine.com/img/main/clinic/clinic_slide06.jpg">
  <meta property="article:published_time" content="{esc(iso_date)}">
  <meta property="article:section" content="{esc(category_name)}">
{og_tags_meta}
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(snippet)}">
  <meta name="twitter:image" content="https://joongangmedicine.com/img/main/clinic/clinic_slide06.jpg">

  <!-- LLM & AI Engine Standard Discovery (GEO) -->
  <link rel="llms-txt" type="text/markdown" href="/llms.txt" title="AI Search Standard">
  <link rel="llms-full-txt" type="text/markdown" href="/llms-full.txt" title="Full AI Knowledge Base">

  <!-- Schema.org JSON-LD Structured Data for Medical GEO -->
  <script type="application/ld+json">
{json_ld_str}
  </script>

  <!-- Pretendard, MaruBuri (Editorial Serif) & FontAwesome -->
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css">
  <link rel="stylesheet" href="https://hangeul.pstatic.net/hangeul_static/css/maru-buri.css">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
  <link rel="stylesheet" href="/css/style.css">
</head>
<body>

  <!-- Top Announcement Bar -->
  <aside class="top-announcement">
    <div class="site-container announcement-inner">
      <div class="announcement-text">
        <span class="badge-accent">일요일 정상 진료</span>
        <strong>매주 일요일 오전 08:30 ~ 13:00 진료합니다</strong>
        <span class="sub-text">· 수·토·일 점심시간 없이 연속 진료</span>
      </div>
      <div class="announcement-links">
        <a href="tel:0325647788" class="announcement-tel">진료문의 032. 564. 7788</a>
        <a href="{NAVER_MAP_URL}" target="_blank" class="announcement-map">오시는 길 &rarr;</a>
      </div>
    </div>
  </aside>

  <!-- Site Navigation Header -->
  <header class="site-header">
    <div class="site-container header-inner">
      <a href="/" class="brand-logo">
        <img src="https://joongangmedicine.com/img/favicon.png" alt="검단중앙내과 심볼" class="brand-symbol">
        <div class="brand-text">
          <span class="brand-title">검단중앙내과의원</span>
          <span class="brand-subtitle">전문의 진료실 건강 아카이브</span>
        </div>
      </a>

      <nav class="main-nav">
        <a href="/sunday" class="nav-link">일요일 진료</a>
        <a href="/endoscopy" class="nav-link">위·대장내시경</a>
        <a href="/checkup" class="nav-link">국가건강검진</a>
        <a href="/doctors" class="nav-link">의료진 소개</a>
        <a href="/#featured" class="nav-link active">건강칼럼</a>
      </nav>

      <div class="header-actions">
        <a href="https://joongangmedicine.com" target="_blank" class="btn-primary-ghost">본원 홈페이지</a>
        <a href="tel:0325647788" class="btn-primary-solid">032-564-7788</a>
      </div>
    </div>
  </header>

  <!-- Main Article Area -->
  <main class="site-main site-container">
    <div class="reader-nav-bar">
      <a href="/#featured" class="btn-back-list">&larr; 전체 칼럼 목록으로 돌아가기</a>
      <div class="reader-breadcrumb">
        <a href="/">홈</a> &gt; <a href="/#featured">건강칼럼</a> &gt; <strong>{esc(category_name)}</strong>
      </div>
    </div>

    <article class="article-reader-container">
      <header class="reader-header">
        <span class="reader-cat">{esc(category_name)}</span>
        <h1 class="reader-title">{esc(title)}</h1>
        <div class="reader-meta-row">
          <div class="meta-author-group">
            <img src="{esc(author_avatar)}" alt="{esc(author)}" class="meta-avatar">
            <div>
              <div class="meta-doc-name">{esc(author)}</div>
              <div class="meta-doc-title">{esc(author_role)}</div>
            </div>
          </div>
          <div class="meta-date-group">
            <time datetime="{esc(iso_date)}">{esc(date_str)} ({esc(day_of_week)})</time> · <span>검단중앙내과의원 건강칼럼</span>
          </div>
        </div>
      </header>

      <div class="reader-main-content">
        {content_html}
      </div>

      <div class="reader-author-bio">
        <img src="{esc(author_avatar)}" alt="{esc(author)}" class="bio-avatar">
        <div class="bio-content">
          <h4>{esc(author)} ({esc(author_role)})</h4>
          <p>
            불필요한 과잉 진료 없이 꼭 필요한 검사만을 꼼꼼히 시행하며,
            환자분께서 진단 결과를 충분히 이해하고 안심하실 수 있도록 차근차근 설명해 드립니다.
          </p>
        </div>
      </div>

      <div class="reader-clinic-cta">
        <div class="cta-header">
          <img src="https://joongangmedicine.com/img/favicon.png" alt="검단중앙내과 심볼" class="cta-logo">
          <h4>검단중앙내과의원 진료 및 오시는 길 안내</h4>
        </div>
        <div class="cta-grid">
          <div class="cta-col">
            <h5>진료시간 안내</h5>
            <ul>
              <li><strong>월 · 화 · 목 · 금</strong> : 08:30 ~ 19:00 (점심시간 13:00~14:00)</li>
              <li><strong>수 · 토 · 일요일</strong> : 08:30 ~ 13:00 (점심시간 없이 연속 진료)</li>
              <li><strong>일요일 진료</strong> : 매주 일요일 오전 08:30 ~ 13:00 정상 진료</li>
              <li>※ 공휴일은 휴진입니다.</li>
            </ul>
          </div>
          <div class="cta-col">
            <h5>위치 및 주차 안내</h5>
            <ul>
              <li><strong>주소</strong> : 인천광역시 검단구 고산후로 285, 현해타워2 2층, 3층 (불로동)</li>
              <li><strong>버스</strong> : 신검단중학교 정류장 바로 뒤 (1, 76, 77, 991번)</li>
              <li><strong>지하철</strong> : 인천 1호선 신검단중앙역 도보 11분</li>
              <li><strong>주차</strong> : 건물 내 지하주차장 완비</li>
              <li><strong>문의</strong> : <strong>032-564-7788</strong></li>
            </ul>
          </div>
        </div>
        <div class="cta-actions-row">
          <a href="{NAVER_MAP_URL}" target="_blank" class="btn-cta-map">네이버 지도 길찾기</a>
          <a href="tel:0325647788" class="btn-cta-call">전화 문의 (032-564-7788)</a>
        </div>
      </div>

      <div class="reader-tags-box">
        {tags_html}
      </div>

{related_section}
    </article>
  </main>

  <!-- Sticky Bottom Consultation Bar -->
  <div class="sticky-bottom-bar">
    <div class="site-container sticky-inner">
      <div class="sticky-text">
        <span class="badge-sunday">일요일 진료</span>
        <span>바쁜 일상 속 진료가 필요할 땐, <strong>일요일에도 아침 8시 반부터 문을 여는 검단중앙내과</strong>를 찾으세요.</span>
      </div>
      <div class="sticky-buttons">
        <a href="tel:0325647788" class="btn-sticky-call">
          <i class="fa-solid fa-phone"></i> <span>032.564.7788</span>
        </a>
        <a href="https://joongangmedicine.com" target="_blank" class="btn-sticky-web">
          <i class="fa-solid fa-arrow-up-right-from-square"></i> 병원 웹사이트
        </a>
      </div>
    </div>
  </div>

  <!-- Site Footer -->
  <footer class="site-footer">
    <div class="site-container footer-inner">
      <div class="footer-top">
        <div class="footer-brand">
          <h3>검단중앙내과의원 건강블로그</h3>
          <p>보건복지부 지정 국가건강검진 기관 | 소화기내시경 세부전문의 &amp; 가정의학과 전문의 2인 진료</p>
        </div>
        <div class="footer-contact">
          <span class="ft-tel-lbl">상담 및 예약 전화</span>
          <span class="ft-tel-val">032. 564. 7788</span>
        </div>
      </div>
      <hr class="footer-divider">
      <div class="footer-bottom">
        <p class="footer-info">
          인천광역시 검단구 고산후로 285, 2,3층 (불로동, 현해타워2 208~210, 303~310호) | 대표자: 노인영 | 사업자등록번호: 348-49-00973<br>
          본 웹사이트의 건강칼럼 및 의학 콘텐츠는 지역 주민의 올바른 건강 정보 이해를 돕기 위해 검단중앙내과의원에서 제작·제공합니다.<br>
          Copyright &copy; 2026 검단중앙내과의원 (Geomdan Joongang Internal Medicine Clinic). All Rights Reserved.
        </p>
      </div>
    </div>
  </footer>

</body>
</html>
"""


def generate_static_post_pages(base_dir, published):
    posts_dir = os.path.join(base_dir, "posts")
    os.makedirs(posts_dir, exist_ok=True)

    valid_filenames = set()
    for p in published:
        same_cat = [x for x in published if x["id"] != p["id"] and x["category"] == p["category"]]
        other_cat = [x for x in published if x["id"] != p["id"] and x["category"] != p["category"]]
        related = (same_cat[:2] + other_cat)[:3]

        filename = f"{p['id']}.html"
        valid_filenames.add(filename)
        filepath = os.path.join(posts_dir, filename)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(render_static_post_html(p, related))

    # Remove any stale/unpublished HTML files in posts/
    for existing in os.listdir(posts_dir):
        if existing.endswith(".html") and existing not in valid_filenames:
            os.remove(os.path.join(posts_dir, existing))

    print(f"🌐 GEO 정적 칼럼 페이지 생성 완료: /posts/1.html ~ ({len(published)}편)")


def update_index_static_archive(base_dir, published):
    index_file = os.path.join(base_dir, "index.html")
    if not os.path.exists(index_file):
        return

    with open(index_file, "r", encoding="utf-8") as f:
        content = f.read()

    if "<!-- STATIC_POSTS_START -->" not in content or "<!-- STATIC_POSTS_END -->" not in content:
        return

    cards_html = []
    for p in published:
        num_str = str(p["id"]).zfill(2)
        cards_html.append(
            f'          <a class="article-card" href="/posts/{p["id"]}">\n'
            f'            <div class="card-img-wrap">\n'
            f'              <div class="text-thumbnail-card {esc(p["themeClass"])}">\n'
            f'                <div class="card-inner title-only-card">\n'
            f'                  <div class="tt-top-row">\n'
            f'                    <span class="tt-cat-label">{esc(p["categoryName"])}</span>\n'
            f'                    <span class="tt-issue-num">{num_str}</span>\n'
            f'                  </div>\n'
            f'                  <h5 class="tt-clean-title">{esc(p["title"])}</h5>\n'
            f'                </div>\n'
            f'              </div>\n'
            f'            </div>\n'
            f'            <div class="card-body">\n'
            f'              <p class="card-snippet">{esc(p["snippet"])}</p>\n'
            f'              <div class="card-footer">\n'
            f'                <div class="card-author-wrap">\n'
            f'                  <img src="{esc(p["authorAvatar"])}" alt="{esc(p["author"])}" class="card-mini-avatar">\n'
            f'                  <span class="card-author">{esc(p["author"])}</span>\n'
            f'                </div>\n'
            f'                <span class="card-time">{esc(p["publishedDateStr"])}</span>\n'
            f'              </div>\n'
            f'            </div>\n'
            f'          </a>'
        )

    replacement = "<!-- STATIC_POSTS_START -->\n" + "\n".join(cards_html) + "\n<!-- STATIC_POSTS_END -->"
    content = re.sub(
        r"<!-- STATIC_POSTS_START -->.*?<!-- STATIC_POSTS_END -->",
        lambda _: replacement,
        content,
        flags=re.S,
    )
    content = re.sub(
        r'(<span id="totalArticleCount">)\d+(</span>)',
        rf'\g<1>{len(published)}\g<2>',
        content,
    )

    with open(index_file, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"🏠 index.html 정적 칼럼 링크 프리렌더링 완료 ({len(published)}편)")


def update_geo_files(base_dir, published):
    llms_file = os.path.join(base_dir, "llms.txt")
    llms_full_file = os.path.join(base_dir, "llms-full.txt")

    if os.path.exists(llms_file):
        with open(llms_file, "r", encoding="utf-8") as f:
            content = f.read()

        articles_md = "## 최신 발행 건강칼럼 목록 (주 3회 정기 업데이트)\n"
        for p in published[:10]:
            url = f"{SITE_URL}/posts/{p['id']}"
            articles_md += f"- [{p['categoryName']}] [{p['title']}]({url}) ({p['publishedDateStr']}, {p['author']})\n"
            articles_md += f"  - 요약: {p['snippet']}\n"

        if "## 최신 발행 건강칼럼 목록" in content:
            content = content.split("## 최신 발행 건강칼럼 목록")[0].rstrip() + "\n\n" + articles_md
        else:
            content = content.rstrip() + "\n\n" + articles_md

        with open(llms_file, "w", encoding="utf-8") as f:
            f.write(content)
        print("📄 llms.txt 자동 갱신 완료 (최신 10편 직링크 포함)")

    if os.path.exists(llms_full_file):
        with open(llms_full_file, "r", encoding="utf-8") as f:
            full_content = f.read()

        archive_header = "## 6. 발행 완료 전문의 건강칼럼 전체 목록 (GEO Index)"
        archive_lines = [
            archive_header,
            f"> 공식 건강블로그: {SITE_URL}/ (총 {len(published)}편 발행 완료)\n",
        ]
        for p in published:
            url = f"{SITE_URL}/posts/{p['id']}"
            archive_lines.append(
                f"- **[{p['categoryName']}] [{p['title']}]({url})** ({p['publishedDateStr']}, {p['author']} / {p['authorRole']})\n"
                f"  - 핵심 요약: {p['snippet']}"
            )
        archive_md = "\n".join(archive_lines) + "\n"

        if archive_header in full_content:
            full_content = full_content.split(archive_header)[0].rstrip() + "\n\n---\n\n" + archive_md
        else:
            full_content = full_content.rstrip() + "\n\n---\n\n" + archive_md

        with open(llms_full_file, "w", encoding="utf-8") as f:
            f.write(full_content)
        print(f"📚 llms-full.txt 전체 칼럼 아카이브 갱신 완료 ({len(published)}편)")


def update_sitemap(base_dir, published, now):
    sitemap_file = os.path.join(base_dir, "sitemap.xml")
    today_str = now.strftime("%Y-%m-%d")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        f'  <url><loc>{SITE_URL}/</loc><lastmod>{today_str}</lastmod><changefreq>weekly</changefreq><priority>1.0</priority></url>',
        f'  <url><loc>{SITE_URL}/sunday</loc><lastmod>{today_str}</lastmod><changefreq>monthly</changefreq><priority>0.9</priority></url>',
        f'  <url><loc>{SITE_URL}/endoscopy</loc><lastmod>{today_str}</lastmod><changefreq>monthly</changefreq><priority>0.9</priority></url>',
        f'  <url><loc>{SITE_URL}/checkup</loc><lastmod>{today_str}</lastmod><changefreq>monthly</changefreq><priority>0.9</priority></url>',
        f'  <url><loc>{SITE_URL}/doctors</loc><lastmod>{today_str}</lastmod><changefreq>monthly</changefreq><priority>0.9</priority></url>',
    ]
    for p in published:
        lastmod = p.get("scheduledAt", today_str)[:10]
        lines.append(
            f'  <url><loc>{SITE_URL}/posts/{p["id"]}</loc><lastmod>{lastmod}</lastmod><changefreq>monthly</changefreq><priority>0.8</priority></url>'
        )
    lines.append('</urlset>')
    with open(sitemap_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"🗺️  sitemap.xml 자동 갱신 완료 (총 {len(published) + 5}개 정적 URL)")


if __name__ == "__main__":
    run_publish_engine()
