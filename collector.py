"""공개 RSS와 HTML 목록/상세 페이지 수집."""
import ipaddress
import json
import re
import socket
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 4
MAX_ITEMS = 25
USER_AGENT = "CourseInfoDashboard/0.1 (public-pages-only)"

class CollectionError(Exception):
    pass

def validate_url(url):
    parts = urlparse(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise CollectionError("공개 HTTP(S) 주소만 입력할 수 있습니다.")
    host = parts.hostname.rstrip(".").lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        raise CollectionError("내부망 주소는 수집할 수 없습니다.")
    try:
        addresses = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80))
    except OSError as exc:
        raise CollectionError("주소를 찾을 수 없습니다.") from exc
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise CollectionError("공개 인터넷 주소만 수집할 수 있습니다.")
    return urlunparse((parts.scheme, parts.netloc, parts.path or "/", "", parts.query, ""))

def fetch(url, session=None):
    session = session or requests.Session()
    session.trust_env = False
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        current = validate_url(current)
        try:
            response = session.get(current, timeout=(4, 10), allow_redirects=False,
                                   stream=True, headers={"User-Agent": USER_AGENT})
            if response.status_code in (301, 302, 303, 307, 308):
                target = response.headers.get("Location")
                response.close()
                if not target:
                    raise CollectionError("이동할 주소가 없습니다.")
                current = urljoin(current, target)
                continue
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if not any(x in content_type for x in ("html", "xml", "rss", "atom", "text/plain")):
                raise CollectionError("HTML 또는 RSS 문서가 아닙니다.")
            data = bytearray()
            for chunk in response.iter_content(16384):
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise CollectionError("페이지 크기 제한을 초과했습니다.")
            response.close()
            response._content = bytes(data)
            return response
        except requests.RequestException as exc:
            raise CollectionError("페이지 요청에 실패했습니다.") from exc
    raise CollectionError("주소 이동 횟수 제한을 초과했습니다.")

def _xml_tag(element):
    return element.tag.rsplit("}", 1)[-1].lower()

def _child_text(element, names):
    for child in element:
        if _xml_tag(child) in names and child.text:
            return child.text.strip()
    return ""

def parse_feed(data, base_url):
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    kind = _xml_tag(root)
    if kind not in ("rss", "feed", "rdf"):
        return []
    nodes = [node for node in root.iter() if _xml_tag(node) in ("item", "entry")]
    items = []
    for node in nodes[:MAX_ITEMS]:
        title = _child_text(node, ("title",))
        link = _child_text(node, ("link",))
        if not link:
            for child in node:
                if _xml_tag(child) == "link" and child.get("href"):
                    link = child.get("href")
                    break
        if not title or not link:
            continue
        summary = _child_text(node, ("description", "summary", "content"))
        soup = BeautifulSoup(summary, "html.parser")
        items.append({"title": BeautifulSoup(title, "html.parser").get_text(" ", strip=True),
                      "url": urljoin(base_url, link), "body": soup.get_text("\n", strip=True),
                      "body_ok": False})
    return items

def discover_feed(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.select("link[rel~=alternate][href]"):
        if any(x in link.get("type", "").lower() for x in ("rss", "atom", "xml")):
            return urljoin(base_url, link["href"])
    return None

def parse_listing(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    seen = set()
    base_host = urlparse(base_url).hostname
    for anchor in soup.select("a[href]"):
        if anchor.find_parent(("nav", "header", "footer")):
            continue
        if anchor.find_parent(lambda tag: tag.name in ("div", "ul", "aside")
                and any(re.search(r"(menu|gnb|lnb|snb|navigation|sidebar)", cls, re.I)
                        for cls in tag.get("class", []))):
            continue
        title = anchor.get_text(" ", strip=True)
        href = urljoin(base_url, anchor.get("href", ""))
        parsed = urlparse(href)
        if parsed.scheme not in ("http", "https") or parsed.hostname != base_host:
            continue
        if not 8 <= len(title) <= 180 or href in seen or href == base_url:
            continue
        if re.fullmatch(r"(로그인|회원가입|더 보기|더보기|이전|다음|목록)", title):
            continue
        if parsed.path == urlparse(base_url).path and parsed.query == urlparse(base_url).query:
            continue
        seen.add(href)
        score = 0
        if re.search(r"(view|detail|article|post|notice|board|bbs|pgm)", href, re.I):
            score += 2
        if anchor.find_parent(("article", "li", "tr")):
            score += 1
        if re.search(r"(모집|공고|채용|장학|지원|신청|인턴|연구|행사)", title):
            score += 2
        if score >= 3:
            candidates.append((score, {"title": title, "url": href, "body": "", "body_ok": False}))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in candidates[:MAX_ITEMS]]

def extract_detail(html):
    soup = BeautifulSoup(html, "html.parser")
    gyeonggi_policy = soup.select_one("#cms-content .archive-policy-info .fr-view")
    if gyeonggi_policy:
        return gyeonggi_policy.get_text("\n", strip=True)[:12000]
    gyeonggi_notice = soup.select_one("#cms-content .b-content-box .fr-view")
    if gyeonggi_notice:
        return gyeonggi_notice.get_text("\n", strip=True)[:12000]
    board = soup.select_one("article#bo_v")
    if board:
        title = board.select_one(".bo_v_tit, h1, h2")
        content = board.select_one("#bo_v_con")
        if title and content:
            for tag in content.select("script,style"):
                tag.decompose()
            return (title.get_text(" ", strip=True) + "\n" +
                    content.get_text("\n", strip=True))[:12000]
        return board.get_text("\n", strip=True)[:12000]
    for tag in soup.select("script,style,nav,header,footer,aside"):
        tag.decompose()
    activity = soup.select_one(".activity-detail-content")
    if activity:
        overview = activity.find("section", recursive=False)
        detail = activity.find("article", recursive=False)
        if overview and detail:
            return (overview.get_text("\n", strip=True) + "\n" +
                    detail.get_text("\n", strip=True))[:12000]
    main = (soup.select_one(".policy-detail") or
            soup.select_one(".cont_wrap_area") or
            soup.select_one("#cms-content") or
            soup.select_one("article,main,[role=main],.view_cont,.board_view,.content") or
            soup.body or soup)
    return main.get_text("\n", strip=True)[:12000]


def detail_matches_title(title, body):
    """목록 제목에 날짜·분류 문구가 붙거나 본문에서 줄이 바뀌어도 글을 식별한다."""
    clean_title = re.sub(r"[^가-힣a-z0-9]", "", title.casefold())
    clean_body = re.sub(r"[^가-힣a-z0-9]", "", body.casefold())
    if len(clean_title) < 8:
        return len(clean_title) >= 6 and clean_title in clean_body
    width = min(12, len(clean_title))
    return any(clean_title[index:index + width] in clean_body
               for index in range(len(clean_title) - width + 1))


def listing_url(url):
    """잘 알려진 첫 화면은 실제 공개 목록 화면으로 이동한다."""
    parsed = urlparse(url)
    host, path = parsed.hostname, parsed.path
    if host == "extra.snu.ac.kr" and path in ("/", "/index.do"):
        return "https://extra.snu.ac.kr/ptfol/pgm/index.do"
    if host == "job.alio.go.kr" and path in ("/", "/main.do", "/recruit.do"):
        return "https://job.alio.go.kr/mobile2021/home.do"
    if host == "youth.seoul.go.kr" and path in ("/", "/index.do", "/mainA.do"):
        return "https://youth.seoul.go.kr/infoData/plcyInfo/ctList.do?key=2309150002"
    if host == "www.work24.go.kr" and path in ("/", "/cm/main.do"):
        return "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do"
    if host == "www.bokjiro.go.kr" and path in ("/", "/ssis-tbu/index.do"):
        return "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52005M.do"
    return url


def parse_special_listing(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(base_url).hostname
    items, seen = [], set()
    if host == "extra.snu.ac.kr" and "/ptfol/pgm/" in base_url:
        for anchor in soup.select("a[onclick]"):
            match = re.search(r"global\.write\(['\"](PGM\w+)['\"]", anchor.get("onclick", ""))
            if not match or "tit" not in anchor.get("class", []):
                continue
            title = anchor.get_text(" ", strip=True)
            if not title or match.group(1) in seen:
                continue
            seen.add(match.group(1))
            card = anchor.find_parent("li") or anchor.parent
            detail_url = urljoin(base_url, "/ptfol/pgm/view.do?" + urlencode({"dataSeq": match.group(1)}))
            items.append({"title": title, "url": detail_url,
                          "body": card.get_text("\n", strip=True)[:3000], "body_ok": False})
    elif host == "youth.seoul.go.kr" and "/plcyInfo/" in base_url:
        for anchor in soup.select("a[onclick]"):
            match = re.search(r"goView\(['\"](\d+)['\"]\)", anchor.get("onclick", ""))
            if not match or match.group(1) in seen:
                continue
            title = anchor.get_text(" ", strip=True)
            if not title:
                continue
            seen.add(match.group(1))
            card = anchor.find_parent("li") or anchor.parent
            detail_url = urljoin(base_url, "view.do?" + urlencode({"plcyBizId": match.group(1)}))
            items.append({"title": title, "url": detail_url,
                          "body": card.get_text("\n", strip=True)[:3000], "body_ok": False})
    elif host == "job.alio.go.kr" and "/mobile2021/" in base_url:
        for anchor in soup.select('a[href*="/mobile2021/recruit/recruitView.do"]'):
            title_node = anchor.select_one(".tit")
            title = title_node.get_text(" ", strip=True) if title_node else ""
            detail_url = urljoin(base_url, anchor.get("href", ""))
            if not title or detail_url in seen:
                continue
            seen.add(detail_url)
            items.append({"title": title, "url": detail_url,
                          "body": anchor.get_text("\n", strip=True)[:3000], "body_ok": False})
    elif host == "linkareer.com":
        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "")
            if not re.fullmatch(r"/activity/\d+", href):
                continue
            title_node = anchor.select_one("p.lk-truncate")
            title = title_node.get_text(" ", strip=True) if title_node else anchor.get_text(" ", strip=True)
            detail_url = urljoin(base_url, href)
            if not 8 <= len(title) <= 160 or detail_url in seen:
                continue
            seen.add(detail_url)
            items.append({"title": title, "url": detail_url, "body": "", "body_ok": False})
    elif host == "youth.gg.go.kr":
        for anchor in soup.select("a[href*='arcNo='],a[href*='articleNo=']"):
            detail_url = urljoin(base_url, anchor.get("href", ""))
            query = parse_qs(urlparse(detail_url).query)
            if urlparse(detail_url).hostname != host or query.get("mode") != ["view"]:
                continue
            title_node = anchor.select_one(".main_latest-subject,.txt-area p,.tit")
            if not title_node:
                continue
            title = title_node.get_text(" ", strip=True)
            if not title or detail_url in seen:
                continue
            seen.add(detail_url)
            items.append({"title": title, "url": detail_url, "body": "", "body_ok": False})
    return items[:MAX_ITEMS]


def collect_bokjiro(session, list_url):
    """복지로 공개 서비스 목록의 화면 요청을 읽는다. 상세 자격은 원문에서 확인한다."""
    endpoint = validate_url("https://www.bokjiro.go.kr/ssis-tbu/TWAT52005M/twataa/wlfareInfo/selectWlfareInfo.do")
    search = dict.fromkeys(("onlineYn", "searchTerm", "bkjrLftmCycCd", "daesang",
                            "period", "age", "region", "jjim", "subject", "sidoCd",
                            "sggCd", "exclSearchTerm"), "")
    search.update({"tabId": "1", "orderBy": "date", "favoriteKeyword": "Y", "endYn": "N"})
    items, seen = [], set()
    for page in range(1, 1 + (MAX_ITEMS + 8) // 9):
        search["page"] = str(page)
        payload = {"dmSearchParam": search,
                   "dmScr": {"curScrId": "tbu/app/twat/twata/twataa/TWAT52005M", "befScrId": ""}}
        try:
            response = session.post(endpoint, json=payload, timeout=(4, 10),
                                    allow_redirects=False, headers={"User-Agent": USER_AGENT,
                                    "Referer": list_url, "Origin": "https://www.bokjiro.go.kr",
                                    "X-Requested-With": "XMLHttpRequest"})
            response.raise_for_status()
            if len(response.content) > MAX_BYTES:
                raise CollectionError("복지로 목록 크기 제한을 초과했습니다.")
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise CollectionError("복지로 공개 목록 요청에 실패했습니다.") from exc
        if data.get("dmMessage", {}).get("status") == "ERROR":
            raise CollectionError("복지로에서 공개 목록 요청을 처리하지 못했습니다.")
        rows = data.get("dsServiceList0", [])
        if not isinstance(rows, list):
            raise CollectionError("복지로 목록 응답 형식이 바뀌었습니다.")
        for row in rows:
            service_id = row.get("WLFARE_INFO_ID", "")
            title = row.get("WLFARE_INFO_NM", "").strip()
            if not re.fullmatch(r"[A-Za-z0-9]{5,30}", service_id) or not title or service_id in seen:
                continue
            seen.add(service_id)
            category = row.get("WLFARE_GDNC_TRGT_KCD", "")
            path = "moveTWAT52015M.do" if category == "03" else "moveTWAT52011M.do"
            detail_url = urljoin(list_url, path + "?" + urlencode({"wlfareInfoId": service_id}))
            attributes = {}
            for pair in row.get("RETURN_STR", "").split(";"):
                if ":" in pair:
                    key, value = pair.split(":", 1)
                    attributes[key] = value.strip()
            target = attributes.get("WLFBZ_APLCNT_TCD") or attributes.get("FMLY_CIRC_CD") or ""
            eligibility = (target + " (목록 분류)") if target and target != "해당없음" else ""
            body = "\n".join(x for x in (row.get("WLFARE_INFO_OUTL_CN", ""),
                                         row.get("TAG_NM", ""), target) if x)
            items.append({"title": title, "url": detail_url, "body": body[:3000],
                          "body_ok": False, "eligibility": eligibility})
            if len(items) >= MAX_ITEMS:
                break
        if len(items) >= MAX_ITEMS:
            break
        if len(rows) < 9:
            break
    if not items:
        raise CollectionError("복지로 공개 서비스 목록이 비어 있습니다.")
    for item in items:
        try:
            detail = fetch(item["url"], session)
            body, eligibility = extract_bokjiro_detail(detail.text, item["title"])
            if body:
                item["body"] = body
                item["body_ok"] = True
                item["eligibility"] = eligibility
        except CollectionError:
            pass
    return "복지로 공개 목록", items


def extract_bokjiro_detail(html, title):
    marker = "cpr.core.Platform.INSTANCE.initParameter("
    start = html.find(marker)
    if start < 0:
        return "", ""
    try:
        parameters = json.JSONDecoder().raw_decode(html[start + len(marker):])[0]
        values = parameters["initValue"]
        private = "dmCvlwlBiz" in values
        details = json.loads(values["dmCvlwlBiz" if private else "dmWlfareInfo"])
    except (ValueError, KeyError, TypeError):
        return "", ""
    if str(details.get("cvlwlBizNm" if private else "wlfareInfoNm", "")).strip() != title.strip():
        return "", ""
    fields = (("bizPrpsCn", "wlfareSprtTrgtCn", "wlfareInfoDtlCn", "aplyNeedDocCn") if private else
              ("wlfareInfoOutlCn", "wlfareSprtTrgtCn", "wlfareSprtTrgtSlcrCn",
               "wlfareSprtBnftCn", "aplyMtdDc"))
    parts = []
    for field in fields:
        value = details.get(field)
        if value and value not in parts:
            parts.append(BeautifulSoup(str(value), "html.parser").get_text(" ", strip=True))
    eligibility = details.get("wlfareSprtTrgtCn") or details.get("wlfareSprtTrgtSlcrCn") or ""
    target = BeautifulSoup(str(eligibility), "html.parser").get_text(" ", strip=True)
    return "\n".join(parts)[:12000], re.sub(r"\s+", " ", target)[:180]

def collect(url, session=None):
    session = session or requests.Session()
    response = fetch(listing_url(url), session)
    final_url = response.url
    if urlparse(final_url).hostname == "www.bokjiro.go.kr" and final_url.endswith("moveTWAT52005M.do"):
        return collect_bokjiro(session, final_url)
    items = parse_feed(response.content, final_url)
    if items:
        source_type = "RSS"
    else:
        feed_url = discover_feed(response.text, final_url)
        if feed_url:
            feed_response = fetch(feed_url, session)
            items = parse_feed(feed_response.content, feed_response.url)
        if items:
            source_type = "RSS"
        else:
            items = parse_special_listing(response.text, final_url) or parse_listing(response.text, final_url)
            source_type = "HTML"
    if urlparse(final_url).hostname == "www.work24.go.kr":
        items = [item for item in items if re.search(r"(recruit|empInfo|wantedAuthNo|wantedNo)", item["url"], re.I)
                 and not re.search(r"(retriveDtlEmpSrchList|main\.do)", item["url"], re.I)]
    if not items:
        if urlparse(final_url).hostname == "www.bokjiro.go.kr":
            raise CollectionError("이 복지로 주소에서 공개 복지서비스 목록을 찾지 못했습니다. 공개 목록의 직접 주소가 필요합니다.")
        raise CollectionError("공개 게시글 목록을 찾지 못했습니다. 목록 페이지 주소를 입력해 보세요.")
    for item in items:
        try:
            item["url"] = validate_url(item["url"])
            detail = fetch(item["url"], session)
            body = extract_detail(detail.text)
            title_tag = BeautifulSoup(detail.text, "html.parser").title
            page_title = title_tag.get_text(" ", strip=True) if title_tag else ""
            gyeonggi_policy = (urlparse(item["url"]).hostname == "youth.gg.go.kr"
                               and "arcNo" in parse_qs(urlparse(item["url"]).query))
            if len(body) >= 80 and (gyeonggi_policy or detail_matches_title(item["title"], body)
                                   or detail_matches_title(item["title"], page_title)):
                item["body"] = body
                item["body_ok"] = True
        except CollectionError:
            # 본문 실패는 제목 후보와 함께 '검토 필요' 여부를 판단한다.
            pass
    return source_type, items


